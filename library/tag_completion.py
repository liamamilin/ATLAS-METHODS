"""Keep a resumable ledger for the catalogue records still missing task tags."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile

from enrichment import ROOT, attach_normalized_inputs, connect_readonly, load_catalog, load_current_annotations, satisfies
from tag_evidence import (FILENAME, catalogue_stamp, evidence_values, open_index, refresh_literal_evidence,
                          refresh_search_evidence, rejected_evidence, task_evidence, unrejected_evidence)
from task_labels import fixture_path

DEFAULT_DATABASE = ROOT / 'data/library/catalog.sqlite3'
DEFAULT_WORK = ROOT / 'data/library/tag-system-optimization/completion-003/ledger.sqlite3'
DEFAULT_ANNOTATIONS = ROOT / 'data/library/enrichment'
INCOMPLETE_MARKER = re.compile(
    r'(?:translation in progress|work in progress.{0,15}(?:coming|soon)|content to be added|coming soon|placeholder for\b|'
    r'翻訳進行中|翻译正在进行|暂未编写|正文待补|仅作占位)', re.I)
ENTRY_POINTER = re.compile(r'^\x60?(?:\.\.?/)+[^\r\n\x60<>]+/SKILL\.md\x60?$', re.I)
REFERENCE_STATEMENT = re.compile(
    r'(?:reference only|general reference|reference overview|draft reference|tax overview|tax reference|'
    r'仅供参考|仅作一般参考|税务概览|税制概览|税制参考|参考资料)', re.I)
DRAFT_REFERENCE_DESCRIPTION = re.compile(
    r'^description:\s*["\x27]?source-cited draft:\s*[^\r\n]{8,190}\bunverified\b[^\r\n]{0,30}'
    r'\bpending local-accountant review\b', re.I)
PROCEDURE_HEADING = re.compile(
    r'^\s*#{1,6}\s*(?:\d+\.\s*)?(?:workflow|step[- ]by[- ]step|how to|procedure|steps|checklist|'
    r'filing checklist|filing instructions|操作流程|操作步骤|执行流程|办理步骤|填表步骤|验证流程|清单|具体做法)', re.I)
PROCEDURE_ITEM = re.compile(
    r'^\s*(?:[0-9]+[.)]|[-*])\s*(?:calculate|compute|submit|enter|file|run|open|verify|first|firstly|'
    r'计算|首先|提交|填写|执行|打开|核验|再将)', re.I)
REDIRECT_DESCRIPTION = re.compile(
    r'^\s*(?:description:\s*["\x27]?\s*)?(?:legacy compatibility alias for |alias for /|deprecated compatibility name for |'
    r'pointer(?:[.!:]| for )|deprecated\s*(?:[—:→-]|[–])\s*(?:superseded|replaced)|'
    r'this skill is (?:retired|only a redirect))', re.I)
EXTERNAL_INSTALL_ENTRY = re.compile(r'^provided by [^.]{1,80}\. installs outside this repo\b', re.I)


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def catalogue_coverage(index, annotations):
    dimensions = defaultdict(set)
    rows = index.execute('SELECT skill, task_position, dimension, value_id FROM evidence')
    for row in unrejected_evidence(rows, rejected_evidence(annotations)):
        dimensions[row['skill']].add(row['dimension'])
    for annotation in annotations:
        for fact in annotation.get('facts') or []:
            dimension, value = fact.get('dimension'), fact.get('value_id')
            if dimension and value and satisfies(fact, dimension, {value}, 'any'):
                dimensions[annotation['record_id']].add(dimension)
    return dimensions


def open_ledger(path, *, create=False):
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    uri = path.resolve().as_uri() + ('?mode=rwc' if create else '?mode=rw')
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def writer_lock(path, *, wait=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.writer.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit('A tag worker already owns this ledger') from exc
        yield


def prepare(database, evidence, ledger, annotations=DEFAULT_ANNOTATIONS):
    """Freeze the actual catalogue gap, including sources for records with no existing evidence."""
    with closing(connect_readonly(database)) as base, open_index(base, evidence) as index:
        if index is None:
            raise ValueError('The evidence index and catalogue must be from the same build')
        stamp = catalogue_stamp(base)
        current = load_current_annotations(annotations)
        coverage = catalogue_coverage(index, current)
        has_tasks = {row[0] for row in base.execute('SELECT DISTINCT skill FROM catalog_tasks')}
        rows = list(base.execute('''SELECT s.id, s.title, s.repo, s.category, s.record_path,
                                           r.collection_id, r.revision, r.path, r.raw_path, r.sha256, r.blob
                                    FROM skills s JOIN sources r ON r.id=s.id ORDER BY s.id'''))
    with closing(open_ledger(ledger, create=True)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS manifest (
                        catalogue_stamp TEXT NOT NULL, representatives INTEGER NOT NULL,
                        evidence_sha256 TEXT NOT NULL, scope_sha256 TEXT NOT NULL)''')
        if saved := db.execute('SELECT catalogue_stamp FROM manifest').fetchone():
            if saved[0] != stamp:
                raise ValueError('The existing ledger is bound to a different catalogue build')
            return status(db)
        db.execute('''CREATE TABLE work (
                        id TEXT PRIMARY KEY, cohort TEXT NOT NULL, has_tasks INTEGER NOT NULL,
                        source TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', result TEXT)''')
        db.execute('''CREATE TABLE calls (
                        id INTEGER PRIMARY KEY, model TEXT NOT NULL, phase TEXT NOT NULL,
                        inputs TEXT NOT NULL, response TEXT, error TEXT,
                        input_tokens INTEGER, output_tokens INTEGER, duration_ns INTEGER)''')
        digest = hashlib.sha256()
        for row in rows:
            dimensions = coverage.get(row['id'], set())
            if dimensions - {'kind'}:
                continue
            source = dict(row)
            path = (ROOT / source['record_path']).resolve()
            source['record_sha256'] = (file_sha256(path)
                                       if path.is_relative_to(ROOT / 'data/normalized') and path.is_file() else None)
            cohort = 'kind_only' if dimensions else 'none'
            payload = json.dumps(source, ensure_ascii=False, sort_keys=True)
            digest.update(payload.encode())
            db.execute('INSERT INTO work(id,cohort,has_tasks,source) VALUES (?,?,?,?)',
                       (row['id'], cohort, row['id'] in has_tasks, payload))
        db.execute('INSERT INTO manifest VALUES (?,?,?,?)', (stamp, len(rows), file_sha256(evidence), digest.hexdigest()))
        return status(db)


def status(db):
    manifest = dict(db.execute('SELECT * FROM manifest').fetchone())
    counts = defaultdict(Counter)
    for cohort, state, count in db.execute('SELECT cohort,state,COUNT(*) FROM work GROUP BY cohort,state'):
        counts[cohort][state] = count
    usage = [dict(row) for row in db.execute('''SELECT model, phase, COUNT(*) requests,
                        SUM(error IS NOT NULL) failed, SUM(input_tokens) input_tokens,
                        SUM(output_tokens) output_tokens FROM calls GROUP BY model, phase''')]
    return {**manifest, 'cohorts': counts, 'model_usage': usage}


def require_catalogue(database, db):
    with closing(connect_readonly(database)) as source:
        stamp = catalogue_stamp(source)
    if stamp != db.execute('SELECT catalogue_stamp FROM manifest').fetchone()[0]:
        raise ValueError('The catalogue changed. The ledger retains the previous build and must be rebound before use.')


def verified_source(source):
    if not source.get('raw_path'):
        raise ValueError('No stored raw entry for this source')
    path = (ROOT / 'data/cumulative' / source['raw_path']).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError('The stored raw path lies outside the workspace')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != source['sha256']:
        raise ValueError('The stored raw bytes differ from the collected entry')
    return raw


def fixture_pass(database, db):
    """Settle entries from actual test fixture directories with their pinned path and raw entry hash."""
    require_catalogue(database, db)
    rows = list(db.execute("""SELECT id,source FROM work
        WHERE state IN ('pending','needs_model','needs_source','needs_raw','model_checked','rule_tagged')"""))
    with db:
        for row in rows:
            source = json.loads(row['source'])
            if not fixture_path(source['path']):
                continue
            try:
                raw = verified_source(source)
            except (OSError, ValueError):
                continue
            result = {'facts': [[0, 'kind', 'test_fixture', 'source_path', source['path'], None]],
                      'record_sha256': source['record_sha256'], 'raw_sha256': source['sha256'], 'raw_bytes': len(raw),
                      'source_scope': 'pinned_entry_and_test_fixture_path', 'support': 'rule'}
            db.execute("UPDATE work SET state='verified_fixture',result=? WHERE id=?",
                       (json.dumps(result, ensure_ascii=False), row['id']))
    return status(db)


def explicit_stub(raw):
    """Return an exact source line for an entry consisting of a pointer or a draft marker."""
    lines = raw.decode('utf-8').splitlines()
    start = 0
    description = ''
    if lines and lines[0].strip() == '---':
        try:
            end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == '---')
        except StopIteration:
            return None
        metadata = '\n'.join(lines[1:end])
        desc = re.search(r'^description\s*:\s*(\S.*)$', metadata, re.M | re.I)
        description = desc[1].strip(' "\'') if desc else ''
        start = end + 1
    body = [(number, text.strip()) for number, text in enumerate(lines[start:], start + 1) if text.strip()]
    if len(body) == 1 and ENTRY_POINTER.fullmatch(body[0][1]):
        return body[0]
    if len(body) <= 6 and sum(len(text) for _, text in body) <= 380:
        for number, text in body:
            if INCOMPLETE_MARKER.search(text) and not re.match(r'^(?:[-*]\s|\d+\.\s|\x60{3})', text):
                return number, text
    if not body and INCOMPLETE_MARKER.search(description):
        return next((number, text.strip()) for number, text in enumerate(lines, 1)
                    if 'description' in text.casefold() and INCOMPLETE_MARKER.search(text))
    return None


def explicit_reference(raw):
    """Return the source's self-description if there is no structured workflow in the entry."""
    lines = raw.decode('utf-8').split('\n')
    if any(PROCEDURE_HEADING.match(line) for line in lines) or sum(bool(PROCEDURE_ITEM.match(line)) for line in lines) >= 2:
        return None
    return next(((number, line.strip()) for number, line in enumerate(lines[:35], 1)
                 if not line.lstrip().startswith(('\x60\x60\x60', '~~~')) and REFERENCE_STATEMENT.search(line)), None)


