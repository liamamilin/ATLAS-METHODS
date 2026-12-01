"""Re-review published tag scopes that the fixed evidence does not support."""
import argparse
import copy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from classify_unfiled import OpenCodeFreeClient
from enrichment import (
    SCHEMA, Store, assert_manifest_current, digest, enforce_acceptance_invariant, fact,
    fact_identity, global_writer_lock, load_manifest, map_record, program_evidence,
    run_enrichment, scope_supports, select_explicit_ids, source_digest, unique_quote_scope,
)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def published(store):
    current = store.current()
    if not current:
        raise SystemExit('scope review needs a published snapshot')
    folder = store.out / 'snapshots' / current['snapshot']
    with (folder / 'annotations.jsonl').open(encoding='utf-8') as stream:
        records = [json.loads(line) for line in stream if line.strip()]
    return current, {record['record_id']: record for record in records}


def prior_sessions(annotation):
    origin = Path(annotation['quality']['published_from'])
    record_id = annotation['record_id']
    state = read(origin / 'batch-state.json')['completed'][record_id]
    if (state['phase'] != 'reviewed' or state['annotation']['fingerprint'] != annotation['fingerprint']
            or state['source_hash'] != annotation['source_hash']):
        raise ValueError('historical annotation does not match its saved run')
    with (origin / 'ledger/model_runs.jsonl').open(encoding='utf-8') as stream:
        events = [json.loads(line) for line in stream if line.strip()]
    sessions = {}
    for phase in ('generated', 'reviewed'):
        matched = {event['session_id'] for event in events if event.get('phase') == phase
                   and event.get('record_id') == record_id and event.get('session_id') and event.get('fee_proven')}
        if len(matched) != 1:
            raise ValueError(f'expected one recorded historical {phase} session')
        sessions[phase] = matched.pop()
    if state['session_id'] != sessions['reviewed'] or sessions['generated'] == sessions['reviewed']:
        raise ValueError('historical review session does not match the ledger')
    prompt = origin / 'attempts' / record_id / 'generate' / 'prompt.txt'
    return {'generation_session_id': sessions['generated'],
            'generation_context_hash': sha256(prompt.read_bytes()).hexdigest(),
            'prior_review_session_id': sessions['reviewed']}


def draft_for(skill, old):
    """Convert only unsupported accepted scopes to unaccepted, task-bound candidates."""
    source_hash = source_digest(skill)
    if source_hash != old.get('source_hash'):
        raise ValueError('published source differs from current catalogue')
    draft = map_record(skill, [], source_hash=source_hash)
    patches = {}
    candidates = {}
    for previous in old.get('facts', []):
        if not previous.get('accepted') or previous.get('review_decision') != 'accept':
            continue
        quote = previous.get('quote')
        if scope_supports(skill, quote, (previous.get('scope') or {}).get('task_position')):
            continue
        target = unique_quote_scope(skill, quote)
        if not target or target[0] != 'task':
            continue
        dimension, value_id, role = (previous[key] for key in ('dimension', 'value_id', 'role'))
        position = target[1]
        if not program_evidence(skill, dimension, value_id, quote, position):
            continue
        scope = {'level': 'task', 'task_position': position}
        item = fact(skill['id'], scope, dimension, value_id, role, 'direct_explicit',
                    quote, 'scope_repair', source_hash, 'scope_repair')
        item['program_evidence'] = True
        patches[previous['fact_id']] = item['fact_id']
        candidates[item['fact_id']] = item
    draft['facts'] = list(candidates.values())
    return draft, patches


def prepare(skills, manifest, store, out):
    if out.exists():
        raise SystemExit('scope review already prepared in this directory')
    current, existing = published(store)
    planned, prepared = {}, {}
    for skill in skills:
        record_id = skill['id']
        old = existing[record_id]
        draft, patches = draft_for(skill, old)
        if not patches:
            raise ValueError(f'no supported scope corrections for {record_id}')
        sessions = prior_sessions(old)
        planned[record_id] = {
            'base_digest': digest(old), 'candidate_digest': digest(draft),
            'patches': patches, **sessions,
        }
        prepared[record_id] = {
            'phase': 'generated', 'source_hash': draft['source_hash'], 'annotation': draft,
            'session_id': sessions['generation_session_id'], 'context_hash': sessions['generation_context_hash'],
        }
    plan = {'baseline': current['snapshot'], 'manifest_sha256': manifest['sha256'], 'records': planned}
    plan['sha256'] = digest(plan)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.scope-review-', dir=out.parent) as temporary:
        draft_dir = Path(temporary)
        write(draft_dir / 'scope-plan.json', plan)
        write(draft_dir / 'batch-state.json', {'schema': SCHEMA, 'completed': prepared, 'stopped': None, 'calls': 0})
        draft_dir.rename(out)
    return {'baseline': plan['baseline'], 'records': len(planned),
            'candidates': sum(len(row['patches']) for row in planned.values()), 'calls_model': False}


