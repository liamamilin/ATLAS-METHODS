"""Measure published tag coverage and source signals in the local catalogue."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from enrichment import (
    ADDITIONAL_PATTERNS, DIMENSIONS, SPREADSHEET_PATTERN, Store, attach_normalized_inputs, connect_readonly,
    enforce_acceptance_invariant, load_catalog, quote_mentions, satisfies, task_source_text, value_catalog, value_label,
)
from task_search import TAG_PATTERNS
from taxonomy import term_pattern


INPUT_PATTERNS = {
    'spreadsheet': SPREADSHEET_PATTERN,
    'image': term_pattern('图像文件|图片文件|图像 URL|图片 URL|截图|png|jpeg|jpg|webp|image file|image url|screenshot'),
    'repository': term_pattern('代码仓库|git 仓库|git repository|local repository|repository path|source repository'),
    'audio': term_pattern('音频文件|录音文件|音频路径|音频流|音频片段|audio file|audio path|audio chunks|wav|mp3|flac|m4a'),
}
OUTPUT_PATTERNS = {
    'spreadsheet': SPREADSHEET_PATTERN,
    'report': term_pattern('报告|report|reports'),
    'configuration': term_pattern('配置文件|config file|configuration file'),
    'document': term_pattern('文档文件|文档草稿|word 文档|docx'),
    'code': term_pattern('源代码文件|源代码示例|完整代码|可运行代码|source code'),
    'image': term_pattern('图像文件|图片文件|截图文件|image file|png file'),
}


def inspect_task_input_signals(database, *, task_signals=None):
    """Find candidate values appearing in aligned inputs and absent from the earlier evidence for that task."""
    skills, _ = load_catalog(database)
    signal_ids = defaultdict(set)
    counts = Counter()
    errors = {}
    for start in range(0, len(skills), 512):
        batch = [skill for skill in skills[start:start + 512] if skill['tasks']]
        errors.update(attach_normalized_inputs(database, batch))
        for skill in batch:
            if skill['id'] in errors:
                continue
            counts['records_aligned'] += 1
            found_new_input_text = False
            for task in skill['tasks']:
                if not task['inputs']:
                    continue
                counts['tasks_with_inputs'] += 1
                previous = (skill['summary'] + '\n' + task_source_text(task, with_inputs=False)).casefold()
                if any(value.casefold() not in previous for value in task['inputs']):
                    counts['tasks_with_new_input_text'] += 1
                    found_new_input_text = True
                inputs = '\n'.join(task['inputs']).casefold()
                for value_id, pattern in INPUT_PATTERNS.items():
                    if not pattern.search(inputs):
                        continue
                    key = ('input_kind', value_id)
                    if task_signals is not None:
                        task_signals[key].add((skill['id'], task['position']))
                    if not pattern.search(previous):
                        signal_ids[key].add(skill['id'])
                        counts['signal_tasks_' + value_id] += 1
            if found_new_input_text:
                counts['records_with_new_input_text'] += 1
    return signal_ids, counts, errors


def write_pending(out, states, signal_ids, accepted_ids, snapshot, catalogue_as_of, input_errors=None, *,
                  task_signals=None, accepted_tasks=None):
    input_errors = input_errors or {}
    task_signals = task_signals or {}
    accepted_tasks = accepted_tasks or {}
    missing = defaultdict(list)
    for key in sorted(signal_ids.keys() | task_signals.keys()):
        dimension, value_id = key
        pending_tasks = defaultdict(list)
        for record_id, position in sorted(task_signals.get(key, set()) - accepted_tasks.get(key, set())):
            pending_tasks[record_id].append(position)
        uncovered = signal_ids.get(key, set()) - accepted_ids.get(key, set())
        for record_id in uncovered | pending_tasks.keys():
            signal = {'dimension': dimension, 'value_id': value_id}
            if record_id in pending_tasks:
                signal['task_positions'] = pending_tasks[record_id]
            missing[record_id].append(signal)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=out.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            count = 0
            for record_id, state in sorted(states.items()):
                if state == 'annotation_with_value' and record_id not in missing and record_id not in input_errors:
                    continue
                row = {'record_id': record_id, 'state': state, 'candidate_signals': missing.get(record_id, []),
                       'snapshot': snapshot, 'catalogue_as_of': catalogue_as_of}
                if record_id in input_errors:
                    row['input_evidence_error'] = input_errors[record_id]
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
                count += 1
            stream.close()
            temporary.replace(out)
        finally:
            temporary.unlink(missing_ok=True)
    return count


def audit(database, enrichment, snapshot=None, pending_out=None, *, task_inputs=False):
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
    task_signals = defaultdict(set)
    accepted_ids = defaultdict(set)
    accepted_tasks = defaultdict(set)
    legacy_ids = defaultdict(set)
    record_states = {}
    review_statuses = Counter()
    requirements = value_catalog()['requirements']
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
                    key = (dimension, value_id)
                    tag_keys.add(key)
                    scope = item.get('scope') or {}
                    position = scope.get('task_position')
                    if scope.get('level') == 'task' and type(position) is int:
                        accepted_tasks[key].add((record_id, position))
            for key in tag_keys:
                accepted_ids[key].add(record_id)
            record_states[record_id] = 'annotation_with_value' if tag_keys else 'annotation_without_value'
            review_statuses[(annotation.get('quality') or {}).get('model_review') or 'untracked'] += 1

        for record_id, text in connection.execute('SELECT id, summary FROM skills'):
            folded = text.casefold()
            for key, pattern in ADDITIONAL_PATTERNS.items():
                if pattern.search(folded):
                    signal_ids[key].add(record_id)
            for value_id in requirements:
                if quote_mentions('requirements', value_id, folded):
                    signal_ids['requirements', value_id].add(record_id)
        task_count = 0
        for record_id, position, goal, when, outputs, tags in connection.execute(
                'SELECT skill, position, goal, applicability, outputs, tags FROM catalog_tasks'):
            task_count += 1
            text = '\n'.join((goal, when, outputs)).casefold()
            goal_text = goal.casefold()
            output_text = outputs.casefold()
            matches = [key for key, pattern in ADDITIONAL_PATTERNS.items() if pattern.search(text)]
            matches.extend(('task_action', key) for key, pattern in TAG_PATTERNS['action'].items() if pattern.search(goal_text))
            matches.extend(('output_kind', key) for key, pattern in OUTPUT_PATTERNS.items() if pattern.search(output_text))
            matches.extend(('requirements', key) for key in requirements if quote_mentions('requirements', key, text))
            for key in matches:
                signal_ids[key].add(record_id)
                task_signals[key].add((record_id, position))
            task_tags = json.loads(tags)
            for kind in ('action', 'tool'):
                if task_tags.get(kind):
                    legacy_ids[kind].add(record_id)

    states = Counter(record_states.values())
    signal_keys = [*ADDITIONAL_PATTERNS, *(('task_action', key) for key in TAG_PATTERNS['action']),
                   *(('requirements', key) for key in requirements), *(('output_kind', key) for key in OUTPUT_PATTERNS)]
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
             'signal_without_value': len(signal_ids[dimension, value_id] - accepted_ids[dimension, value_id]),
             'tasks_with_signal': len(task_signals[dimension, value_id]),
             'tasks_without_value': len(task_signals[dimension, value_id] - accepted_tasks[dimension, value_id])}
            for dimension, value_id in signal_keys
        ],
        'source_signal_scope': 'Literal candidates in summaries and tasks. Counts do not estimate recall or quality.',
    }
    input_errors = {}
    if task_inputs:
        input_signals, counts, input_errors = inspect_task_input_signals(database, task_signals=task_signals)
        report['task_input_signals'] = {
            'scope': 'Literal candidates in aligned SkillRecord task inputs outside the earlier supplied task evidence.',
            'records_aligned': counts['records_aligned'], 'records_with_errors': len(input_errors),
            'records_with_new_input_text': counts['records_with_new_input_text'],
            'tasks_with_inputs': counts['tasks_with_inputs'], 'tasks_with_new_input_text': counts['tasks_with_new_input_text'],
            'values': [
                {'value_id': value_id, 'tasks': counts['signal_tasks_' + value_id],
                 'records': len(input_signals['input_kind', value_id]),
                 'records_without_accepted_value': len(input_signals['input_kind', value_id] - accepted_ids['input_kind', value_id]),
                 'candidate_input_tasks': len(task_signals['input_kind', value_id]),
                 'candidate_input_tasks_without_value': len(task_signals['input_kind', value_id] - accepted_tasks['input_kind', value_id])}
                for value_id in INPUT_PATTERNS
            ],
        }
        for key, record_ids in input_signals.items():
            signal_ids[key].update(record_ids)
    if pending_out is not None:
        report['pending_rows'] = write_pending(pending_out, record_states, signal_ids, accepted_ids, snapshot, meta.get('as_of'),
                                               input_errors, task_signals=task_signals, accepted_tasks=accepted_tasks)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path('data/library/catalog.sqlite3'))
    parser.add_argument('--enrichment', type=Path, default=Path('data/library/enrichment'))
    parser.add_argument('--snapshot', help='Check this historical enrichment snapshot against the specified catalogue')
    parser.add_argument('--out', type=Path, help='Save a local copy of the printed report')
    parser.add_argument('--pending-out', type=Path, help='Write pending representatives and unchecked signals as local JSONL')
    parser.add_argument('--include-task-inputs', action='store_true', help='Also check aligned SkillRecord task inputs for candidate signals')
    args = parser.parse_args()
    result = audit(args.database, args.enrichment, args.snapshot, args.pending_out, task_inputs=args.include_task_inputs)
    output = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding='utf-8')
    print(output, end='')


if __name__ == '__main__':
    main()
