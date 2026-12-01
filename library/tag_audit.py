"""Measure published tag coverage and source signals in the local catalogue."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from enrichment import (
    ADDITIONAL_PATTERNS, DIMENSIONS, Store, connect_readonly,
    enforce_acceptance_invariant, satisfies, value_label,
)


def write_pending(out, states, signal_ids, accepted_ids, snapshot, catalogue_as_of):
    missing = defaultdict(list)
    for (dimension, value_id), ids in sorted(signal_ids.items()):
        for record_id in ids - accepted_ids[dimension, value_id]:
            missing[record_id].append({'dimension': dimension, 'value_id': value_id})
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=out.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            count = 0
            for record_id, state in sorted(states.items()):
                if state == 'annotation_with_value' and record_id not in missing:
                    continue
                row = {'record_id': record_id, 'state': state, 'candidate_signals': missing.get(record_id, []),
                       'snapshot': snapshot, 'catalogue_as_of': catalogue_as_of}
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
                count += 1
            stream.close()
            temporary.replace(out)
        finally:
            temporary.unlink(missing_ok=True)
    return count


def audit(database, enrichment, snapshot=None, pending_out=None):
    folder = Path(enrichment)
    if snapshot is None:
        current = Store(folder).current()
        snapshot = current['snapshot'] if current else None
    annotations = {}
    if snapshot:
        if not re.fullmatch(r'[0-9a-f]{16}', snapshot):
            raise ValueError('Invalid enrichment snapshot')
        annotation_path = folder / 'snapshots' / snapshot / 'annotations.jsonl'
        with annotation_path.open(encoding='utf-8') as stream:
            for line in stream:
                if line.strip():
                    annotation = enforce_acceptance_invariant(json.loads(line))
                    annotations[annotation['record_id']] = annotation

    signal_ids = defaultdict(set)
    accepted_ids = defaultdict(set)
    legacy_ids = defaultdict(set)
    record_states = {}
    review_statuses = Counter()
    with closing(connect_readonly(database)) as connection:
        connection.execute('BEGIN')
        meta = {key: json.loads(value) for key, value in connection.execute('SELECT key, value FROM meta')}
        rows = connection.execute('SELECT id, label_from FROM skills').fetchall()
        active = {row['id'] for row in rows}
        for record_id in active:
            annotation = annotations.get(record_id)
            if annotation is None:
                record_states[record_id] = 'unannotated'
                continue
            tag_keys = set()
            for item in annotation.get('facts', []):
                dimension, value_id = item.get('dimension'), item.get('value_id')
                if value_id and dimension in DIMENSIONS and satisfies(item, dimension, {value_id}, 'any'):
                    tag_keys.add((dimension, value_id))
            for key in tag_keys:
                accepted_ids[key].add(record_id)
            record_states[record_id] = 'annotation_with_value' if tag_keys else 'annotation_without_value'
            review_statuses[(annotation.get('quality') or {}).get('model_review') or 'untracked'] += 1

        for record_id, text in connection.execute('SELECT id, summary FROM skills'):
            folded = text.casefold()
            for key, pattern in ADDITIONAL_PATTERNS.items():
                if pattern.search(folded):
                    signal_ids[key].add(record_id)
        task_count = 0
        for record_id, goal, when, outputs, tags in connection.execute(
                'SELECT skill, goal, applicability, outputs, tags FROM catalog_tasks'):
            task_count += 1
            text = '\n'.join((goal, when, outputs)).casefold()
            for key, pattern in ADDITIONAL_PATTERNS.items():
                if pattern.search(text):
                    signal_ids[key].add(record_id)
            task_tags = json.loads(tags)
            for kind in ('action', 'tool'):
                if task_tags.get(kind):
                    legacy_ids[kind].add(record_id)

    states = Counter(record_states.values())
    report = {
        'catalogue_as_of': meta.get('as_of'), 'snapshot': snapshot,
        'representatives': len(active), 'tasks': task_count,
        'unfiled': sum(row['label_from'] == 'unfiled' for row in rows),
        'states': {state: states[state] for state in (
            'unannotated', 'annotation_without_value', 'annotation_with_value')},
        'model_review': dict(sorted(review_statuses.items())),
        'annotations_outside_current_catalogue': len(annotations.keys() - active),
        'legacy': {'action': len(legacy_ids['action']), 'tool': len(legacy_ids['tool']),
                   'either': len(legacy_ids['action'] | legacy_ids['tool'])},
        'accepted_by_dimension': {
            dimension: len(set().union(*(ids for (key, _), ids in accepted_ids.items() if key == dimension)))
            for dimension in DIMENSIONS
        },
        'source_signals': [
            {'dimension': dimension, 'value_id': value_id, 'label': value_label(dimension, value_id),
             'signal_records': len(signal_ids[dimension, value_id]),
             'accepted_value_records': len(accepted_ids[dimension, value_id]),
             'signal_without_value': len(signal_ids[dimension, value_id] - accepted_ids[dimension, value_id])}
            for dimension, value_id in ADDITIONAL_PATTERNS
        ],
        'source_signal_scope': 'Literal candidates in summaries and tasks. Counts do not estimate recall or quality.',
    }
    if pending_out is not None:
        report['pending_rows'] = write_pending(pending_out, record_states, signal_ids, accepted_ids, snapshot, meta.get('as_of'))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path('data/library/catalog.sqlite3'))
    parser.add_argument('--enrichment', type=Path, default=Path('data/library/enrichment'))
    parser.add_argument('--snapshot', help='Check this historical enrichment snapshot against the specified catalogue')
    parser.add_argument('--out', type=Path, help='Save a local copy of the printed report')
    parser.add_argument('--pending-out', type=Path, help='Write pending representatives and unchecked signals as local JSONL')
    args = parser.parse_args()
    result = audit(args.database, args.enrichment, args.snapshot, args.pending_out)
    output = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding='utf-8')
    print(output, end='')


if __name__ == '__main__':
    main()