def explicit_draft_reference(raw):
    lines = raw.decode('utf-8').splitlines()
    if not lines or lines[0] != '---':
        return None
    end = next((index for index, line in enumerate(lines[1:], 1) if line == '---'), None)
    if end is None:
        return None
    body = lines[end + 1:]
    if any(PROCEDURE_HEADING.match(line) or PROCEDURE_ITEM.match(line) for line in body):
        return None
    return next(((line, content.strip()) for line, content in enumerate(lines[1:end], 2)
                 if DRAFT_REFERENCE_DESCRIPTION.match(content)), None)


def external_install_pointer(lines):
    nonempty = [(number, text.strip()) for number, text in enumerate(lines, 1) if text.strip()]
    if len(nonempty) > 12 or not any(text.casefold() == 'install: external' for _, text in nonempty):
        return None
    closing_header = [number for number, text in nonempty if text == '---']
    if len(closing_header) != 2:
        return None
    content = [(number, text) for number, text in nonempty if number > closing_header[1] and not text.startswith('# ')]
    if len(content) == 1 and EXTERNAL_INSTALL_ENTRY.match(content[0][1]):
        return content[0]
    return None


def source_stub_pass(database, db, cohort=None):
    require_catalogue(database, db)
    rows = list(db.execute('''SELECT id,source,result,has_tasks,state FROM work
                             WHERE state IN ('needs_source','needs_model','needs_raw','model_checked')
                             AND (? IS NULL OR cohort=?)''',
                           (cohort, cohort)))
    with db:
        for row in rows:
            source = json.loads(row['source'])
            try:
                raw = verified_source(source)
                lines = raw.decode('utf-8').split('\n')
                proof = next(((line, text.strip()) for line, text in enumerate(lines[:20], 1)
                              if REDIRECT_DESCRIPTION.match(text)), None)
                proof = proof or external_install_pointer(lines)
                state, shape = 'verified_redirect', 'deprecated_redirect'
                if not proof and row['state'] != 'model_checked':
                    proof = explicit_stub(raw)
                    state, shape = 'verified_stub', 'placeholder'
                if not proof and not row['has_tasks']:
                    proof = explicit_draft_reference(raw)
                    if not proof and row['state'] != 'model_checked':
                        proof = explicit_reference(raw)
                    state, shape = 'verified_reference', 'reference_guide'
            except (OSError, ValueError):
                continue
            if not proof:
                continue
            line, quote = proof
            result = {'facts': [[0, 'kind', shape, 'raw_text', quote, None]],
                      'record_sha256': source['record_sha256'], 'raw_sha256': source['sha256'],
                      'raw_line': line, 'source_scope': 'pinned_entry', 'support': 'rule',
                      'previous': json.loads(row['result']) if row['result'] else None}
            db.execute('UPDATE work SET state=?,result=? WHERE id=?',
                       (state, json.dumps(result, ensure_ascii=False), row['id']))
    return status(db)