def load_plan(out, manifest):
    plan = read(out / 'scope-plan.json')
    checksum = plan.pop('sha256')
    if (digest(plan) != checksum or manifest['sha256'] != plan['manifest_sha256']
            or set(plan['records']) != set(manifest['ids'])):
        raise SystemExit('scope plan does not match its manifest')
    return plan


def merge_review(old, skill, plan, review):
    if digest(old) != plan['base_digest']:
        return None, [], 'published_record_changed'
    draft, patches = draft_for(skill, old)
    if digest(draft) != plan['candidate_digest'] or patches != plan['patches']:
        return None, [], 'candidate_changed'
    reviewed = review.get('annotation') or {}
    quality = reviewed.get('quality') or {}
    session = review.get('session_id')
    if (review.get('phase') != 'reviewed' or quality.get('model_review') != 'completed'
            or not review.get('fee_proven') or not session or session in
            (plan['generation_session_id'], plan['prior_review_session_id'])
            or review.get('context_hash') in (None, plan['generation_context_hash'])
            or reviewed.get('source_hash') != draft['source_hash']
            or (quality.get('axes') or {}).get('source_fidelity') == 'fail'):
        return None, [], 'review_unavailable'

    expected = {item['fact_id']: item for item in draft['facts']}
    accepted = {
        item['fact_id']: item for item in reviewed.get('facts', [])
        if item.get('accepted') and item.get('review_decision') == 'accept' and item.get('program_evidence')
        and item.get('fact_id') in expected and fact_identity(item) == fact_identity(expected[item['fact_id']])
    }
    replacements = {before: accepted[after] for before, after in patches.items() if after in accepted}
    if not replacements:
        return None, [], 'no_accepted_correction'

    merged = copy.deepcopy(old)
    changed = []
    for before, item in replacements.items():
        changed.append({'previous_fact_id': before, 'fact_id': item['fact_id'],
                        'task_position': item['scope']['task_position'], 'review_session_id': session})
    identities = {fact_identity(item) for item in replacements.values()}
    merged['facts'] = [replacements.get(item['fact_id'], item) for item in merged['facts']
                       if item['fact_id'] in replacements or fact_identity(item) not in identities]
    merged.setdefault('scope_corrections', []).extend(changed)
    merged = enforce_acceptance_invariant(merged)
    merged['fingerprint'] = digest({'previous': old['fingerprint'], 'scope_corrections': changed,
                                    'accepted': [item['fact_id'] for item in merged['facts'] if item.get('accepted')]})
    return merged, changed, None


def publish(skills, plan, store, out, apply=False):
    with global_writer_lock(), store.lock():
        reviews = read(out / 'batch-state.json')['completed']
        current, merged = published(store)
        report = {'before': current['snapshot'], 'dry_run': not apply, 'corrected': [],
                  'already_corrected': [], 'pending': [], 'writes': 0}
        for skill in skills:
            record_id = skill['id']
            record_plan = plan['records'][record_id]
            old = merged.get(record_id)
            review = reviews.get(record_id, {})
            recorded = {row['previous_fact_id'] for row in (old or {}).get('scope_corrections', [])
                        if record_plan['patches'].get(row['previous_fact_id']) == row['fact_id']
                        and review.get('session_id') == row['review_session_id']}
            if recorded:
                report['already_corrected'].append({'id': record_id, 'facts': sorted(recorded)})
            outstanding = set(record_plan['patches']) - recorded
            if not outstanding:
                continue
            if old is None:
                item, changed, reason = None, [], 'published_record_missing'
            else:
                item, changed, reason = merge_review(old, skill, record_plan, review)
            if changed:
                report['corrected'].append({'id': record_id, 'facts': changed})
                merged[record_id] = item
            pending = sorted(outstanding - {row['previous_fact_id'] for row in changed})
            if pending:
                report['pending'].append({'id': record_id, 'reason': reason or 'not_accepted', 'facts': pending})
        if apply and report['corrected']:
            report.update(store.apply_holding_lock([merged[key] for key in sorted(merged)], 'scope_repair'))
            store.append_holding_lock('publish', {'type': 'scope_repair', 'before': report['before'],
                                                  'snapshot': report['snapshot'], 'corrected': report['corrected']})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'review', 'publish'))
    parser.add_argument('--database', type=Path, default=Path('data/library/catalog.sqlite3'))
    parser.add_argument('--enrichment', type=Path, default=Path('data/library/enrichment'))
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--opencode', default='opencode')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--max-runtime-seconds', type=int, default=1500)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    manifest, _ = load_manifest(args.manifest)
    skills = assert_manifest_current(select_explicit_ids(args.database, manifest['ids']), manifest)
    store = Store(args.enrichment)
    if args.action == 'prepare':
        report = prepare(skills, manifest, store, args.out)
    else:
        plan = load_plan(args.out, manifest)
        if args.action == 'review':
            report = run_enrichment(OpenCodeFreeClient(args.opencode), args.out, skills, phase='review',
                                    scope_repairs=plan['records'], manifest=manifest, max_requests=len(skills),
                                    max_runtime=args.max_runtime_seconds, workers=args.workers)
        else:
            report = publish(skills, plan, store, args.out, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report.get('stopped') else 0


if __name__ == '__main__':
    raise SystemExit(main())
