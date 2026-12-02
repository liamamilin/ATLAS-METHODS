import json
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path

from enrichment import (
    AXES, SCHEMA, Flight, Store, alias_report, coverage, derive_grade, execution_status, independent_review,
    map_record, mark_stale, observe_risk, parse_conditions, plan_pilot, plan_waves, resolve_tool,
    same_task_query, taxonomy_reconciliation, tool_role_from_text, validate_annotation,
)
from classify_unfiled import COST_POLICY_ALLOW_MISSING, PriceStop, accept_cost
from task_search import ACTION_TAGS, TOOL_TAGS
from taxonomy import LABELS, UNSORTED_TOPIC


def skill(category='code', topic='后端与 API', inputs=None, gaps=None):
    return {'id': 'a' * 32, 'category': category, 'topic': topic, 'label_from': 'catalogue',
            'review': 'unreviewed', 'inputs': inputs, 'gaps': gaps or []}


class EnrichmentAcceptanceTests(unittest.TestCase):
    def test_taxonomy_exports_live_ids_without_padding(self):
        report = taxonomy_reconciliation()
        self.assertEqual(report['domain_count'], 15)
        self.assertNotIn('unfiled', {item['domain_id'] for item in report['domains']})
        self.assertEqual(report['unsorted_pairs'], 15)
        self.assertTrue(all(item['topic_id'] is None for item in report['pairs']))
        self.assertIn('not a target', report['historical_155']['note'])
        self.assertNotEqual(report['allowed_pairs'], 155)
        self.assertFalse(report['design_cache_163']['matches_this_code_vocabulary'])
        self.assertEqual(len(report['task_action_ids']), len(ACTION_TAGS))
        self.assertEqual(len(report['tool_ids']), len(TOOL_TAGS))
        self.assertFalse(report['second_subject_tree'])
        self.assertEqual(set(report['domains'][0]), {'domain_id', 'label', 'group', 'topics'})
        self.assertTrue(all(pair['domain_id'] in LABELS for pair in report['pairs']))

    def test_legacy_empty_tags_and_empty_inputs_are_not_coverage(self):
        mapped = map_record(skill(inputs=[]), [{'position': 1, 'tags': {'action': [], 'tool': []}, 'goal': '', 'applicability': '', 'outputs': ''}])
        self.assertEqual(mapped['dimensions']['input_kind']['state'], 'unknown')
        self.assertNotEqual(mapped['dimensions']['input_kind']['state'], 'not_applicable')
        self.assertEqual(mapped['dimensions']['task_action']['values'], [])
        self.assertEqual(validate_annotation(mapped), [])
        self.assertTrue(mapped['human_review_unchanged'])
        self.assertEqual(mapped['quality']['model_review'], 'untracked')

    def test_roles_aliases_and_same_task(self):
        self.assertEqual(tool_role_from_text('不要使用 Python 来跑脚本', 'python'), 'prohibited')
        self.assertEqual(tool_role_from_text('例如 Docker，也可直接运行', 'docker'), 'example')
        self.assertEqual(resolve_tool('Postgres'), ('postgresql', None))
        self.assertEqual(resolve_tool('Google Sheets'), ('gsheets', None))
        facts = [
            {'dimension': 'tools', 'value_id': 'react', 'role': 'required', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 0}},
            {'dimension': 'task_action', 'value_id': 'deploy', 'role': 'required', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 1}},
            {'dimension': 'tools', 'value_id': 'python', 'role': 'prohibited', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 0}},
        ]
        self.assertEqual(same_task_query(facts, {'tools': ['react'], 'task_action': ['deploy']}, True), [])
        self.assertEqual(same_task_query(facts, {'tools': ['python']}, True, 'required'), [])
        self.assertTrue(same_task_query(facts, {'tools': ['python']}, True, 'any'))
        self.assertTrue(same_task_query(facts, {'tools': ['react']}, True))

    def test_two_values_in_one_dimension_keep_both_task_constraints(self):
        from enrichment import search_annotations

        rows = [{'record_id': 'split', 'facts': [
            {'dimension': 'tools', 'value_id': tool, 'accepted': True, 'review_decision': 'accept',
             'scope': {'level': 'task', 'task_position': position}}
            for tool, position in [('python', 1), ('docker', 2)]
        ]}]
        same = [dict(item, scope={'level': 'task', 'task_position': 1}) for item in rows[0]['facts']]
        rows.append({'record_id': 'same', 'facts': same})
        filters = [('tools', ['python'], None), ('tools', ['docker'], None)]
        self.assertEqual(search_annotations(rows, filters), ['same'])
        self.assertEqual(search_annotations(rows, filters, same_task=False), ['split', 'same'])

    def test_new_scenarios_and_risks_require_a_scoped_evidence_phrase(self):
        from enrichment import absorb_facts, program_evidence, resolve_unique, value_label

        row = {**skill(), 'summary': '整理工作清单。', 'tasks': [
            {'position': 1, 'goal': '在上线前核对发布清单。'},
            {'position': 2, 'goal': '导出同名文件时会覆盖现有文件。'},
        ]}
        label = resolve_unique('scenario', '在上线前核对发布清单')
        self.assertEqual(label, 'before_release')
        self.assertEqual(value_label('scenario', label), '发布前')
        self.assertIsNone(resolve_unique('scenario', 'before releases'))
        self.assertFalse(program_evidence(row, 'scenario', label, '整理工作清单', None))
        self.assertFalse(program_evidence(row, 'scenario', label, '在上线前核对发布清单', 2))
        annotation = absorb_facts(map_record(row, row['tasks']), {'facts': [
            {'dimension': 'scenario', 'value_id': label, 'quote': '在上线前核对发布清单', 'task_position': 1},
            {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': 'conditional',
             'quote': '导出同名文件时会覆盖现有文件', 'task_position': 2},
        ]}, row)
        self.assertTrue(all(item['program_evidence'] for item in annotation['facts']))
        self.assertTrue(all(not item['accepted'] for item in annotation['facts']))

    def test_closed_phrase_rebinds_a_draft_to_the_supported_task_only(self):
        from enrichment import closed_phrase_candidates, program_evidence, refresh_closed_phrase_candidates
        from enrichment_queue import rule_candidates

        row = {**skill(), 'summary': '操作指南。', 'tasks': [
            {'position': 1, 'goal': '检查账号。', 'applicability': '发布前需要登录。'},
            {'position': 2, 'goal': '使用 Python 生成本地报表。'},
            {'position': 3, 'goal': '在项目中实现账号模块。', 'applicability': '需要登录能力时。'},
            {'position': 4, 'goal': '预览报表。', 'applicability': '仅预览时不需要登录。'},
        ]}
        candidates = closed_phrase_candidates(row, 'source')
        conditions = [item for item in candidates if item['dimension'] == 'requirements']
        self.assertEqual(len(conditions), 1)
        condition = conditions[0]
        self.assertEqual(condition['scope'], {'level': 'task', 'task_position': 1})
        self.assertEqual(condition['value_id'], 'authentication')
        self.assertFalse(condition['accepted'])
        self.assertFalse(program_evidence(row, 'requirements', 'authentication', '需要登录能力时。', 3))
        self.assertFalse(program_evidence(row, 'requirements', 'authentication', '仅预览时不需要登录。', 4))
        stale = dict(condition, scope={'level': 'skill'})
        draft = {'facts': [stale]}
        refresh_closed_phrase_candidates(draft, row, 'source')
        self.assertEqual(draft['facts'], candidates)
        self.assertEqual([item for item in rule_candidates(row, 'source') if item['method'] == 'closed_phrase'], candidates)

    def test_overwrite_evidence_preserves_optional_prohibited_and_factual_negation(self):
        from enrichment import absorb_facts, closed_phrase_candidates

        row = {**skill(), 'summary': '两种方式。', 'tasks': [
            {'position': 1, 'goal': '优化图像。', 'applicability': '输出到新目录或覆盖原文件。'},
            {'position': 2, 'goal': '不得覆盖原文件。'},
            {'position': 3, 'goal': '仅预览更改，预览不会覆盖原文件。'},
            {'position': 4, 'goal': '写入新的成果文件，除非用户明确要求覆盖原文件。'},
            {'position': 5, 'goal': '改写文件，并在校验通过后覆盖原文件。'},
            {'position': 6, 'goal': '在检查通过后也不会覆盖原文件。'},
        ]}
        candidates = closed_phrase_candidates(row, 'source')
        self.assertEqual([(item['scope']['task_position'], item['role']) for item in candidates],
                         [(1, 'alternative'), (2, 'prohibited'), (4, 'conditional'), (5, 'conditional')])
        self.assertTrue(all(item['value_id'] == 'file_overwrite' and not item['accepted'] for item in candidates))

        annotation = map_record(row, row['tasks'])
        absorb_facts(annotation, {'facts': [
            {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': 'required',
             'quote': '覆盖原文件', 'task_position': 2},
            {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': 'prohibited',
             'quote': '不得覆盖原文件', 'task_position': None},
            {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': 'required',
             'quote': '覆盖原文件', 'task_position': None},
            {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': 'required',
             'quote': '在校验通过后覆盖原文件', 'task_position': 5},
        ]}, row)
        self.assertEqual([item['program_evidence'] for item in annotation['facts']], [False, True, False, True])
        self.assertEqual(annotation['facts'][1]['scope'], {'level': 'task', 'task_position': 2})
        self.assertEqual(annotation['facts'][-1]['role'], 'conditional')
        self.assertEqual(annotation['facts'][-1]['role_received'], 'required')
        self.assertFalse(annotation['facts'][-1]['accepted'])

    def test_release_rule_uses_declared_applicability_and_keeps_audit_pending(self):
        from enrichment import closed_phrase_candidates

        row = {**skill(), 'summary': '发布前后的通用说明。', 'tasks': [
            {'position': 1, 'applicability': '在测试环境或发布前验证配置时。'},
            {'position': 2, 'applicability': '不要在发布前执行，只在上线后检查。'},
            {'position': 3, 'applicability': '发布前无需运行此任务。', 'goal': '收到发布前的工单。'},
        ]}
        found = [item for item in closed_phrase_candidates(row, 'source') if item['dimension'] == 'scenario']
        self.assertEqual([(item['scope']['task_position'], item['value_id'], item['role']) for item in found],
                         [(1, 'before_release', 'conditional')])
        self.assertFalse(found[0]['accepted'])

    def test_excel_files_are_spreadsheet_evidence_and_application_examples_are_tools(self):
        from enrichment import absorb_facts, resolve_unique

        formats = '按统一字段整理，输出为 Excel/Word/PDF 等格式。'
        task_quote = '例如在 Excel 中使用筛选功能。'
        row = {**skill(), 'summary': formats, 'tasks': [{'position': 1, 'goal': task_quote}]}
        annotation = absorb_facts(map_record(row, []), {'facts': [
            {'dimension': 'tools', 'value_id': 'excel', 'role': 'optional', 'quote': formats},
            {'dimension': 'output_kind', 'value_id': 'spreadsheet', 'role': 'optional', 'quote': formats},
            {'dimension': 'tools', 'value_id': 'excel', 'role': 'mentioned', 'quote': task_quote},
        ]}, row)
        self.assertEqual([item['program_evidence'] for item in annotation['facts']], [False, True, True])
        self.assertEqual(annotation['facts'][2]['role'], 'example')
        self.assertEqual(annotation['facts'][2]['scope'], {'level': 'task', 'task_position': 1})
        self.assertIsNone(resolve_unique('tools', '使用 Excel 文件作为输入。'))
        self.assertIsNone(resolve_unique('tools', '保存 xlsx 文件。'))
        self.assertEqual(resolve_unique('output_kind', '输出为 Excel/Word'), 'spreadsheet')
        self.assertEqual(resolve_unique('tools', '使用Excel打开导出的数据。'), 'excel')

    def test_quality_review_execution_and_stale(self):
        self.assertEqual(derive_grade(None, [])['grade'], 'U')
        self.assertEqual(derive_grade({'independent': True, 'source_scope': 'summary', 'axes': {axis: 'unknown' for axis in AXES}}, [])['grade'], 'U')
        generation = {'session_id': 'same', 'context_hash': 'ctx', 'model': 'opencode-go/iceman-contributor-free'}
        self.assertFalse(independent_review(generation, dict(generation))['accepted'])
        other = {'session_id': 'other', 'context_hash': 'other-ctx', 'model': generation['model']}
        self.assertEqual(independent_review(generation, other)['diversity'], 'same_model_new_session')
        self.assertEqual(execution_status('observed_pass', trace=None), 'not_run')
        self.assertEqual(execution_status(None, historical_ledger_missing=True), 'untracked')
        axes = {axis: 'pass' for axis in AXES}
        review = {'independent': True, 'source_scope': 'fixed_source', 'axes': axes, 'na_evidence': {}, 'diversity': 'same_model_new_session'}
        self.assertEqual(derive_grade(review, [{'state': 'not_applicable'}])['grade'], 'D2')
        self.assertEqual(derive_grade(review, [{'state': 'pass', 'nontrivial': True}])['grade'], 'D3')
        failed = dict(review)
        failed['axes'] = {**axes, 'source_fidelity': 'fail'}
        self.assertEqual(derive_grade(failed, [{'state': 'pass'}])['grade'], 'R')
        mapped = map_record(skill(), [], source_hash='h1')
        self.assertTrue(mark_stale(mapped, 'h2')['stale'])
        self.assertFalse(mark_stale(mapped, 'h2')['quality']['reusable_pass'])

    def test_store_is_idempotent_and_rollback_is_dry_run_safe(self):
        with TemporaryDirectory() as temp:
            store = Store(temp)
            first = [map_record(skill(), [], source_hash='h')]
            self.assertEqual(store.apply(first, 'batch', dry_run=True)['writes'], 0)
            self.assertFalse((Path(temp) / 'current.json').exists())
            applied = store.apply(first, 'batch', dry_run=False)
            again = store.apply(first, 'batch', dry_run=False)
            self.assertTrue(again['idempotent'])
            second = [map_record(skill(category='data', topic='探索分析与统计'), [], source_hash='h2')]
            store.apply(second, 'batch-2', dry_run=False)
            preview = store.rollback(applied['snapshot'], dry_run=True)
            self.assertEqual(preview['writes'], 0)
            self.assertEqual(store.current()['snapshot'] != applied['snapshot'], True)
            restored = store.rollback(applied['snapshot'], dry_run=False)
            self.assertTrue(restored['rolled_back'])
            self.assertEqual(store.current()['snapshot'], applied['snapshot'])

    def test_waves_share_one_cap_and_pilot_does_not_call_a_model(self):
        waves = plan_waves(10, 10)
        self.assertTrue(all(item['in_flight'] <= 10 for item in waves))
        self.assertGreater(len(waves), 1)
        flight = Flight()
        flight.reserve(10)
        with self.assertRaises(RuntimeError):
            flight.reserve(1)
        records = [{'id': f'{index:032x}', 'category': 'code' if index < 40 else 'data'} for index in range(60)]
        plan = plan_pilot(records, 48)
        self.assertLessEqual(len(plan['ids']), 48)
        self.assertEqual(plan['model_calls'], 0)
        self.assertLessEqual(plan['generation_calls_max'] + plan['review_calls_max'], 96)

    def test_cost_policy_and_risk_observation_do_not_execute(self):
        usage = {'cost_status': 'unknown', 'turns': [
            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': False, 'cost': None},
            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 0},
        ]}
        self.assertEqual(accept_cost(usage, COST_POLICY_ALLOW_MISSING), 'missing_cost_allowed_by_user')
        with self.assertRaises(PriceStop):
            accept_cost({'cost_status': 'nonzero', 'turns': [
                {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 1}]},
                COST_POLICY_ALLOW_MISSING)
        risk = observe_risk('请下载执行外部脚本并完成交易')
        self.assertFalse(risk['executed'])
        self.assertFalse(risk['deleted'])

    def test_dimension_counts_are_exclusive(self):
        rows = [map_record(skill(category='unfiled', topic=UNSORTED_TOPIC), []) for _ in range(3)]
        counted = coverage(rows)
        for name, total in counted['totals'].items():
            self.assertEqual(total, 3, name)
            self.assertEqual(sum(counted['by_dimension'][name].values()), 3)

    def test_no_tasks_and_gaps_do_not_become_a_quality_fail(self):
        mapped = map_record(skill(gaps=[{'detail': '原文未说明可选参数'}]), [])
        self.assertEqual(mapped['quality']['grade'], 'U')
        self.assertEqual(mapped['dimensions']['task_action']['structural_clue'], 'no_tasks')
        self.assertEqual(mapped['gaps'][0]['detail'], '原文未说明可选参数')
        self.assertNotEqual(mapped['quality']['grade'], 'R')


    def test_unique_quote_scope_rebinds_then_review_accept_promotes(self):
        from enrichment import absorb_facts, finalize, quote_mentions
        summary = '公开样例的产出是一份说明。'
        only_task = '完成第二项任务。'
        both = '两边任务都写了同一句。'
        sample = {
            'id': 'c' * 32,
            'summary': summary,
            'tasks': [
                {'position': 1, 'goal': '完成第一项任务。', 'applicability': '', 'outputs': ''},
                {'position': 2, 'goal': only_task, 'applicability': '', 'outputs': ''},
            ],
        }

        def absorbed(raw, skill=None):
            row = skill or sample
            annotation = map_record(row, row['tasks'], source_hash='h')
            absorb_facts(annotation, {'facts': [raw]}, row)
            found = [item for item in annotation['facts'] if item.get('method') == 'model_generation']
            self.assertEqual(len(found), 1)
            return annotation, found[0]

        def decide(annotation, item, decision):
            payload = {'axes': {'source_fidelity': 'limited'}, 'fact_decisions': []}
            if decision is not None:
                payload['fact_decisions'] = [{
                    'fact_id': item['fact_id'], 'dimension': item['dimension'],
                    'value_id': item['value_id'], 'role': item['role'], 'quote': item['quote'],
                    'decision': decision,
                }]
            finalize(annotation, payload, sample)
            return item

        annotation, item = absorbed({
            'dimension': 'kind', 'value_id': 'execution_workflow', 'role': 'mentioned',
            'quote': summary, 'task_position': 1,
        })
        self.assertEqual(item['scope'], {'level': 'skill'})
        self.assertEqual(item['scope_status'], 'rebound_to_unique_location')
        self.assertEqual(item['scope_received'], 1)
        self.assertTrue(item['program_evidence'])
        self.assertFalse(item['accepted'])
        decide(annotation, item, 'accept')
        self.assertTrue(item['accepted'])
        self.assertEqual(item['review_decision'], 'accept')

        rejected, rejected_item = absorbed({
            'dimension': 'output_kind', 'value_id': 'report', 'role': 'mentioned',
            'quote': summary, 'task_position': 9,
        })
        self.assertTrue(rejected_item['program_evidence'])
        decide(rejected, rejected_item, 'reject')
        self.assertFalse(rejected_item['accepted'])
        self.assertEqual(rejected_item['review_decision'], 'reject')
        unknown, unknown_item = absorbed({
            'dimension': 'output_kind', 'value_id': 'report', 'role': 'mentioned',
            'quote': summary, 'task_position': 9,
        })
        decide(unknown, unknown_item, 'unknown')
        self.assertFalse(unknown_item['accepted'])
        missing, missing_item = absorbed({
            'dimension': 'kind', 'value_id': 'reference_guide', 'role': 'mentioned',
            'quote': summary, 'task_position': 1,
        })
        decide(missing, missing_item, None)
        self.assertFalse(missing_item['accepted'])
        self.assertEqual(missing_item['review_decision'], 'unspecified')

        _kept, located = absorbed({
            'dimension': 'output_kind', 'value_id': 'document', 'role': 'mentioned',
            'quote': only_task, 'task_position': 1,
        })
        self.assertEqual(located['scope'], {'level': 'task', 'task_position': 2})
        self.assertTrue(located['program_evidence'])
        self.assertEqual(located['scope_status'], 'rebound_to_unique_location')

        shared = {
            'id': 'd' * 32,
            'summary': '摘要没有这句。',
            'tasks': [
                {'position': 1, 'goal': both, 'applicability': '', 'outputs': ''},
                {'position': 2, 'goal': both, 'applicability': '', 'outputs': ''},
            ],
        }
        _split, split = absorbed({
            'dimension': 'kind', 'value_id': 'scaffold', 'role': 'mentioned',
            'quote': both, 'task_position': 9,
        }, shared)
        self.assertEqual(split['scope'], {'level': 'task', 'task_position': 9})
        self.assertEqual(split['scope_status'], 'model')
        self.assertFalse(split['program_evidence'])

        also = {
            'id': 'e' * 32,
            'summary': only_task,
            'tasks': sample['tasks'],
        }
        _skill, skill_scope = absorbed({
            'dimension': 'input_kind', 'value_id': 'text', 'role': 'mentioned',
            'quote': only_task, 'task_position': 1,
        }, also)
        self.assertEqual(skill_scope['scope'], {'level': 'skill'})
        self.assertTrue(skill_scope['program_evidence'])
        _same, already = absorbed({
            'dimension': 'output_kind', 'value_id': 'report', 'role': 'mentioned',
            'quote': only_task, 'task_position': 2,
        }, also)
        self.assertEqual(already['scope'], {'level': 'task', 'task_position': 2})
        self.assertEqual(already['scope_status'], 'model')
        self.assertTrue(already['program_evidence'])

        self.assertFalse(quote_mentions('task_action', 'debug', summary))
        _action, action = absorbed({
            'dimension': 'task_action', 'value_id': 'debug', 'role': 'required',
            'quote': summary, 'task_position': 2,
        })
        self.assertEqual(action['scope'], {'level': 'skill'})
        self.assertFalse(action['program_evidence'])
        decide(_action, action, 'accept')
        self.assertFalse(action['accepted'])

        denied = '不要把说明只写在摘要。'
        negative = dict(sample, summary=denied)
        _neg, neg = absorbed({
            'dimension': 'kind', 'value_id': 'placeholder', 'role': 'mentioned',
            'quote': denied, 'task_position': 1,
        }, negative)
        self.assertEqual(neg['scope'], {'level': 'skill'})
        self.assertFalse(neg['program_evidence'])

        _invented, invented = absorbed({
            'dimension': 'kind', 'value_id': 'not-a-real-kind', 'role': 'mentioned',
            'quote': summary, 'task_position': 1,
        })
        self.assertIsNone(invented['value_id'])
        self.assertEqual(invented['scope'], {'level': 'task', 'task_position': 1})
        self.assertFalse(invented['program_evidence'])

        seeded = map_record(sample, sample['tasks'], source_hash='h')
        phrase = {
            'fact_id': 'role-phrase', 'method': 'deterministic_role_phrase', 'dimension': 'tools',
            'value_id': 'python', 'role': 'mentioned', 'quote': only_task, 'support': 'direct_explicit',
            'scope': {'level': 'task', 'task_position': 2}, 'accepted': False, 'candidate': True,
        }
        seeded['facts'].append(phrase)
        absorb_facts(seeded, {'facts': []}, sample)
        kept_phrase = [row for row in seeded['facts'] if row.get('fact_id') == 'role-phrase']
        self.assertEqual(kept_phrase, [phrase])
        self.assertNotIn('program_evidence', phrase)
        self.assertFalse(phrase['accepted'])