def rule_pass(database, db, cohort=None, limit=None, *, revisit=False, identifiers=None):
    """Re-evaluate pending records against the current task vocabulary and save evidence by scope."""
    require_catalogue(database, db)
    states = (
        "('pending','needs_model','needs_source','needs_raw','model_candidate','model_checked',"
        "'rule_tagged','blind_agreement','label_conflict')" if revisit else "('pending')"
    )
    sql = f'SELECT id,source,state FROM work WHERE state IN {states}'
    params = []
    if cohort:
        sql += ' AND cohort=?'
        params.append(cohort)
    if identifiers:
        sql += ' AND id IN (SELECT value FROM json_each(?))'
        params.append(json.dumps(identifiers))
    sql += " ORDER BY cohort='kind_only',id"
    if limit is not None:
        sql += ' LIMIT ?'
        params.append(limit)
    selected = list(db.execute(sql, params))
    for start in range(0, len(selected), 256):
        batch = {row['id']:row for row in selected[start:start + 256]}
        skills, _ = load_catalog(database, ids=list(batch))
        errors = attach_normalized_inputs(database, skills, include_material_kind=True)
        require_catalogue(database, db)
        with db:
            for skill in skills:
                rid = skill['id']
                before = batch[rid]
                source = json.loads(before['source'])
                identity = skill.get('input_evidence') or {}
                checked = identity.get('record_sha256')
                if rid in errors or not checked or checked != source['record_sha256']:
                    state = 'source_error'
                    result = {'error': errors.get(rid, 'SkillRecord byte identity changed')}
                else:
                    facts = [[task['position'], *fact] for task in skill['tasks'] for fact in task_evidence(task)]
                    if not facts and before['state'] not in ('pending', 'rule_tagged'):
                        continue
                    state = 'rule_tagged' if facts else 'needs_model'
                    result = {'facts': facts, 'record_sha256': checked, 'support': 'rule',
                              'source_scope': 'normalized_task_fields'}
                db.execute('UPDATE work SET state=?, result=? WHERE id=? AND state=?',
                           (state, json.dumps(result, ensure_ascii=False), rid, before['state']))
    return status(db)


def accept_decisions(database, db, path):
    """Apply explicit decisions about the exact model results given to the reviewer."""
    from tag_completion_model import open_source

    require_catalogue(database, db)
    taxonomy = evidence_values()
    with db:
        for decision in json.loads(path.read_text()):
            row = db.execute('SELECT source,state,result FROM work WHERE id=?', (decision['id'],)).fetchone()
            if row and row['state'] not in ('model_checked', 'blind_agreement', 'label_conflict', 'manual_bound', 'needs_source'):
                raise ValueError(f"No checked model candidate for {decision['id']}")
            if not row or not row['result']:
                raise ValueError(f"No result for {decision['id']}")
            origin, item = json.loads(row['source']), json.loads(row['result'])
            if any(item.get(key) != decision[key] for key in ('generation_call', 'check_call')):
                raise ValueError(f"The reviewed model result changed on {decision['id']}")
            pick = decision['decision']
            if pick == 'accept':
                value = decision['value']
                dimension = item['dimension']
                if value not in taxonomy[dimension]:
                    raise ValueError(f'Unknown reviewed tag {value}')
                content = open_source(origin)
                pos, field, quote = item['position'], item['field'], item['quote']
                if field == 'goal' and pos > 0:
                    excerpts = [content['tasks'][pos - 1]['goal']]
                elif field == 'steps' and pos > 0:
                    excerpts = [step['action'] for step in content['tasks'][pos - 1]['steps']]
                elif (field, pos) == ('summary', 0):
                    excerpts = [content.get('summary') or '']
                else:
                    raise ValueError('Unexpected evidence field for a model candidate')
                if not quote or not any(quote in excerpt for excerpt in excerpts):
                    raise ValueError(f"The selected quote is no longer in {decision['id']}")
                item.setdefault('model_value', item['value'])
                item.update({'value': value, 'facts': [[pos, dimension, value, field, quote, None]]})
                next_state = 'manual_bound'
            elif pick == 'needs_source':
                next_state = 'needs_source'
            else:
                raise ValueError(f'Unknown review decision {pick}')
            item['semantic_review'] = pick
            db.execute('UPDATE work SET state=?, result=? WHERE id=?',
                       (next_state, json.dumps(item, ensure_ascii=False), decision['id']))
    return status(db)