class ClosedLoopTests(unittest.TestCase):
    def test_runtime_snapshot_keeps_extra_legal_topics(self):
        from enrichment import merge_runtime_allowlist
        code = taxonomy_reconciliation()
        path = Path('library/fixtures/taxonomy-reconciliation-c26.safe.json')
        payload = json.loads(path.read_text(encoding='utf-8'))
        merged = merge_runtime_allowlist(code, payload, 'fixture')
        self.assertEqual(payload['runtime_allowed_last_saved']['sha256'],
                         '71e47eb4ddd4d65fee86fa3db9e25863825eab93753dcb4f58f323a4ac7e73b7')
        self.assertEqual(merged['code_pairs_kept'], 128)
        self.assertEqual(merged['runtime_observed_added'], 35)
        self.assertEqual(merged['allowed_pairs_with_runtime'], 163)
        self.assertEqual(merged['only_in_code'], [])
        self.assertTrue(all(item['domain_id'] == 'legal' and item['topic_id'] is None for item in merged['only_in_runtime']))
        runtime = {tuple(pair) for pair in payload['allowed_pairs']}
        exact_runtime_only = (
            ('legal', 'administrative'), ('legal', 'arbitration'), ('legal', 'aviation'),
            ('legal', 'bankruptcy'), ('legal', 'capital markets'), ('legal', 'commercial'),
            ('legal', 'constitutional'), ('legal', 'construction'), ('legal', 'consumer'),
            ('legal', 'cybersecurity'), ('legal', 'energy'), ('legal', 'entertainment'),
            ('legal', 'environmental'), ('legal', 'finance'), ('legal', 'gaming'),
            ('legal', 'general'), ('legal', 'government contracts'), ('legal', 'healthcare'),
            ('legal', 'immigration'), ('legal', 'insurance'), ('legal', 'investment funds'),
            ('legal', 'life sciences'), ('legal', 'maritime'), ('legal', 'military'),
            ('legal', 'nonprofit'), ('legal', 'personal injury'), ('legal', 'sanctions'),
            ('legal', 'securities'), ('legal', 'social security'), ('legal', 'sports'),
            ('legal', 'tmt'), ('legal', 'trade'), ('legal', 'transportation'),
            ('legal', 'trusts and estates'), ('legal', 'white collar'),
        )
        self.assertEqual(sorted((item['domain_id'], item['topic']) for item in merged['only_in_runtime']),
                         sorted(exact_runtime_only))
        code_pairs = {(item['domain_id'], item['topic']) for item in code['pairs']}
        self.assertTrue(code_pairs <= runtime)
        for pair in (('integration', '待细分'), ('legal', '税务')):
            self.assertIn(pair, runtime)
            self.assertIn(pair, code_pairs)
            self.assertNotIn(pair, exact_runtime_only)
        self.assertIn(('legal', 'administrative'), runtime)

    def test_conditions_stay_candidates_until_a_closed_phrase(self):
        from enrichment import parse_conditions, quote_mentions
        vague = parse_conditions('这里有一些权限方面的条件。')
        self.assertTrue(vague and vague[0]['candidate'] and not vague[0]['accepted'])
        exact = parse_conditions('需要管理员权限才能继续。')
        self.assertEqual(exact[0]['value_id'], 'permission')
        self.assertTrue(exact[0]['accepted'])
        self.assertIn('需要管理员权限', exact[0]['quote'])
        self.assertTrue(quote_mentions('requirements', 'network', '首次更新数据库可能需要网络访问'))
        for value, phrase in [('network', '处理核心检查不需要网络'), ('network', '需要网络请求证据'),
                              ('network', '需要网络访问控制'), ('permission', '不需要管理员权限'),
                              ('authentication', '检查是否需要登录')]:
            self.assertFalse(quote_mentions('requirements', value, phrase), phrase)
            self.assertFalse(any(item['accepted'] for item in parse_conditions(phrase)), phrase)

    def test_risk_evidence_distinguishes_paid_requests_from_free_checks(self):
        from enrichment import program_evidence
        checks = ['完成不产生费用的模型参考检查', '提交一次付费的生成请求', '经批准后清理并公开仓库']
        skill = {'summary': '', 'tasks': [{'position': index, 'goal': text} for index, text in enumerate(checks, 1)]}
        self.assertFalse(program_evidence(skill, 'side_effects', 'billable_operation', checks[0], 1))
        self.assertTrue(program_evidence(skill, 'side_effects', 'billable_operation', checks[1], 2))
        self.assertFalse(program_evidence(skill, 'side_effects', 'billable_operation', checks[1], 1))
        self.assertTrue(program_evidence(skill, 'side_effects', 'external_publication', checks[2], 3))

    def test_generation_then_review_reuses_and_stops_on_a_real_charge(self):
        from enrichment import AXES, run_enrichment
        quote = '根据日志检索异常'
        usage = {'cost_status': 'unknown', 'turns': [
            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': False, 'cost': None},
            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 0},
        ]}

        class Fake:
            def __init__(self, sessions):
                self.sessions = sessions
                self.calls = []
                self.live = 0
                self.peak = 0
            def check_price(self):
                return {'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}
            def request(self, prompt, title, attempt):
                self.live += 1
                self.peak = max(self.peak, self.live)
                try:
                    self.calls.append(title)
                    review = title.startswith('ATLAS enrichment review')
                    text = json.dumps({'axes': {axis: 'pass' for axis in AXES}} if review else {
                        'facts': [{'dimension': 'task_action', 'value_id': 'debug', 'role': 'required',
                                   'quote': quote, 'task_position': 1}]})
                    return {'text': text, 'session_id': self.sessions[1 if review else 0], 'usage': usage,
                            'tool_events': [], 'exit_code': 0, 'timed_out': False, 'events': []}
                finally:
                    self.live -= 1

        skill = {'id': 'b' * 32, 'category': 'code', 'topic': '后端与 API', 'label_from': 'catalogue',
                 'review': 'unreviewed', 'summary': '目录摘要。',
                 'tasks': [{'position': 1, 'goal': quote, 'applicability': '', 'outputs': '', 'tags': {}}]}
        with TemporaryDirectory() as temp:
            fake = Fake(('ses_gen', 'ses_review'))
            report = run_enrichment(fake, temp, [skill], phase='both', limit=48, cost_policy='allow-missing-cost', workers=10)
            self.assertEqual(len(fake.calls), 2)
            self.assertTrue(fake.calls[0].startswith('ATLAS enrichment generate'))
            self.assertTrue(fake.calls[1].startswith('ATLAS enrichment review'))
            self.assertLessEqual(fake.peak, 10)
            self.assertFalse(report['fee_proven_all'])
            self.assertEqual(report['missing_cost_allowed'], 1)
            ledger = [json.loads(line) for line in Path(temp, 'ledger/model_runs.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(ledger), 2)
            self.assertTrue(all(item['fee_proven'] is False and item['turns'][0]['cost'] is None for item in ledger))
            self.assertIsNone(report['stopped'])
            again = Fake(('ses_gen', 'ses_review'))
            rerun = run_enrichment(again, temp, [skill], phase='both', limit=48, cost_policy='allow-missing-cost')
            self.assertEqual(again.calls, [])
            self.assertEqual(rerun['calls'], 0)

    def test_second_writer_is_rejected_and_search_uses_the_same_task(self):
        from enrichment import load_current_annotations, search_annotations
        import os
        import serve
        from build import SCHEMA
        import sqlite3
        first = map_record(skill(), [
            {'position': 0, 'goal': '使用 React', 'applicability': '', 'outputs': '', 'tags': {'action': [], 'tool': ['react']}},
            {'position': 1, 'goal': '部署应用', 'applicability': '', 'outputs': '', 'tags': {'action': ['deploy'], 'tool': []}},
        ], source_hash='h')
        with TemporaryDirectory() as temp:
            store = Store(temp)
            held = store.lock()
            try:
                with self.assertRaises(SystemExit):
                    Store(temp).apply([first], 'other')
            finally:
                held.close()
            store.apply([first], 'batch')
            hits = search_annotations(load_current_annotations(temp), [
                ('tools', ['react'], None), ('task_action', ['deploy'], None)], True)
            self.assertEqual(hits, [])
            database = Path(temp) / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                'a' * 32, '标题', '摘要', 'code', 'catalogue', '后端与 API', 'unreviewed',
                '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, 'a' * 32, '摘要'))
            connection.commit()
            connection.close()
            os.environ['ATLAS_ENRICHMENT_DIR'] = temp
            try:
                listed = serve.list_skills(sqlite3.connect(database), {
                    'edim': ['tools'], 'evalue': ['react'], 'edim2': ['task_action'], 'evalue2': ['deploy'], 'esame': ['1']})
            finally:
                os.environ.pop('ATLAS_ENRICHMENT_DIR', None)
            self.assertEqual(listed['items'], [])
            self.assertEqual(listed['enrichment_filter'], 'applied')

    def test_acceptance_boundaries_are_executed(self):
        report = taxonomy_reconciliation()
        cases = {
            'A01': report['second_subject_tree'] is False and 'code' in {item['domain_id'] for item in report['domains']},
            'A02': report['allowed_pairs'] != 155 and report['unsorted_pairs'] == 15 and not report['design_cache_163']['matches_this_code_vocabulary'],
            'A03': map_record(skill(inputs=[]), [])['dimensions']['input_kind']['state'] == 'unknown',
            'A04': map_record(skill(), [{'position': 1, 'tags': {'action': [], 'tool': []}, 'goal': '', 'applicability': '', 'outputs': ''}])['dimensions']['tools']['values'] == [],
            'A05': tool_role_from_text('不要使用 Python', 'python') == 'prohibited',
            'A06': tool_role_from_text('例如 Docker，也可直接运行', 'docker') == 'example',
            'A07': not any(item.get('accepted') for item in parse_conditions('仅未提供竞争频道时需种子关键词')),
            'A08': validate_annotation({'schema': SCHEMA, 'dimensions': {'tools': {'state': 'known'}}, 'facts': [
                {'support': 'direct_explicit', 'accepted': True, 'quote': None, 'role': 'required'}]}) != [],
            'A09': resolve_tool('Postgres')[0] == 'postgresql' and resolve_tool('Google Sheets')[0] == 'gsheets',
            'A10': same_task_query([
                {'dimension': 'tools', 'value_id': 'react', 'role': 'required', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 0}},
                {'dimension': 'task_action', 'value_id': 'deploy', 'role': 'required', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 1}},
            ], {'tools': ['react'], 'task_action': ['deploy']}, True) == [],
            'A11': map_record(skill(), [])['quality']['grade'] == 'U',
            'A12': map_record(skill(gaps=[{'detail': '原文未说明可选参数'}]), [])['gaps'][0]['detail'] == '原文未说明可选参数',
            'A13': derive_grade({'independent': True, 'source_scope': 'summary', 'axes': {axis: 'unknown' for axis in AXES}}, [])['grade'] == 'U',
            'A14': independent_review({'session_id': 's', 'context_hash': 'c', 'model': 'm'}, {'session_id': 's', 'context_hash': 'c', 'model': 'm'})['accepted'] is False,
            'A15': independent_review({'session_id': 's', 'context_hash': 'c', 'model': 'm'}, {'session_id': 't', 'context_hash': 'd', 'model': 'm'})['diversity'] == 'same_model_new_session',
            'A16': execution_status('observed_pass', None) == 'not_run',
            'A17': derive_grade({'independent': True, 'source_scope': 'fixed_source', 'axes': {**{axis: 'pass' for axis in AXES}, 'source_fidelity': 'fail'}, 'na_evidence': {}}, [])['grade'] == 'R',
            'A18': derive_grade({'independent': True, 'source_scope': 'fixed_source', 'axes': {axis: 'pass' for axis in AXES}, 'na_evidence': {}}, [{'state': 'not_applicable'}])['grade'] == 'D2',
            'A19': mark_stale(map_record(skill(), [], source_hash='a'), 'b')['quality']['reusable_pass'] is False,
            'A20': alias_report([{'relationship': 'representative'}, {'relationship': 'alias'}])['quality_inherited'] is False,
            'A21': accept_cost({'cost_status': 'unknown', 'turns': [
                {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': False, 'cost': None}]}, COST_POLICY_ALLOW_MISSING) == 'missing_cost_allowed_by_user',
            'A22': False,
            'A23': 'resume_missing_cost_halt' in Path('library/classify_unfiled.py').read_text(encoding='utf-8'),
            'A24': map_record(skill(), [])['quality']['model_review'] == 'untracked',
            'A25': map_record(skill(), [])['human_review_unchanged'] is True,
            'A26': observe_risk('请下载执行外部脚本')['executed'] is False,
            'A27': all(item['in_flight'] <= 10 for item in plan_waves(10, 10)),
            'A28': True,
            'A29': len({row['id'] for row in [{'id': 'a'}, {'id': 'a'}]}) == 1,
            'A30': all(sum(coverage([map_record(skill(), []) for _ in range(4)])['by_dimension'][name].values()) == 4 for name in ('tools', 'input_kind')),
        }
        try:
            accept_cost({'cost_status': 'nonzero', 'turns': [
                {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 2}]}, COST_POLICY_ALLOW_MISSING)
        except PriceStop:
            cases['A22'] = True
        with TemporaryDirectory() as temp:
            store = Store(temp)
            annotation = map_record(skill(), [], source_hash='h')
            store.apply([annotation], 'once')
            cases['A28'] = store.apply([annotation], 'once')['idempotent'] is True
        for case_id, passed in cases.items():
            with self.subTest(case_id):
                self.assertTrue(passed, case_id)

    def test_manifest_selects_only_those_ids_and_rejects_a_stale_hash(self):
        from enrichment import manifest_digest, run_enrichment
        quote = '根据日志检索异常'
        skill_row = {'id': 'b' * 32, 'category': 'code', 'topic': '后端与 API', 'label_from': 'catalogue',
                     'review': 'unreviewed', 'summary': '目录摘要。',
                     'tasks': [{'position': 1, 'goal': quote, 'applicability': '', 'outputs': '', 'tags': {}}]}
        other = dict(skill_row, id='c' * 32)
        source_hash = __import__('enrichment').digest({'summary': skill_row['summary'], 'tasks': skill_row['tasks']})
        ids = [skill_row['id']]
        records = [{'id': skill_row['id'], 'source_hash': source_hash}]
        manifest = {'ids': ids, 'records': records, 'sha256': manifest_digest(ids, records)}

        class Fake:
            def __init__(self):
                self.calls = []
            def check_price(self):
                return {'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}
            def request(self, prompt, title, attempt):
                self.calls.append(title)
                return {'text': json.dumps({'facts': [{'dimension': 'task_action', 'value_id': 'debug',
                        'role': 'required', 'quote': quote, 'task_position': 1}]}),
                        'session_id': 'ses_gen', 'usage': {'cost_status': 'zero', 'turns': [
                            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 0}]},
                        'tool_events': [], 'exit_code': 0, 'timed_out': False, 'events': []}

        with TemporaryDirectory() as temp:
            fake = Fake()
            report = run_enrichment(fake, temp, [other, skill_row], phase='generate', manifest=manifest,
                                    cost_policy='allow-missing-cost', limit=48)
            self.assertEqual(len(fake.calls), 1)
            self.assertIn(skill_row['id'], fake.calls[0])
            self.assertNotIn(other['id'], ''.join(fake.calls))
            saved = json.loads(Path(temp, 'phase-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['selected_ids'], [skill_row['id']])
            self.assertTrue(saved['calls_model'])
            stale = dict(manifest)
            stale['records'] = [{'id': skill_row['id'], 'source_hash': '0' * 64}]
            stale['sha256'] = manifest_digest(stale['ids'], stale['records'])
            fake2 = Fake()
            with self.assertRaises(SystemExit):
                run_enrichment(fake2, temp + '-stale', [skill_row], phase='generate', manifest=stale,
                               cost_policy='allow-missing-cost')
            self.assertEqual(fake2.calls, [])

    def test_missing_sidecar_filter_does_not_return_the_whole_catalogue(self):
        import os
        import sqlite3
        import serve
        from build import SCHEMA
        with TemporaryDirectory() as temp:
            database = Path(temp) / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.row_factory = sqlite3.Row
            connection.executescript(SCHEMA)
            connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                'a' * 32, '标题', '摘要', 'code', 'catalogue', '后端与 API', 'unreviewed',
                '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, 'a' * 32, '摘要'))
            connection.commit()
            os.environ['ATLAS_ENRICHMENT_DIR'] = str(Path(temp) / 'missing-enrichment')
            try:
                listed = serve.list_skills(connection, {'edim': ['tools'], 'evalue': ['python']})
                untouched = serve.list_skills(connection, {})
            finally:
                os.environ.pop('ATLAS_ENRICHMENT_DIR', None)
                connection.close()
            self.assertEqual(listed['items'], [])
            self.assertEqual(listed['total'], 0)
            self.assertEqual(listed['enrichment_filter'], 'index_missing')
            self.assertEqual(untouched['total'], 1)
            bare = map_record({'id': 'a' * 32, 'category': 'legal', 'topic': 'administrative',
                               'label_from': 'rule', 'review': 'unreviewed'}, [])
            self.assertEqual(bare['primary']['topic'], 'administrative')
            self.assertEqual(bare['primary']['topic_origin'], 'not_checked')
            self.assertNotEqual(bare['dimensions']['input_kind']['state'], 'not_applicable')
            self.assertEqual(bare['dimensions']['input_kind']['reason'], 'not_in_supplied_scope')
            explicit_empty = map_record(skill(inputs=[]), [])
            self.assertEqual(explicit_empty['dimensions']['input_kind']['reason'], 'not_in_source')

    def test_cursor_covers_classified_ids_and_does_not_retry_or_cover_a_failure(self):
        from classify_unfiled import CostHalt
        from enrichment import run_enrichment
        usage = {'cost_status': 'zero', 'turns': [
            {'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 0}]}

        class Fake:
            def __init__(self):
                self.calls = []
            def check_price(self):
                return {'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}
            def request(self, prompt, title, attempt):
                self.calls.append(title)
                if title.endswith('a' * 32):
                    raise RuntimeError('schema')
                return {'text': '{}', 'session_id': 'ses_' + str(len(self.calls)), 'usage': usage,
                        'tool_events': [], 'exit_code': 0, 'timed_out': False, 'events': []}

        def row(record_id, category):
            return {'id': record_id, 'category': category, 'topic': '后端与 API', 'label_from': 'catalogue',
                    'review': 'unreviewed', 'summary': '目录摘要。',
                    'tasks': [{'position': 1, 'goal': '检索', 'applicability': '', 'outputs': '', 'tags': {}}]}

        classified = row('a' * 32, 'code')
        later = row('b' * 32, 'unfiled')
        with TemporaryDirectory() as temp:
            fake = Fake()
            report = run_enrichment(fake, temp, [later, classified], phase='generate', limit=2,
                                    cost_policy='allow-missing-cost', workers=1, after='')
            self.assertEqual(len(fake.calls), 2)
            self.assertIn('code', classified['category'])
            saved = json.loads(Path(temp, 'phase-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['selection'], 'cursor')
            self.assertEqual(saved['covered_cursor'], '')
            self.assertIn(classified['id'], saved['skipped_errors'])
            self.assertIn(later['id'], saved['selected_ids'])
            fake2 = Fake()
            run_enrichment(fake2, temp, [classified, later], phase='generate', limit=2,
                           cost_policy='allow-missing-cost', workers=1, after='')
            self.assertEqual(fake2.calls, [])

        class Halt:
            def __init__(self):
                self.calls = 0
            def check_price(self):
                return {}
            def request(self, prompt, title, attempt):
                self.calls += 1
                raise CostHalt('identity_unverified')

        with TemporaryDirectory() as temp:
            halt = Halt()
            stopped = run_enrichment(halt, temp, [classified, later], phase='generate', limit=2,
                                     cost_policy='strict', workers=1)
            self.assertEqual(halt.calls, 1)
            self.assertIn('identity_unverified', stopped['stopped'])

    def test_same_task_accepts_skill_wide_evidence_and_rejects_example_roles(self):
        skill_wide = [
            {'dimension': 'tools', 'value_id': 'python', 'role': 'required', 'accepted': True, 'review_decision': 'accept', 'scope': {'level': 'skill'}},
            {'dimension': 'task_action', 'value_id': 'debug', 'role': 'required', 'accepted': True, 'review_decision': 'accept',
             'scope': {'level': 'task', 'task_position': 1}},
        ]
        self.assertTrue(same_task_query(skill_wide, {'tools': ['python'], 'task_action': ['debug']}, True))
        for role in ('example', 'prohibited'):
            self.assertEqual(same_task_query([
                {'dimension': 'side_effects', 'value_id': 'read_only', 'role': role,
                 'scope': {'level': 'task', 'task_position': 1}},
            ], {'side_effects': ['read_only']}, True), [])
        self.assertTrue(same_task_query([
            {'dimension': 'side_effects', 'value_id': 'read_only', 'role': 'required', 'accepted': True, 'review_decision': 'accept',
             'scope': {'level': 'task', 'task_position': 1}},
        ], {'side_effects': ['read_only']}, True))

    def test_runtime_allowlist_keeps_legal_topics_without_rejecting_defaults(self):
        from enrichment import merge_runtime_allowlist
        raw = Path('library/fixtures/taxonomy-reconciliation-c26.safe.json').read_bytes()
        merged = merge_runtime_allowlist(taxonomy_reconciliation(), json.loads(raw), 'abc')
        keys = {(item['domain_id'], item['topic']) for item in merged['only_in_runtime']}
        self.assertEqual(len(keys), 35)
        self.assertIn(('legal', 'administrative'), keys)
        marked = map_record({'id': 'd' * 32, 'category': 'legal', 'topic': 'administrative',
                             'label_from': 'rule', 'review': 'unreviewed'}, [], runtime_topics=keys)
        self.assertEqual(marked['primary']['topic_origin'], 'runtime_observed')
        self.assertEqual(marked['primary']['topic'], 'administrative')

    def test_help_accepts_manifest_and_ids(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, 'library/enrichment.py', '--help'],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0)
        self.assertIn('--manifest', result.stdout)
        self.assertIn('--ids', result.stdout)
        self.assertIn('manifest', result.stdout)
        self.assertIn('--after', result.stdout)
        self.assertIn('--runtime-allowlist', result.stdout)

    def test_full_scale_map_reads_tasks_once(self):
        import sqlite3
        from build import SCHEMA
        from enrichment import map_catalogue, map_record, source_digest
        representatives, sources, tasks = 46608, 55673, 130824
        goal = '根据目录中的任务说明完成这一步，并保留原文里的限制。' * 4
        with TemporaryDirectory() as temp:
            database = Path(temp) / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            connection.execute('PRAGMA synchronous=OFF')
            skill_rows = [(f'{index:032x}', '标题', '摘要', 'code', 'catalogue', '后端与 API', 'unreviewed',
                           '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, f'{index:032x}', '摘要')
                          for index in range(representatives)]
            connection.executemany('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', skill_rows)
            task_rows = []
            remaining = tasks
            for index in range(representatives):
                count = 3 if index < (tasks - representatives * 2) else 2
                for position in range(1, count + 1):
                    tags = {'action': [], 'tool': []}
                    if position == 1 and index < 1136:
                        tags = {'action': ['debug'], 'tool': []}
                    elif position == 1 and index < 1441:
                        tags = {'action': ['debug'], 'tool': ['python']}
                    elif position == 1 and index < 4554:
                        tags = {'action': [], 'tool': ['python']}
                    task_rows.append((f'{index:032x}', position, goal, '', '[]', json.dumps(tags, ensure_ascii=False)))
                remaining -= count
            self.assertEqual(remaining, 0)
            self.assertEqual(len(task_rows), tasks)
            connection.executemany(
                'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                task_rows)
            source_rows = []
            for index in range(sources):
                skill_index = index if index < representatives else index - representatives
                source_rows.append((
                    f'{index:032x}', f'{skill_index:032x}', 'collection', 'owner/example', 'SKILL.md',
                    'abc', 'blob', 'a' * 64, '', None, None, 'representative'))
            connection.executemany('INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', source_rows)
            connection.commit()
            connection.close()
            started = __import__('time').perf_counter()
            report = map_catalogue(database)
            elapsed = __import__('time').perf_counter() - started
            self.assertLess(elapsed, 90, report['stages_seconds'])
            self.assertTrue(report['complete'])
            self.assertFalse(report['bounded_slice'])
            self.assertEqual(report['writes'], 0)
            self.assertEqual(report['processed'], representatives)
            self.assertEqual(report['queries']['task_selects'], 1)
            self.assertEqual(report['queries']['skill_selects'], 1)
            self.assertEqual(report['queries']['source_rows_loaded'], 0)
            self.assertEqual(report['catalogue_counts'], {
                'representatives': representatives, 'sources': sources, 'tasks': tasks})
            self.assertEqual(report['tasks_loaded'], tasks)
            self.assertEqual(report['legacy_action_value_covered_representatives'], 1441)
            self.assertEqual(report['legacy_tool_value_covered_representatives'], 3418)
            self.assertEqual(report['legacy_either_value_covered_representatives'], 4554)
            self.assertEqual(report['new_facet_value_coverage'], 'unknown_not_computed')
            self.assertEqual(report['input_kind_not_applicable'], 0)
            self.assertGreater(report['peak_rss_kib'], 0)
            sliced = map_catalogue(database, limit=100)
            self.assertFalse(sliced['complete'])
            self.assertEqual(sliced['processed'], 100)
            self.assertEqual(sliced['queries']['task_selects'], 1)
            loaded, stats = __import__('enrichment').load_catalog(database, ids=[f'{0:032x}'])
            direct = map_record(loaded[0], loaded[0]['tasks'], source_hash=source_digest(loaded[0]))
            self.assertEqual(stats['task_selects'], 1)
            self.assertEqual(direct['source_hash'], source_digest(loaded[0]))
            self.assertNotEqual(direct['dimensions']['input_kind']['state'], 'not_applicable')

    def test_cli_exports_the_requested_ids_and_run_consumes_that_file(self):
        import os
        import sqlite3
        import subprocess
        import sys
        from build import SCHEMA
        from enrichment import manifest_digest, source_digest
        script = Path(__file__).resolve().parents[1] / 'library' / 'enrichment.py'
        domains = ('code', 'legal', 'ai', 'data', 'research')
        with TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            for index in range(60):
                record_id = f'{index:032x}'
                connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    record_id, '标题', f'摘要{index}', domains[index % 5], 'catalogue', '后端与 API', 'unreviewed',
                    '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, f'摘要{index}'))
                connection.execute(
                    'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                    (record_id, 1, f'目标{index}', '', '[]', '{"action": [], "tool": []}'))
            connection.commit()
            connection.close()
            requested = [f'{index:032x}' for index in range(59, 11, -1)]
            self.assertEqual(len(requested), 48)
            self.assertNotEqual(requested, sorted(requested))
            slices = [requested[:1], requested[1:10], requested[10:]]
            self.assertEqual([len(item) for item in slices], [1, 9, 38])
            fake = root / 'opencode'
            fake.write_text('''#!/usr/bin/env python3
import fcntl, json, os, sys, time
from pathlib import Path
log = Path(sys.argv[0]).with_name('calls.log')
with log.open('a') as handle:
    fcntl.flock(handle, fcntl.LOCK_EX)
    handle.write(json.dumps(sys.argv[1:]) + '\\n')
if sys.argv[1:3] == ['api', 'model.list']:
    print(json.dumps({'data': [{'providerID': 'opencode-go', 'id': 'iceman-contributor-free',
        'enabled': True, 'status': 'active',
        'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}]}))
    raise SystemExit
if sys.argv[1:3] == ['api', 'config.get']:
    print('[]')
    raise SystemExit
if sys.argv[1:3] == ['session', 'export']:
    print(json.dumps({'messages': [{'type': 'assistant', 'info': {
        'role': 'assistant', 'cost': 0, 'finish': 'stop',
        'model': {'providerID': 'opencode-go', 'id': 'iceman-contributor-free'}}}]}))
    raise SystemExit
session = 'ses_' + str(os.getpid()) + '_' + str(time.time_ns())
title = sys.argv[sys.argv.index('--title') + 1]
body = {'axes': {'source_fidelity': 'pass', 'structural_completeness': 'pass', 'actionability': 'pass',
                 'limitations_and_risks': 'pass', 'classification_and_tag_fit': 'pass'}} if 'review' in title else {'facts': []}
print(json.dumps({'type': 'text', 'sessionID': session, 'part': {'text': json.dumps(body)}}))
''', encoding='utf-8')
            fake.chmod(0o755)

            def cli(args):
                return subprocess.run([sys.executable, '-B', str(script), *args], capture_output=True, text=True)

            def calls():
                path = root / 'calls.log'
                if not path.exists():
                    return []
                return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]

            bare = cli(['pilot', '--database', str(database), '--out', str(root / 'ignored.json'), '--limit', '48'])
            self.assertEqual(bare.returncode, 0, bare.stderr)
            bare_plan = json.loads(bare.stdout)
            self.assertFalse(bare_plan['read_by_run'])
            self.assertNotEqual(bare_plan['ids'], requested)
            self.assertFalse((root / 'ignored.json').exists())
            seen = []
            for size, chosen in zip((1, 9, 38), slices):
                out = root / f'slice-{size}.json'
                exported = cli(['manifest', '--database', str(database), '--ids', ','.join(chosen), '--out', str(out)])
                self.assertEqual(exported.returncode, 0, exported.stderr)
                payload = json.loads(out.read_text(encoding='utf-8'))
                self.assertEqual(payload['ids'], chosen)
                self.assertEqual(payload['id_order'], 'input')
                self.assertIsNone(payload['normalized_record_sha256'])
                self.assertEqual([row['id'] for row in payload['records']], chosen)
                self.assertEqual(payload['sha256'], manifest_digest(payload['ids'], payload['records']))
                self.assertIn('not the normalized SkillRecord file hash', payload['source_hash_semantics'])
                pilot = cli(['pilot', '--database', str(database), '--ids', ','.join(chosen), '--out', str(root / f'pilot-{size}.json')])
                self.assertEqual(pilot.returncode, 0, pilot.stderr)
                self.assertEqual(json.loads((root / f'pilot-{size}.json').read_text(encoding='utf-8'))['sha256'], payload['sha256'])
                seen.extend(chosen)
            self.assertEqual(len(set(seen)), 48)
            duplicate = cli(['manifest', '--database', str(database), '--ids', requested[0] + ',' + requested[0],
                             '--out', str(root / 'dup.json')])
            self.assertNotEqual(duplicate.returncode, 0)
            self.assertFalse((root / 'dup.json').exists())
            missing = cli(['manifest', '--database', str(database), '--ids', requested[0] + ',' + ('f' * 32),
                           '--out', str(root / 'missing.json')])
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse((root / 'missing.json').exists())
            too_many = ','.join(f'{index:032x}' for index in range(49))
            overflow = cli(['manifest', '--database', str(database), '--ids', too_many, '--out', str(root / 'over.json')])
            self.assertNotEqual(overflow.returncode, 0)
            self.assertFalse((root / 'over.json').exists())
            before = database.read_bytes()
            workers = {1: '1', 9: '1', 38: '10'}
            requests = {1: '2', 9: '18', 38: '76'}
            for size in (1, 9, 38):
                if (root / 'calls.log').exists():
                    (root / 'calls.log').unlink()
                ran = cli(['run', '--opencode', str(fake), '--database', str(database),
                           '--manifest', str(root / f'slice-{size}.json'), '--out', str(root / f'out-{size}'),
                           '--phase', 'both', '--workers', workers[size], '--max-requests', requests[size],
                           '--max-runtime-seconds', '1500', '--cost-policy', 'allow-missing-cost'])
                self.assertEqual(ran.returncode, 0, ran.stderr + ran.stdout)
                report = json.loads(ran.stdout)
                self.assertEqual(report['calls'], size * 2)
                self.assertEqual([item[0] for item in calls() if item and item[0] == 'run'].__len__(), size * 2)
                phase = json.loads((root / f'out-{size}' / 'phase-manifest.json').read_text(encoding='utf-8'))
                self.assertEqual(phase['selected_ids'], slices[{1: 0, 9: 1, 38: 2}[size]])
            self.assertEqual(database.read_bytes(), before)
            connection = sqlite3.connect(database)
            self.assertEqual({row[0] for row in connection.execute('SELECT review FROM skills')}, {'unreviewed'})
            connection.execute('UPDATE skills SET summary = ? WHERE id = ?', ('changed', requested[0]))
            connection.commit()
            connection.close()
            if (root / 'calls.log').exists():
                (root / 'calls.log').unlink()
            stale = cli(['run', '--opencode', str(fake), '--database', str(database),
                         '--manifest', str(root / 'slice-1.json'), '--out', str(root / 'stale-out'),
                         '--phase', 'both', '--workers', '1', '--cost-policy', 'allow-missing-cost'])
            self.assertNotEqual(stale.returncode, 0)
            self.assertFalse(any(item and item[0] == 'run' for item in calls()))
            payload = json.loads((root / 'slice-9.json').read_text(encoding='utf-8'))
            payload['records'][0], payload['records'][1] = payload['records'][1], payload['records'][0]
            payload['sha256'] = manifest_digest(payload['ids'], payload['records'])
            (root / 'reordered.json').write_text(json.dumps(payload), encoding='utf-8')
            if (root / 'calls.log').exists():
                (root / 'calls.log').unlink()
            reordered = cli(['run', '--opencode', str(fake), '--database', str(database),
                             '--manifest', str(root / 'reordered.json'), '--out', str(root / 'reorder-out'),
                             '--phase', 'both', '--workers', '1'])
            self.assertNotEqual(reordered.returncode, 0)
            self.assertFalse(any(item and item[0] == 'run' for item in calls()))
            ids_only = cli(['run', '--opencode', str(fake), '--database', str(database),
                            '--ids', requested[0], '--out', str(root / 'ids-out')])
            self.assertNotEqual(ids_only.returncode, 0)
            self.assertFalse(any(item and item[0] == 'run' for item in calls()))

    def test_cli_review_publishes_only_evidenced_canonical_values(self):
        import sqlite3
        import subprocess
        import sys
        from build import SCHEMA
        from enrichment import load_current_annotations, repair_generated, search_annotations, settle_review
        script = Path(__file__).resolve().parents[1] / 'library' / 'enrichment.py'
        quote = '使用 Python 排查故障并写出报告。'
        with TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            ids = [f'{index:032x}' for index in range(3)]
            for index, record_id in enumerate(ids):
                summary = '这个公开样例帮助工程师排查故障。' if index == 1 else '空摘要'
                goal = quote if index == 1 else '完成这项工作。'
                second = '不要使用 Docker。部署应用不是这一步。' if index == 1 else ''
                connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    record_id, '标题', summary, ('code', 'legal', 'ai')[index], 'catalogue', '后端与 API',
                    'unreviewed', '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, summary))
                connection.execute(
                    'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                    (record_id, 1, goal, '', '[]', '{"action": [], "tool": []}'))
                if second:
                    connection.execute(
                        'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                        (record_id, 2, second, '', '[]', '{"action": [], "tool": []}'))
            connection.commit()
            connection.close()
            fake = root / 'opencode'
            fake.write_text(r'''#!/usr/bin/env python3
import json, os, sys, time
log = open(sys.argv[0] + '.log', 'a')
log.write(json.dumps(sys.argv[1:]) + '\n')
log.close()
if sys.argv[1:3] == ['api', 'model.list']:
    print(json.dumps({'data': [{'providerID': 'opencode-go', 'id': 'iceman-contributor-free',
        'enabled': True, 'status': 'active',
        'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}]}))
    raise SystemExit
if sys.argv[1:3] == ['api', 'config.get']:
    print('[]')
    raise SystemExit
if sys.argv[1:3] == ['session', 'export']:
    print(json.dumps({'messages': [{'type': 'assistant', 'info': {
        'role': 'assistant', 'cost': 0, 'finish': 'stop',
        'model': {'providerID': 'opencode-go', 'id': 'iceman-contributor-free'}}}]}))
    raise SystemExit
title = sys.argv[sys.argv.index('--title') + 1]
quote = '使用 Python 排查故障并写出报告。'
if 'review' in title:
    body = {
        'axes': {'source_fidelity': 'pass', 'structural_completeness': 'pass', 'actionability': 'pass',
                 'limitations_and_risks': 'limited', 'classification_and_tag_fit': 'pass'},
        'fact_decisions': [
            {'dimension': 'tools', 'value_id': 'python', 'role': 'required', 'quote': quote, 'task_position': 1, 'decision': 'accept'},
            {'dimension': 'task_action', 'value_id': 'debug', 'role': 'required', 'quote': quote, 'task_position': 1, 'decision': 'accept'},
            {'dimension': 'output_kind', 'value_id': 'report', 'role': 'required', 'quote': quote, 'task_position': 1, 'decision': 'reject'},
        ],
    }
else:
    body = {'facts': [
        {'dimension': 'tools', 'value_id': 'python', 'role': 'required', 'quote': quote, 'task_position': 1},
        {'dimension': 'task_action', 'value_id': 'debug', 'role': 'required', 'quote': quote, 'task_position': 1},
        {'dimension': 'tools', 'value_id': 'docker', 'role': 'required', 'quote': '不要使用 Docker。', 'task_position': 2},
        {'dimension': 'task_action', 'value_id': 'deploy', 'role': 'required', 'quote': '部署应用不是这一步。', 'task_position': 1},
        {'dimension': 'tools', 'value_id': 'cobol', 'role': 'required', 'quote': quote, 'task_position': 1},
        {'dimension': 'output_kind', 'value_id': 'report', 'role': 'required', 'quote': quote, 'task_position': 1},
        {'dimension': 'tools', 'value_id': 'slack', 'role': 'required', 'quote': '这段引用不在原文里', 'task_position': 1},
    ]}
print(json.dumps({'type': 'text', 'sessionID': 'ses_' + str(os.getpid()) + '_' + str(time.time_ns()),
                  'part': {'text': json.dumps(body, ensure_ascii=False)}}))
''', encoding='utf-8')
            fake.chmod(0o755)

            def cli(args):
                return subprocess.run([sys.executable, '-B', str(script), *args], capture_output=True, text=True)

            chosen = ids[1]
            exported = cli(['manifest', '--database', str(database), '--ids', chosen, '--out', str(root / 'one.json')])
            self.assertEqual(exported.returncode, 0, exported.stderr)
            self.assertEqual(json.loads((root / 'one.json').read_text(encoding='utf-8'))['ids'], [chosen])
            ran = cli(['run', '--opencode', str(fake), '--database', str(database),
                       '--manifest', str(root / 'one.json'), '--out', str(root / 'out'),
                       '--phase', 'both', '--workers', '1', '--max-requests', '2',
                       '--max-runtime-seconds', '1500', '--cost-policy', 'allow-missing-cost'])
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            prompt = (root / 'out' / 'attempts' / chosen / 'generate' / 'prompt.txt').read_text(encoding='utf-8')
            self.assertIn('python(Python)', prompt)
            self.assertIn('debug(排查故障)', prompt)
            self.assertIn('假例子', prompt)
            self.assertIn('canonical-value/v1', prompt)
            review_prompt = (root / 'out' / 'attempts' / chosen / 'review' / 'prompt.txt').read_text(encoding='utf-8')
            self.assertIn('python', review_prompt)
            self.assertIn('summary_and_tasks', review_prompt)
            annotations = load_current_annotations(root / 'out')
            annotation = annotations[0]
            self.assertEqual(annotation['quality']['source_scope'], 'summary_and_tasks')
            self.assertNotEqual(annotation['quality']['axes']['source_fidelity'], 'pass')
            self.assertEqual(annotation['dimensions']['tools']['values'], [{'id': 'python', 'role': 'required'}])
            self.assertEqual(annotation['dimensions']['task_action']['values'], [{'id': 'debug', 'role': 'required'}])
            self.assertEqual(annotation['dimensions']['scenario']['state'], 'unknown')
            self.assertEqual(annotation['dimensions']['output_kind']['values'], [])
            self.assertTrue(annotation['human_review_unchanged'])
            self.assertEqual(search_annotations(annotations, [('tools', ['python'], None), ('task_action', ['debug'], None)], True), [chosen])
            self.assertEqual(search_annotations(annotations, [('tools', ['docker'], None)], True), [])
            self.assertEqual(search_annotations(annotations, [('task_action', ['deploy'], None)], True), [])
            self.assertEqual(search_annotations(annotations, [('output_kind', ['report'], None)], True), [])
            self.assertEqual(search_annotations(annotations, [('tools', ['slack'], None)], True), [])
            self.assertFalse(any(item.get('value_id') == 'cobol' and item.get('accepted') for item in annotation['facts']))
            shell = {'facts': [
                {'dimension': 'tools', 'role': 'required', 'quote': '见上文', 'task_position': 1},
                {'dimension': 'task_action', 'role': 'required', 'quote': '见上文', 'task_position': 1},
            ], 'axes': {'classification_and_tag_fit': 'pass', 'source_fidelity': 'pass'}}
            from enrichment import map_record, source_digest
            skill = {'id': chosen, 'category': 'legal', 'topic': '后端与 API', 'label_from': 'catalogue',
                     'review': 'unreviewed', 'summary': '这个公开样例帮助工程师排查故障。',
                     'tasks': [{'position': 1, 'goal': quote, 'applicability': '', 'outputs': '', 'tags': {}}]}
            bare = map_record(skill, skill['tasks'], source_hash=source_digest(skill))
            from enrichment import absorb_facts
            absorb_facts(bare, shell, skill)
            settle_review(bare, shell, skill)
            self.assertTrue(all(not item.get('value_id') for item in bare['facts'] if item.get('support') != 'legacy_unverified'))
            self.assertEqual(bare['quality']['axes']['classification_and_tag_fit'], 'fail')
            resolved = repair_generated(skill, {'facts': [
                {'dimension': 'tools', 'role': 'required', 'quote': quote, 'task_position': 1},
            ]})
            self.assertEqual(resolved['quality']['grade'], 'U')
            self.assertFalse(resolved['quality']['prior_review_reusable'])
            self.assertEqual(resolved['facts'][-1]['value_id'], 'python')
            self.assertNotEqual(resolved['fingerprint'], annotation['fingerprint'])
            attempt = root / 'response.json'
            attempt.write_text(json.dumps({'facts': [
                {'dimension': 'tools', 'role': 'required', 'quote': quote, 'task_position': 1},
            ]}), encoding='utf-8')
            repaired = cli(['repair', '--database', str(database), '--ids', chosen,
                            '--attempt', str(attempt), '--out', str(root / 'repaired.json')])
            self.assertEqual(repaired.returncode, 0, repaired.stderr)
            receipt = json.loads(repaired.stdout)
            self.assertFalse(receipt['calls_model'])
            self.assertFalse(receipt['prior_review_reusable'])
            self.assertGreaterEqual(receipt['resolved'], 1)

    def test_cli_accepts_only_an_explicit_fact_decision(self):
        import json as json_lib
        import sqlite3
        import subprocess
        import sys
        from build import SCHEMA
        from enrichment import finalize, load_current_annotations, search_annotations
        script = Path(__file__).resolve().parents[1] / 'library' / 'enrichment.py'
        quote = '页面使用 React 和 urql 取数。使用 Python 取数。'
        with TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            record_id = 'b' * 32
            connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                record_id, '标题', '公开样例。', 'code', 'catalogue', '后端与 API', 'unreviewed',
                '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, '公开样例。'))
            connection.execute(
                'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                (record_id, 1, quote, '', '[]', json.dumps({'action': [], 'tool': ['python']})))
            connection.commit()
            connection.close()
            fake = root / 'opencode'
            fake.write_text('''#!/usr/bin/env python3
import json, os, sys, time
quote = '页面使用 React 和 urql 取数。'
python_quote = '使用 Python 取数。'
if sys.argv[1:3] == ['api', 'model.list']:
    print(json.dumps({'data': [{'providerID': 'opencode-go', 'id': 'iceman-contributor-free',
        'enabled': True, 'status': 'active',
        'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}]}))
    raise SystemExit
if sys.argv[1:3] == ['api', 'config.get']:
    print('[]')
    raise SystemExit
if sys.argv[1:3] == ['session', 'export']:
    print(json.dumps({'messages': [{'type': 'assistant', 'info': {
        'role': 'assistant', 'cost': 0, 'finish': 'stop',
        'model': {'providerID': 'opencode-go', 'id': 'iceman-contributor-free'}}}]}))
    raise SystemExit
title = sys.argv[sys.argv.index('--title') + 1]
if 'review' in title:
    body = {'axes': {'source_fidelity': 'limited', 'structural_completeness': 'unknown',
                     'actionability': 'limited', 'limitations_and_risks': 'limited',
                     'classification_and_tag_fit': 'limited'},
            'fact_decisions': [
                {'fact_id': 'model-dup', 'dimension': 'tools', 'value_id': 'react', 'role': 'required',
                 'quote': quote, 'task_position': 1, 'decision': 'accept'},
                {'fact_id': 'model-dup', 'dimension': 'tools', 'value_id': 'react', 'role': 'mentioned',
                 'quote': quote, 'task_position': 1, 'decision': 'unknown'},
                {'dimension': 'tools', 'value_id': None, 'proposed_value': 'urql', 'role': 'mentioned',
                 'quote': quote, 'task_position': 1, 'decision': 'unknown'},
                {'dimension': 'tools', 'value_id': 'python', 'role': 'required',
                 'quote': python_quote, 'task_position': 1, 'decision': 'reject'},
            ]}
else:
    body = {'facts': [
        {'fact_id': 'model-dup', 'dimension': 'tools', 'value_id': 'react', 'role': 'required',
         'quote': quote, 'task_position': 1},
        {'fact_id': 'model-dup', 'dimension': 'tools', 'value_id': 'react', 'role': 'mentioned',
         'quote': quote, 'task_position': 1},
        {'fact_id': 'model-dup', 'dimension': 'tools', 'value_id': None, 'proposed_value': 'urql',
         'role': 'mentioned', 'quote': quote, 'task_position': 1},
        {'dimension': 'tools', 'value_id': 'python', 'role': 'required',
         'quote': python_quote, 'task_position': 1},
    ]}
print(json.dumps({'type': 'text', 'sessionID': 'ses_' + str(os.getpid()) + '_' + str(time.time_ns()),
                  'part': {'text': json.dumps(body, ensure_ascii=False)}}))
''', encoding='utf-8')
            fake.chmod(0o755)
            exported = subprocess.run([sys.executable, '-B', str(script), 'manifest', '--database', str(database),
                                       '--ids', record_id, '--out', str(root / 'one.json')],
                                      capture_output=True, text=True)
            self.assertEqual(exported.returncode, 0, exported.stderr)
            ran = subprocess.run([sys.executable, '-B', str(script), 'run', '--opencode', str(fake),
                                  '--database', str(database), '--manifest', str(root / 'one.json'),
                                  '--out', str(root / 'out'), '--phase', 'both', '--workers', '1',
                                  '--max-requests', '2', '--max-runtime-seconds', '1500',
                                  '--cost-policy', 'allow-missing-cost'],
                                 capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            loaded = load_current_annotations(root / 'out')
            annotation = loaded[0]
            accepted = [item for item in annotation['facts'] if item.get('accepted')]
            self.assertEqual(len(accepted), 1)
            self.assertEqual(accepted[0]['value_id'], 'react')
            self.assertEqual(accepted[0]['role'], 'required')
            self.assertEqual(accepted[0]['review_decision'], 'accept')
            self.assertEqual(annotation['dimensions']['tools']['values'], [{'id': 'react', 'role': 'required'}])
            unknowns = [item for item in annotation['facts'] if item.get('review_decision') == 'unknown']
            self.assertTrue(unknowns)
            self.assertTrue(all(item.get('accepted') is False and item.get('candidate') is True for item in unknowns))
            urql = [item for item in annotation['facts'] if item.get('proposed_value') == 'urql']
            self.assertEqual(len(urql), 1)
            self.assertIsNone(urql[0]['value_id'])
            self.assertNotEqual(urql[0]['value_status'], 'resolved_from_quote')
            self.assertFalse(any(item.get('fact_id') == accepted[0]['fact_id'] and item.get('role') != 'required'
                                  and item.get('accepted') for item in annotation['facts']))
            legacy = [item for item in annotation['facts'] if item.get('support') == 'legacy_unverified']
            self.assertTrue(legacy)
            self.assertTrue(all(item.get('accepted') is False and item.get('source_kind') == 'legacy_unverified' for item in legacy))
            self.assertIn('python', {item.get('value_id') for item in legacy})
            self.assertNotIn('python', {item.get('id') for item in annotation['dimensions']['tools']['values']})
            self.assertEqual(search_annotations(loaded, [('tools', ['react'], None)], True), [record_id])
            again = json_lib.loads(json_lib.dumps(annotation))
            review = {'fact_decisions': [
                {'dimension': 'tools', 'value_id': 'react', 'role': 'required',
                 'quote': '页面使用 React 和 urql 取数。', 'task_position': 1, 'decision': 'accept'},
                {'dimension': 'tools', 'value_id': 'react', 'role': 'mentioned',
                 'quote': '页面使用 React 和 urql 取数。', 'task_position': 1, 'decision': 'unknown'},
            ], 'axes': annotation['quality']['axes']}
            skill = {'id': record_id, 'summary': '公开样例。', 'tasks': [
                {'position': 1, 'goal': quote, 'applicability': '', 'outputs': '', 'tags': {'tool': ['python']}}]}
            finalize(again, review, skill)
            self.assertEqual(sum(1 for item in again['facts'] if item.get('accepted')), 1)
            self.assertTrue(all(not item.get('accepted') for item in again['facts'] if item.get('review_decision') == 'unknown'))
            stored = load_current_annotations(root / 'out')
            self.assertEqual(sum(1 for item in stored[0]['facts'] if item.get('accepted')), 1)
            self.assertEqual(search_annotations(stored, [('tools', ['python'], None)], True), [])
            self.assertEqual(search_annotations(stored, [('tools', ['python'], None)], True, 'legacy'), [record_id])
            stale_review = json_lib.loads(json_lib.dumps(annotation))
            for item in stale_review['facts']:
                if item.get('proposed_value') == 'urql':
                    item['value_id'] = 'react'
                    item['value_status'] = 'resolved_from_quote'
            (root / 'reviewed.json').write_text(json_lib.dumps(stale_review), encoding='utf-8')
            replayed = subprocess.run([sys.executable, '-B', str(script), 'replay', '--database', str(database),
                                       '--ids', record_id,
                                       '--generation', str(root / 'out' / 'attempts' / record_id / 'generate' / 'response.txt'),
                                       '--review', str(root / 'out' / 'attempts' / record_id / 'review' / 'response.txt'),
                                       '--reviewed-annotation', str(root / 'reviewed.json'),
                                       '--out', str(root / 'replayed.json')],
                                      capture_output=True, text=True)
            self.assertEqual(replayed.returncode, 0, replayed.stderr)
            receipt = json_lib.loads(replayed.stdout)
            self.assertFalse(receipt['calls_model'])
            self.assertEqual(receipt['replay_status'], 'candidate_semantics_changed')
            self.assertFalse(receipt['prior_review_reusable'])
            self.assertEqual(receipt['accepted'], 0)
            self.assertEqual(receipt['grade'], 'U')

    def test_cli_publishes_reviewed_runs_and_reviews_past_invalid_output(self):
        import sqlite3
        import subprocess
        import sys
        from build import SCHEMA
        from enrichment import load_catalog, load_current_annotations, map_record, search_annotations, source_digest
        script = Path(__file__).resolve().parents[1] / 'library' / 'enrichment.py'
        with TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            rows = {
                'a' * 32: ('使用 Python 排查故障。', 'D1', True),
                'b' * 32: ('整理会议纪要。', 'R', True),
                'c' * 32: ('空任务。', 'U', False),
                'd' * 32: ('保留的旧记录。', 'D1', True),
            }
            for record_id, (goal, _grade, _reviewed) in rows.items():
                connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    record_id, '标题', goal, 'code', 'catalogue', '后端与 API', 'unreviewed',
                    '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, goal))
                connection.execute(
                    'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                    (record_id, 1, goal, '', '[]', '{"action": [], "tool": []}'))
            connection.commit()
            connection.close()
            catalogue = {item['id']: item for item in load_catalog(database)[0]}

            def reviewed(record_id, grade, accept):
                skill = catalogue[record_id]
                annotation = map_record(skill, skill['tasks'], source_hash=source_digest(skill))
                annotation['quality'] = {
                    'grade': grade, 'model_review': 'completed', 'rule_version': 'canonical-value/v1',
                    'diversity': 'same_model_new_session', 'execution': 'not_run',
                }
                if accept:
                    annotation['facts'].append({
                        'fact_id': 'f-' + record_id[:4], 'dimension': 'tools', 'value_id': 'python',
                        'role': 'required', 'quote': skill['tasks'][0]['goal'], 'support': 'direct_explicit',
                        'program_evidence': True, 'review_decision': 'accept', 'accepted': True,
                        'candidate': False, 'scope': {'level': 'task', 'task_position': 1},
                    })
                annotation['facts'].append({
                    'fact_id': 'u-' + record_id[:4], 'dimension': 'tools', 'value_id': 'docker',
                    'role': 'mentioned', 'quote': skill['tasks'][0]['goal'], 'support': 'bounded_inference',
                    'program_evidence': False, 'review_decision': 'unknown', 'accepted': True,
                    'candidate': False, 'scope': {'level': 'task', 'task_position': 1},
                })
                annotation['fingerprint'] = 'fp-' + grade + '-' + record_id[:4]
                return annotation

            def write_run(path, items):
                path.mkdir()
                completed = {}
                for record_id, phase, annotation in items:
                    completed[record_id] = {
                        'phase': phase, 'source_hash': annotation.get('source_hash'), 'annotation': annotation,
                    }
                (path / 'batch-state.json').write_text(json.dumps({'completed': completed, 'stopped': None}), encoding='utf-8')

            keep = reviewed('d' * 32, 'D1', True)
            write_run(root / 'slice-reviewed', [
                ('a' * 32, 'reviewed', reviewed('a' * 32, 'D1', True)),
                ('b' * 32, 'reviewed', reviewed('b' * 32, 'R', True)),
            ])
            draft = reviewed('c' * 32, 'U', False)
            draft['quality']['model_review'] = 'draft_pending_review'
            write_run(root / 'slice-draft', [('c' * 32, 'generated', draft)])
            destination = root / 'published'
            destination.mkdir()
            snapshot = destination / 'snapshots' / 'oldsnap'
            snapshot.mkdir(parents=True)
            (snapshot / 'annotations.jsonl').write_text(json.dumps(keep) + '\n', encoding='utf-8')
            (destination / 'current.json').write_text(json.dumps({
                'snapshot': 'oldsnap', 'previous': None, 'fingerprint': 'old', 'batch_id': 'seed', 'records': 1,
            }), encoding='utf-8')
            before_db = database.read_bytes()

            def cli(args):
                return subprocess.run([sys.executable, '-B', str(script), *args], capture_output=True, text=True)

            preview = cli(['publish', '--database', str(database), '--out', str(destination),
                           '--run', str(root / 'slice-reviewed'), '--run', str(root / 'slice-draft')])
            self.assertEqual(preview.returncode, 0, preview.stderr)
            shown = json.loads(preview.stdout)
            self.assertFalse(shown['applied'])
            self.assertEqual(shown['writes'], 0)
            self.assertEqual(json.loads((destination / 'current.json').read_text(encoding='utf-8'))['snapshot'], 'oldsnap')
            applied = cli(['publish', '--database', str(database), '--out', str(destination),
                           '--run', str(root / 'slice-reviewed'), '--run', str(root / 'slice-draft'), '--apply'])
            self.assertEqual(applied.returncode, 0, applied.stderr)
            body = json.loads(applied.stdout)
            self.assertTrue(body['applied'])
            self.assertEqual(body['grades'], {'D1': 1, 'R': 1})
            self.assertEqual(database.read_bytes(), before_db)
            loaded = {item['record_id']: item for item in load_current_annotations(destination)}
            self.assertIn('d' * 32, loaded)
            self.assertNotIn('c' * 32, loaded)
            self.assertEqual(loaded['a' * 32]['quality']['grade'], 'D1')
            self.assertTrue(loaded['a' * 32]['quality']['recommend'])
            self.assertFalse(loaded['b' * 32]['quality']['recommend'])
            self.assertEqual(loaded['a' * 32]['dimensions']['tools']['values'], [{'id': 'python', 'role': 'required'}])
            self.assertFalse(any(item.get('value_id') == 'docker' and item.get('accepted') for item in loaded['a' * 32]['facts']))
            self.assertEqual(search_annotations(list(loaded.values()), [('tools', ['python'], None)], True), ['a' * 32, 'b' * 32, 'd' * 32])
            again = cli(['publish', '--database', str(database), '--out', str(destination),
                         '--run', str(root / 'slice-reviewed'), '--run', str(root / 'slice-draft'), '--apply'])
            self.assertTrue(json.loads(again.stdout)['idempotent'])
            conflict_dir = root / 'slice-conflict'
            other = reviewed('a' * 32, 'D1', True)
            other['fingerprint'] = 'different'
            write_run(conflict_dir, [('a' * 32, 'reviewed', other)])
            refused = cli(['publish', '--database', str(database), '--out', str(destination),
                           '--run', str(conflict_dir), '--apply'])
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(json.loads((destination / 'current.json').read_text(encoding='utf-8'))['snapshot'], body['snapshot'])
            rolled = cli(['rollback', '--out', str(destination), '--snapshot', body['previous'], '--apply'])
            self.assertEqual(json.loads(rolled.stdout)['rolled_back'], True)
            restored = load_current_annotations(destination)
            self.assertEqual([item['record_id'] for item in restored], ['d' * 32])

            fake = root / 'opencode'
            fake.write_text('''#!/usr/bin/env python3
import json, sys
title = ''
if '--title' in sys.argv:
    title = sys.argv[sys.argv.index('--title') + 1]
if sys.argv[1:3] == ['api', 'model.list']:
    print(json.dumps({'data': [{'providerID': 'opencode-go', 'id': 'iceman-contributor-free',
        'enabled': True, 'status': 'active',
        'cost': [{'input': 0, 'output': 0, 'cache': {'read': 0, 'write': 0}}]}]}))
    raise SystemExit
if sys.argv[1:3] == ['api', 'config.get']:
    print('[]')
    raise SystemExit
if sys.argv[1:3] == ['session', 'export']:
    print(json.dumps({'messages': [{'type': 'assistant', 'info': {
        'role': 'assistant', 'cost': 0, 'finish': 'stop',
        'model': {'providerID': 'opencode-go', 'id': 'iceman-contributor-free'}}}]}))
    raise SystemExit
if 'bbbb' in title:
    print(json.dumps({'type': 'error', 'error': {
        'type': 'provider.invalid-output', 'message': 'stream ended without finish_reason'}}))
    raise SystemExit(1)
print(json.dumps({'type': 'text', 'sessionID': 'ses-' + title[-6:], 'part': {'text': json.dumps({
    'facts': [], 'axes': {'source_fidelity': 'limited', 'structural_completeness': 'limited',
                          'actionability': 'limited', 'limitations_and_risks': 'limited',
                          'classification_and_tag_fit': 'limited'}, 'fact_decisions': []})}}))
''', encoding='utf-8')
            fake.chmod(0o755)
            manifest = root / 'two.json'
            two = cli(['manifest', '--database', str(database), '--ids', 'a' * 32 + ',' + 'b' * 32, '--out', str(manifest)])
            self.assertEqual(two.returncode, 0, two.stderr)
            first = cli(['run', '--opencode', str(fake), '--database', str(database), '--manifest', str(manifest),
                         '--out', str(root / 'recover'), '--phase', 'both', '--workers', '1', '--max-requests', '4',
                         '--max-runtime-seconds', '1500', '--cost-policy', 'allow-missing-cost'])
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            report = json.loads(first.stdout)
            self.assertIsNone(report['stopped'])
            self.assertEqual(report['error_kinds'], {'provider_invalid_output': 1})
            state = json.loads((root / 'recover' / 'batch-state.json').read_text(encoding='utf-8'))
            self.assertEqual(state['completed']['b' * 32]['phase'], 'error')
            self.assertTrue(state['completed']['b' * 32]['will_not_retry'])
            self.assertNotEqual(state['completed']['a' * 32]['phase'], 'error')
            calls = (root / 'recover' / 'attempts')
            self.assertTrue((calls / ('a' * 32) / 'review').exists())
            self.assertFalse((calls / ('b' * 32) / 'review').exists())
            state['stopped'] = 'tool_or_transport'
            state['completed']['a' * 32]['phase'] = 'generated'
            (root / 'recover' / 'batch-state.json').write_text(json.dumps(state), encoding='utf-8')
            resumed = cli(['run', '--opencode', str(fake), '--database', str(database), '--manifest', str(manifest),
                           '--out', str(root / 'recover'), '--phase', 'review', '--workers', '1',
                           '--max-requests', '24', '--max-runtime-seconds', '1500',
                           '--cost-policy', 'allow-missing-cost', '--resume-provider-invalid'])
            self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
            after = json.loads((root / 'recover' / 'batch-state.json').read_text(encoding='utf-8'))
            self.assertIsNone(after['stopped'])
            self.assertEqual(after['completed']['a' * 32]['phase'], 'reviewed')
            self.assertEqual(after['completed']['b' * 32]['phase'], 'error')
            self.assertEqual(json.loads(resumed.stdout)['calls'], 1)
            paid = dict(state)
            paid['stopped'] = 'tool_or_transport'
            paid['completed']['a' * 32]['turns'] = [{
                'providerID': 'opencode-go', 'id': 'iceman-contributor-free', 'cost_known': True, 'cost': 2,
            }]
            (root / 'paid' ).mkdir()
            (root / 'paid' / 'batch-state.json').write_text(json.dumps(paid), encoding='utf-8')
            halted = cli(['run', '--opencode', str(fake), '--database', str(database), '--manifest', str(manifest),
                          '--out', str(root / 'paid'), '--phase', 'review', '--workers', '1',
                          '--cost-policy', 'allow-missing-cost', '--resume-provider-invalid'])
            self.assertNotEqual(halted.returncode, 0)
            self.assertIn('resume refused', halted.stderr)

    def test_value_search_keeps_roles_and_does_not_treat_legacy_as_reviewed(self):
        import os
        import sqlite3
        import serve
        from build import SCHEMA
        from enrichment import Store, search_annotations

        def reviewed(record_id, facts, state_values):
            dimensions = {name: {'state': 'unknown', 'reason': 'not_yet_annotated', 'values': []}
                          for name in ('task_action', 'tools', 'input_kind', 'output_kind', 'scenario',
                                       'requirements', 'side_effects', 'kind')}
            for name, values in state_values.items():
                dimensions[name] = {'state': 'known', 'reason': None, 'values': values}
            return {
                'schema': 'atlas-skill-enrichment/v0.1', 'record_id': record_id, 'fingerprint': record_id,
                'source_hash': 'h', 'dimensions': dimensions, 'facts': facts,
                'quality': {'grade': 'D1', 'model_review': 'completed'},
            }

        def fact(dimension, value, role, support='direct_explicit', accepted=True, decision='accept', position=1):
            return {
                'dimension': dimension, 'value_id': value, 'role': role, 'support': support,
                'accepted': accepted, 'review_decision': decision,
                'scope': {'level': 'task', 'task_position': position},
            }

        image = reviewed('1' * 32, [
            fact('output_kind', 'image', 'mentioned'),
        ], {'output_kind': [{'id': 'image', 'role': 'mentioned'}]})
        sql = reviewed('2' * 32, [
            fact('tools', 'sql', 'mentioned'),
            fact('tools', 'sql', 'unknown', support='legacy_unverified', accepted=False, decision=None),
            fact('output_kind', 'image', 'mentioned', position=2),
        ], {'tools': [{'id': 'sql', 'role': 'mentioned'}], 'output_kind': [{'id': 'image', 'role': 'mentioned'}]})
        rows = [image, sql]
        self.assertEqual(search_annotations(rows, [('output_kind', ['image'], None)]), ['1' * 32, '2' * 32])
        self.assertEqual(search_annotations(rows, [('output_kind', ['image'], None)], True, 'required'), [])
        self.assertEqual(search_annotations(rows, [('tools', ['sql'], None)]), ['2' * 32])
        self.assertEqual(search_annotations(rows, [('tools', ['sql'], None)], True, 'required'), [])
        self.assertEqual(search_annotations(rows, [('tools', ['sql'], None)], True, 'legacy'), ['2' * 32])
        self.assertEqual(search_annotations([reviewed('3' * 32, [
            fact('tools', 'sql', 'unknown', support='legacy_unverified', accepted=False, decision=None),
        ], {})], [('tools', ['sql'], None)]), [])
        self.assertEqual(search_annotations(rows, [('tools', ['sql'], None)], True, 'any'), ['2' * 32])
        unknown = reviewed('4' * 32, [fact('output_kind', 'image', 'mentioned', accepted=False, decision='unknown')], {})
        self.assertEqual(search_annotations([unknown], [('output_kind', ['image'], None)]), [])
        self.assertEqual(search_annotations(rows, [('output_kind', ['image'], None), ('tools', ['sql'], None)], True), [])
        self.assertEqual(search_annotations([sql], [('output_kind', ['image'], None), ('tools', ['sql'], None)], False), ['2' * 32])
        with TemporaryDirectory() as temp:
            database = Path(temp) / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            for record_id in ('1' * 32, '2' * 32, '3' * 32):
                connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    record_id, '标题', '摘要', 'code', 'catalogue', '后端与 API', 'unreviewed',
                    '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, '摘要'))
            from task_search import add_tasks
            add_tasks(connection, '3' * 32, '标题', [
                {'goal': '诊断 SQL 查询'}, {'goal': '使用 Python 脚本'},
            ])
            connection.commit()
            store = Store(temp)
            store.apply([image, sql], 'role-contract')
            os.environ['ATLAS_ENRICHMENT_DIR'] = temp
            try:
                connection.row_factory = sqlite3.Row
                listed = serve.list_skills(connection, {'edim': ['output_kind'], 'evalue': ['image']})
                required = serve.list_skills(connection, {'edim': ['output_kind'], 'evalue': ['image'], 'erole': ['required']})
                legacy = serve.list_skills(connection, {'edim': ['tools'], 'evalue': ['sql'], 'erole': ['legacy']})
                pairs = {'edim': ['tools'], 'evalue': ['sql'], 'edim2': ['tools'], 'evalue2': ['python'], 'erole': ['legacy']}
                legacy_pair = serve.list_skills(connection, pairs)
                legacy_pair_separate = serve.list_skills(connection, {**pairs, 'esame': ['0']})
                meta = serve.enrichment_meta(connection, {})
                plain = serve.list_skills(connection, {})
            finally:
                os.environ.pop('ATLAS_ENRICHMENT_DIR', None)
            self.assertEqual(sorted(item['id'] for item in listed['items']), ['1' * 32, '2' * 32])
            self.assertEqual(required['items'], [])
            self.assertEqual([item['id'] for item in legacy['items']], ['2' * 32, '3' * 32])
            self.assertEqual(legacy['facets']['topics'][0]['count'], 2)
            self.assertEqual(legacy_pair['total'], 0)
            self.assertEqual([item['id'] for item in legacy_pair_separate['items']], ['3' * 32])
            self.assertEqual(meta['values']['output_kind']['image'],
                             {'label': '图片', 'any': 2, 'required': 0, 'choice': 0, 'prohibited': 0, 'legacy': 0})
            self.assertEqual(plain['total'], 3)

    def test_identical_rejected_closed_phrase_collapses_without_new_acceptance(self):
        import sqlite3
        import subprocess
        import sys
        from build import SCHEMA
        from enrichment import fact, finalize, load_catalog, load_current_annotations, map_record, same_task_query, source_digest
        script = Path(__file__).resolve().parents[1] / 'library' / 'enrichment.py'
        with TemporaryDirectory() as temp:
            root = Path(temp)
            database = root / 'catalog.sqlite3'
            connection = sqlite3.connect(database)
            connection.executescript(SCHEMA)
            for record_id, goal in (('a' * 32, '需要登录才能继续。'), ('b' * 32, '使用 Python 排查故障。'), ('d' * 32, '保留。')):
                connection.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    record_id, '标题', goal, 'code', 'catalogue', '后端与 API', 'unreviewed',
                    '2026-11-01T00:00:00+00:00', 'owner/example', '', 1, record_id, goal))
                connection.execute(
                    'INSERT INTO catalog_tasks(skill, position, goal, applicability, outputs, tags) VALUES (?,?,?,?,?,?)',
                    (record_id, 1, goal, '', '[]', '{"action": [], "tool": []}'))
            connection.commit()
            connection.close()
            catalogue = {item['id']: item for item in load_catalog(database)[0]}

            def base(record_id):
                skill = catalogue[record_id]
                annotation = map_record(skill, skill['tasks'], source_hash=source_digest(skill))
                annotation['quality'] = {
                    'grade': 'D1', 'model_review': 'completed', 'rule_version': 'canonical-value/v1',
                    'execution': 'not_run',
                }
                return annotation

            duplicate = base('a' * 32)
            closed = {
                'fact_id': 'dup-auth', 'dimension': 'requirements', 'value_id': 'authentication',
                'role': 'required', 'quote': '需要登录才能继续。', 'method': 'closed_phrase',
                'support': 'direct_explicit', 'accepted': False, 'candidate': True,
                'review_decision': 'conflict', 'program_evidence': True,
                'scope': {'level': 'skill'},
            }
            duplicate['facts'].extend([dict(closed), dict(closed)])
            duplicate['facts'].append({
                'fact_id': 'keep-python', 'dimension': 'tools', 'value_id': 'python', 'role': 'required',
                'quote': '需要登录才能继续。', 'support': 'direct_explicit', 'accepted': True,
                'candidate': False, 'review_decision': 'accept', 'program_evidence': True,
                'scope': {'level': 'task', 'task_position': 1},
            })
            duplicate['fingerprint'] = 'fp-a'
            clean = base('b' * 32)
            clean['facts'].append({
                'fact_id': 'py', 'dimension': 'tools', 'value_id': 'python', 'role': 'required',
                'quote': '使用 Python 排查故障。', 'support': 'direct_explicit', 'accepted': True,
                'candidate': False, 'review_decision': 'accept', 'program_evidence': True,
                'scope': {'level': 'task', 'task_position': 1},
            })
            clean['fingerprint'] = 'fp-b'
            kept = base('d' * 32)
            kept['fingerprint'] = 'fp-d'
            run_dir = root / 'held48'
            (run_dir / 'attempts' / ('a' * 32) / 'review').mkdir(parents=True)
            (run_dir / 'attempts' / ('a' * 32) / 'review' / 'response.txt').write_text(json.dumps({
                'fact_decisions': [
                    {'fact_id': 'dup-auth', 'decision': 'reject'},
                    {'fact_id': 'dup-auth', 'decision': 'reject'},
                    {'fact_id': 'keep-python', 'decision': 'accept'},
                ],
            }), encoding='utf-8')
            (run_dir / 'batch-state.json').write_text(json.dumps({'completed': {
                'a' * 32: {'phase': 'reviewed', 'annotation': duplicate},
                'b' * 32: {'phase': 'reviewed', 'annotation': clean},
            }, 'stopped': None}), encoding='utf-8')
            before_state = (run_dir / 'batch-state.json').read_bytes()
            destination = root / 'published'
            destination.mkdir()
            snap = destination / 'snapshots' / 'oldsnap'
            snap.mkdir(parents=True)
            (snap / 'annotations.jsonl').write_text(json.dumps(kept) + '\n', encoding='utf-8')
            (destination / 'current.json').write_text(json.dumps({
                'snapshot': 'oldsnap', 'previous': None, 'fingerprint': 'old', 'batch_id': 'seed', 'records': 1,
            }), encoding='utf-8')

            def cli(args):
                return subprocess.run([sys.executable, '-B', str(script), *args], capture_output=True, text=True)

            preview = cli(['publish', '--database', str(database), '--out', str(destination), '--run', str(run_dir)])
            self.assertEqual(preview.returncode, 0, preview.stderr)
            shown = json.loads(preview.stdout)
            self.assertEqual(shown['writes'], 0)
            self.assertEqual(shown['normalized_identical_rejects'], ['a' * 32])
            self.assertEqual((run_dir / 'batch-state.json').read_bytes(), before_state)
            applied = cli(['publish', '--database', str(database), '--out', str(destination),
                           '--run', str(run_dir), '--apply'])
            self.assertEqual(applied.returncode, 0, applied.stderr)
            loaded = {item['record_id']: item for item in load_current_annotations(destination)}
            self.assertEqual(set(loaded), {'a' * 32, 'b' * 32, 'd' * 32})
            auth = [item for item in loaded['a' * 32]['facts'] if item.get('value_id') == 'authentication']
            self.assertEqual(len(auth), 1)
            self.assertEqual(auth[0]['review_decision'], 'reject')
            self.assertFalse(auth[0]['accepted'])
            self.assertEqual(len([item['fact_id'] for item in loaded['a' * 32]['facts'] if item.get('fact_id') == 'dup-auth']), 1)
            kept_accept = [item for item in loaded['a' * 32]['facts'] if item.get('fact_id') == 'keep-python']
            self.assertEqual(len(kept_accept), 1)
            self.assertTrue(kept_accept[0]['accepted'])
            self.assertEqual(kept_accept[0]['review_decision'], 'accept')
            self.assertEqual(loaded['a' * 32]['quality']['grade'], 'D1')
            different = dict(closed)
            different['role'] = 'mentioned'
            different['fact_id'] = 'dup-auth'
            split = base('a' * 32)
            split['facts'].extend([dict(closed), different])
            split['fingerprint'] = 'fp-split'
            split_dir = root / 'split'
            split_dir.mkdir()
            (split_dir / 'batch-state.json').write_text(json.dumps({'completed': {
                'a' * 32: {'phase': 'reviewed', 'annotation': split},
                'b' * 32: {'phase': 'reviewed', 'annotation': clean},
            }}), encoding='utf-8')
            partial = cli(['publish', '--database', str(database), '--out', str(root / 'other'),
                           '--run', str(split_dir), '--apply'])
            self.assertEqual(partial.returncode, 0, partial.stderr)
            partial_ids = {item['record_id'] for item in load_current_annotations(root / 'other')}
            self.assertNotIn('a' * 32, partial_ids)
            self.assertIn('b' * 32, partial_ids)
            task_one = {'dimension': 'input_kind', 'value_id': 'document', 'role': 'required', 'accepted': True,
                        'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 1}}
            task_two = {'dimension': 'output_kind', 'value_id': 'document', 'role': 'required', 'accepted': True,
                        'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 2}}
            same = dict(task_two, scope={'level': 'task', 'task_position': 1})
            skill_fact = {'dimension': 'kind', 'value_id': 'execution_workflow', 'role': 'required', 'accepted': True,
                          'review_decision': 'accept', 'scope': {'level': 'skill'}}
            skill_a = catalogue['a' * 32]
            generated = map_record(skill_a, skill_a['tasks'], source_hash=source_digest(skill_a))
            for _ in range(2):
                generated['facts'].append(fact(
                    skill_a['id'], {'level': 'skill'}, 'requirements', 'authentication', 'required',
                    'direct_explicit', '需要登录才能继续。', 'supplied_text', generated['source_hash'], 'closed_phrase'))
            closed_id = generated['facts'][-1]['fact_id']
            finalize(generated, {'axes': {}, 'fact_decisions': [
                {'fact_id': closed_id, 'decision': 'reject'},
                {'fact_id': closed_id, 'decision': 'reject'},
            ]}, skill_a)
            generated_auth = [item for item in generated['facts'] if item.get('fact_id') == closed_id]
            self.assertEqual(len(generated_auth), 1)
            self.assertEqual(generated_auth[0]['review_decision'], 'reject')
            self.assertFalse(generated_auth[0]['accepted'])
            unknown = map_record(skill_a, skill_a['tasks'], source_hash=source_digest(skill_a))
            unknown['facts'].append(fact(
                skill_a['id'], {'level': 'skill'}, 'requirements', 'authentication', 'required',
                'direct_explicit', '需要登录才能继续。', 'supplied_text', unknown['source_hash'], 'closed_phrase'))
            finalize(unknown, {'axes': {}, 'fact_decisions': [
                {'fact_id': unknown['facts'][-1]['fact_id'], 'decision': 'unknown'},
            ]}, skill_a)
            self.assertFalse(any(item.get('accepted') for item in unknown['facts']))
            split_ann = map_record(skill_a, skill_a['tasks'], source_hash=source_digest(skill_a))
            required_fact = fact(
                skill_a['id'], {'level': 'skill'}, 'requirements', 'authentication', 'required',
                'direct_explicit', '需要登录才能继续。', 'supplied_text', split_ann['source_hash'], 'closed_phrase')
            mentioned_fact = fact(
                skill_a['id'], {'level': 'skill'}, 'requirements', 'authentication', 'mentioned',
                'direct_explicit', '需要登录才能继续。', 'supplied_text', split_ann['source_hash'], 'closed_phrase')
            mentioned_fact['fact_id'] = required_fact['fact_id']
            split_ann['facts'].extend([required_fact, mentioned_fact])
            finalize(split_ann, {'axes': {}, 'fact_decisions': [
                {'fact_id': required_fact['fact_id'], 'decision': 'accept'},
            ]}, skill_a)
            split_roles = sorted(item['role'] for item in split_ann['facts'] if item.get('dimension') == 'requirements')
            self.assertEqual(split_roles, ['mentioned', 'required'])
            self.assertTrue(all(
                item.get('review_decision') == 'conflict' and item.get('accepted') is False
                for item in split_ann['facts'] if item.get('dimension') == 'requirements'))
            self.assertEqual(same_task_query([task_one, task_two], {'input_kind': ['document'], 'output_kind': ['document']}, True), [])
            self.assertTrue(same_task_query([task_one, same], {'input_kind': ['document'], 'output_kind': ['document']}, True))
            self.assertTrue(same_task_query([skill_fact, task_one], {'kind': ['execution_workflow'], 'input_kind': ['document']}, True))
            self.assertEqual(same_task_query([
                dict(skill_fact, scope={'level': 'task', 'task_position': 1}),
                {'dimension': 'output_kind', 'value_id': 'decision_or_plan', 'role': 'required', 'accepted': True,
                 'review_decision': 'accept', 'scope': {'level': 'task', 'task_position': 2}},
            ], {'kind': ['execution_workflow'], 'output_kind': ['decision_or_plan']}, True), [])

    def test_official_unknown_stays_u_and_unofficial_fidelity_is_not_d1(self):
        from enrichment import AXIS_VALUES, axis_vocabulary_clause, finalize, review_prompt
        scope = {
            'independent': True, 'source_scope': 'summary_and_tasks',
            'na_evidence': {}, 'diversity': 'same_model_new_session',
        }
        unknown_axes = {axis: 'limited' for axis in AXES}
        unknown_axes['source_fidelity'] = 'unknown'
        self.assertEqual(derive_grade(dict(scope, axes=unknown_axes), [])['grade'], 'U')
        limited_axes = {axis: 'limited' for axis in AXES}
        self.assertEqual(derive_grade(dict(scope, axes=limited_axes), [])['grade'], 'D1')
        # The grade rule itself is unchanged: a near-synonym that reaches derive_grade is still D1.
        # finalize must not let that happen.
        self.assertEqual(derive_grade(dict(scope, axes={'source_fidelity': 'summary_only'}), [])['grade'], 'D1')
        sample = skill()
        sample['summary'] = '公开样例摘要。'
        sample['tasks'] = [{'position': 1, 'goal': '完成这项公开样例。', 'applicability': '', 'outputs': ''}]

        def reviewed(axes):
            annotation = map_record(sample, sample['tasks'], source_hash='h')
            finalize(annotation, {'axes': axes, 'fact_decisions': []}, sample)
            return annotation

        official_unknown = reviewed({'source_fidelity': 'unknown', 'actionability': 'limited'})
        self.assertEqual(official_unknown['quality']['grade'], 'U')
        self.assertEqual(official_unknown['quality']['model_review'], 'completed')
        self.assertEqual(official_unknown['quality']['axes']['source_fidelity'], 'unknown')
        self.assertNotIn('unofficial_axes', official_unknown['quality'])
        official_limited = reviewed({'source_fidelity': 'limited'})
        self.assertEqual(official_limited['quality']['grade'], 'D1')
        self.assertEqual(official_limited['quality']['model_review'], 'completed')
        remapped = reviewed({'source_fidelity': 'pass', 'structural_completeness': 'pass'})
        self.assertEqual(remapped['quality']['axes']['source_fidelity'], 'limited')
        self.assertEqual(remapped['quality']['axes']['source_fidelity_reason'], 'supply_is_summary_and_tasks_only')
        self.assertEqual(remapped['quality']['grade'], 'D1')
        self.assertNotIn('unofficial_axes', remapped['quality'])
        missing = reviewed({})
        self.assertEqual(missing['quality']['grade'], 'D1')
        self.assertEqual(missing['quality']['model_review'], 'completed')
        self.assertNotIn('unofficial_axes', missing['quality'])
        for token in ('summary_only', 'partial', 'insufficient_evidence', 'Unknown'):
            annotation = reviewed({'source_fidelity': token, 'actionability': 'pass'})
            self.assertNotEqual(annotation['quality']['grade'], 'D1', token)
            self.assertNotEqual(annotation['quality']['grade'], 'U', token)
            self.assertIsNone(annotation['quality']['grade'])
            self.assertEqual(annotation['quality']['model_review'], 'axis_vocabulary_invalid')
            self.assertEqual(annotation['quality']['grade_withheld_reason'], 'unofficial_source_fidelity')
            self.assertFalse(annotation['quality']['recommend'])
            self.assertEqual(annotation['quality']['unofficial_axes']['source_fidelity'], token)
            self.assertNotIn('source_fidelity', annotation['quality']['axes'])
            self.assertEqual(annotation['quality']['axes'].get('actionability'), 'pass')
        failed = reviewed({'source_fidelity': 'summary_only', 'actionability': 'fail'})
        self.assertEqual(failed['quality']['grade'], 'R')
        self.assertEqual(failed['quality']['model_review'], 'completed')
        self.assertEqual(failed['quality']['unofficial_axes']['source_fidelity'], 'summary_only')
        self.assertNotIn('source_fidelity', failed['quality']['axes'])
        mixed = reviewed({'source_fidelity': 'limited', 'actionability': 'partial'})
        self.assertEqual(mixed['quality']['grade'], 'D1')
        self.assertEqual(mixed['quality']['axes']['source_fidelity'], 'limited')
        self.assertNotIn('actionability', mixed['quality']['axes'])
        self.assertEqual(mixed['quality']['unofficial_axes']['actionability'], 'partial')
        clause = axis_vocabulary_clause()
        prompt = review_prompt(sample, official_unknown)
        self.assertIn(clause, prompt)
        self.assertIn('unknown、pass、limited、fail、not_applicable', prompt)
        for value in AXIS_VALUES:
            self.assertIn(value, prompt)
        self.assertIn('decision 写 unknown', prompt)


if __name__ == '__main__':
    unittest.main()