def bind_direct_decisions(database, db, path):
    """Save reviewed labels with the original selected field, instead of a rewritten excerpt."""
    from tag_completion_model import open_source

    require_catalogue(database, db)
    taxonomy = evidence_values()
    with db:
        for decision in json.loads(path.read_text()):
            rid, field, pos = decision['id'], decision['field'], decision['task_position']
            dimension, value = decision['dimension'], decision['value']
            if value not in taxonomy.get(dimension, {}):
                raise ValueError(f'Unknown tag {dimension}/{value}')
            row = db.execute('SELECT source,state,result FROM work WHERE id=?', (rid,)).fetchone()
            if not row or row['state'] not in ('needs_raw', 'needs_source', 'needs_model', 'model_candidate',
                                               'model_checked', 'blind_agreement', 'label_conflict', 'manual_direct',
                                               'manual_bound'):
                raise ValueError(f'Unexpected current state for {rid}')
            current = json.loads(row['result'] or '{}')
            previous = current.get('previous_model_review')
            if row['state'] == 'manual_bound':
                previous = current
                if decision.get('previous_check_call') != previous['check_call'] or not decision.get('note'):
                    raise ValueError(f'The previous model review must be identified to replace it for {rid}')
            origin = json.loads(row['source'])
            raw = verified_source(origin)
            content = open_source(origin)
            raw_line = None
            raw_action = pos == 0 and dimension == 'task_action' and not content['tasks']
            if pos == 0 and field == 'raw_text' and (dimension == 'kind' or raw_action):
                raw_line = decision['line']
                lines = raw.decode('utf-8').split('\n')
                if type(raw_line) is not int or not 1 <= raw_line <= len(lines):
                    raise ValueError(f'Invalid raw line for {rid}')
                text = lines[raw_line - 1]
                if raw_action and (decision.get('quote') != text.strip() or not decision.get('note')):
                    raise ValueError(f'Raw task action requires a reviewed source quote and note for {rid}')
            elif pos == 0 and dimension == 'kind' and field in ('title', 'summary'):
                text = content.get(field)
            elif type(pos) is int and 1 <= pos <= len(content['tasks']) and dimension != 'kind':
                task = content['tasks'][pos - 1]
                if field == 'steps':
                    text = task['steps'][decision['index']]['action']
                elif field in ('inputs', 'outputs'):
                    text = task[field][decision['index']]
                elif field in ('goal', 'when'):
                    text = task[field]
                else:
                    raise ValueError(f'Unexpected task field for {rid}')
            else:
                raise ValueError(f'Invalid evidence position for {rid}')
            if not text or not text.strip():
                raise ValueError(f'Empty evidence for {rid}')
            evidence_field = 'applicability' if field == 'when' else field
            result = {'facts': [[pos, dimension, value, evidence_field, text.strip(), None]],
                      'record_sha256': origin['record_sha256'], 'raw_sha256': origin['sha256'], 'raw_line': raw_line,
                      'support': 'direct', 'source_scope': 'pinned_entry_action' if raw_action else 'pinned_entry_and_normalized_record',
                      'decision_note': decision.get('note')}
            if previous:
                result['previous_model_review'] = previous
            db.execute("UPDATE work SET state='manual_direct',result=? WHERE id=?",
                       (json.dumps(result, ensure_ascii=False), rid))
    return status(db)


def build_preview(database, evidence, db, destination):
    """Merge checked results into a copy of the frozen baseline index."""
    require_catalogue(database, db)
    original = status(db)
    if evidence.resolve() == destination.resolve() or destination.resolve() == database.resolve():
        raise ValueError('The preview must have its own path')
    if file_sha256(evidence) != original['evidence_sha256']:
        raise ValueError('Supply the exact baseline evidence snapshot used to create the ledger')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
    applied = Counter()
    catalog = evidence_values()
    try:
        with closing(connect_readonly(evidence)) as source, closing(sqlite3.connect(temporary)) as target:
            source.backup(target)
            with target:
                target.execute('''CREATE TABLE IF NOT EXISTS completion_evidence (
                    skill TEXT, task_position INTEGER, dimension TEXT, value_id TEXT,
                    model TEXT, raw_line INTEGER, PRIMARY KEY (skill,task_position,dimension,value_id)) WITHOUT ROWID''')
                rows = db.execute("""SELECT id,source,state,result FROM work
                    WHERE state IN ('rule_tagged','verified_fixture','verified_stub','verified_reference','verified_redirect',
                                    'manual_bound','manual_direct')""")
                for row in rows:
                    result, origin = json.loads(row['result']), json.loads(row['source'])
                    path = (ROOT / origin['record_path']).resolve()
                    if not path.is_relative_to(ROOT / 'data/normalized') or not path.is_file():
                        raise ValueError(f"Invalid normalized record path for {row['id']}")
                    if file_sha256(path) != result['record_sha256']:
                        raise ValueError(f"Normalized record changed since tagging {row['id']}")
                    facts = result['facts']
                    if not all(dimension in catalog and value in catalog[dimension]
                               for _pos, dimension, value, _field, _quote, _role in facts):
                        raise ValueError(f"Unknown value in checked results for {row['id']}")
                    if row['state'] in ('manual_direct', 'verified_fixture', 'verified_stub', 'verified_reference',
                                        'verified_redirect'):
                        verified_source(origin)
                        if all(fact[1] == 'kind' for fact in facts):
                            target.execute("DELETE FROM evidence WHERE skill=? AND dimension='kind'", (row['id'],))
                    target.executemany('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?)',
                                       [(row['id'], *fact) for fact in facts])
                    if row['state'] in ('manual_bound', 'manual_direct', 'verified_stub', 'verified_reference', 'verified_redirect'):
                        target.executemany('INSERT OR REPLACE INTO completion_evidence VALUES (?,?,?,?,?,?)',
                                           [(row['id'], *fact[:3], result.get('model'), result.get('raw_line')) for fact in facts])
                    target.execute('INSERT OR IGNORE INTO input_sources VALUES (?,?)', (row['id'], result['record_sha256']))
                    applied[row['state']] += 1
                refinements = refresh_literal_evidence(target, database)
                search_updates = refresh_search_evidence(target, database)
                report = json.loads(target.execute('SELECT report FROM meta').fetchone()[0])
                report.update({'tagged': target.execute('SELECT COUNT(DISTINCT skill) FROM evidence').fetchone()[0],
                               'facts': target.execute('SELECT COUNT(*) FROM evidence').fetchone()[0],
                               'with_task_tags': target.execute("SELECT COUNT(DISTINCT skill) FROM evidence WHERE dimension<>'kind'").fetchone()[0],
                               'by_dimension': dict(target.execute('SELECT dimension,COUNT(DISTINCT skill) FROM evidence GROUP BY dimension')),
                               'completion_scope_sha256': original['scope_sha256'], 'completion_applied': applied,
                               'literal_refinements': refinements, 'search_updates': search_updates})
                target.execute('UPDATE meta SET report=?', (json.dumps(report),))
            if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('The preview SQLite did not pass quick_check')
        require_catalogue(database, db)
        temporary.replace(destination)
        return report
    finally:
        temporary.unlink(missing_ok=True)


def dispatch(args, parser):
    if args.command == 'prepare':
        return prepare(args.database, args.evidence or args.database.with_name(FILENAME), args.ledger, args.annotations)
    with closing(open_ledger(args.ledger)) as db:
        if args.command == 'rules':
            return rule_pass(args.database, db, args.cohort, args.limit, revisit=args.revisit, identifiers=args.ids)
        if args.command == 'fixtures':
            return fixture_pass(args.database, db)
        if args.command == 'source-stubs':
            return source_stub_pass(args.database, db, args.cohort)
        if args.command == 'accept-decisions':
            if not args.decisions:
                parser.error('accept-decisions requires --decisions')
            return accept_decisions(args.database, db, args.decisions)
        if args.command == 'direct-decisions':
            if not args.decisions:
                parser.error('direct-decisions requires --decisions')
            return bind_direct_decisions(args.database, db, args.decisions)
        if args.command == 'preview':
            if not args.out:
                parser.error('preview requires --out')
            return build_preview(args.database, args.evidence or args.database.with_name(FILENAME), db, args.out)
        if args.command in ('generate', 'retry-source', 'check', 'blind-check'):
            from tag_completion_model import CHECK_MODEL, MODEL, run_phase

            if not 1 <= args.batch_size <= 48:
                parser.error('--batch-size must be between 1 and 48')
            require_catalogue(args.database, db)
            run_phase(db, args.command, CHECK_MODEL if args.command in ('check', 'blind-check') else MODEL,
                      args.cohort, args.limit, args.batch_size)
        return status(db)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'status', 'rules', 'fixtures', 'source-stubs', 'preview',
                                           'generate', 'retry-source', 'check', 'blind-check',
                                           'accept-decisions', 'direct-decisions'))
    parser.add_argument('--database', type=Path, default=DEFAULT_DATABASE)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--ledger', type=Path, default=DEFAULT_WORK)
    parser.add_argument('--annotations', type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument('--cohort', choices=('none', 'kind_only'))
    parser.add_argument('--limit', type=int)
    parser.add_argument('--ids', nargs='+')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--decisions', type=Path)
    parser.add_argument('--batch-size', type=int, default=24)
    parser.add_argument('--revisit', action='store_true')
    parser.add_argument('--wait-lock', action='store_true')
    args = parser.parse_args()
    if args.command in ('status', 'preview'):
        result = dispatch(args, parser)
    else:
        with writer_lock(args.ledger, wait=args.wait_lock):
            result = dispatch(args, parser)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
