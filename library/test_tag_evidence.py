import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from build import SCHEMA
from enrichment import connect_readonly
from tag_evidence import FILENAME, build_index, match_evidence, open_index, task_evidence
from task_labels import material_kind


def clues(goal='', when='', inputs=(), outputs=(), steps=()):
    task = {'goal': goal, 'applicability': when, 'inputs': inputs, 'outputs': json.dumps(outputs, ensure_ascii=False),
            'steps': steps}
    return {(dimension, value): (field, quote) for dimension, value, field, quote, _role in task_evidence(task)}


class TagEvidenceTests(unittest.TestCase):
    def test_artifact_fields_and_metadata_are_distinct(self):
        found = clues(inputs=['电子表格 ID 或完整 URL', '用户要求的输出格式（.xlsx）', '视频文件路径 video.mov',
                              '输出文件路径（--out，如 /tmp/frame.jpg）', '可选：limit、format（JSON/CSV/XLSX）',
                              '--format all|csv|xlsx|pdf 过滤', '可用计算器、电子表格、代码执行环境'],
                      outputs=['提取的帧图像文件（例如 frame.png）', '结果工作簿 .xlsx'])
        self.assertNotIn(('input_kind', 'spreadsheet'), found)
        self.assertNotIn(('tools', 'excel'), found)
        self.assertNotIn(('input_kind', 'image'), found)
        self.assertNotIn(('input_kind', 'document'), found)
        self.assertNotIn(('input_kind', 'structured_data'), found)
        self.assertEqual(found['input_kind', 'video'][0], 'inputs')
        self.assertEqual(found['output_kind', 'image'][0], 'outputs')
        self.assertEqual(found['output_kind', 'spreadsheet'][0], 'outputs')
        self.assertNotIn(('input_kind', 'spreadsheet'), clues(inputs=['spreadsheet_id or spreadsheet name']))
        self.assertNotIn(('output_kind', 'document'), clues(outputs=['Interactive API documentation at /docs']))
        self.assertNotIn(('output_kind', 'document'), clues(outputs=['申报截止日（按文档所述）']))

    def test_more_specific_deliverables_preserve_direction(self):
        found = clues(inputs=['案件事实和交易文件', '用户指定输出格式为检查清单'],
                      outputs=['Tatbestandsmatrix mit konkreten Belegen', '应纳税额', '核查清单的链接'])
        self.assertEqual(found['input_kind', 'case_material'][0], 'inputs')
        self.assertEqual(found['output_kind', 'assessment_matrix'][0], 'outputs')
        self.assertEqual(found['output_kind', 'tax_computation'][0], 'outputs')
        self.assertNotIn(('output_kind', 'checklist'), found)
        self.assertNotIn(('output_kind', 'checklist'), clues(outputs=['Benötigter Output-Typ: Memo, Checkliste, Tabelle']))
        supplied = task_evidence({'goal': '', 'applicability': '', 'outputs': '["Prüfmatrix oder Checkliste"]'})
        self.assertEqual({row[4] for row in supplied}, {'alternative'})

    def test_new_scenarios_and_confirmation_stay_on_their_task(self):
        found = clues('在获得用户明确批准后提交材料', '向该地法院提交申请之前')
        self.assertEqual(found['scenario', 'before_court_filing'][0], 'applicability')
        self.assertEqual(found['requirements', 'human_confirmation'][0], 'goal')
        self.assertNotIn(('scenario', 'before_court_filing'), clues(when='提交代码之前'))
        self.assertNotIn(('tools', 'cursor'), clues('使用 cursor 读取数据库结果'))

    def test_terms_need_the_relevant_action_or_tool(self):
        self.assertNotIn(('task_action', 'ci'), clues('创建并运行 Qwik City 项目'))
        self.assertNotIn(('task_action', 'analyze'), clues('从接口获取搜索分析数据'))
        self.assertNotIn(('task_action', 'test'), clues('按统一模板汇总生成测试报告'))
        self.assertNotIn(('tools', 'react'), clues('安装并配置 Preact，使其兼容 React 导入'))
        self.assertNotIn(('tools', 'react'), clues(inputs=['目标使用场景（需代码控制、React/Next.js/原生 JS）']))
        self.assertNotIn(('tools', 'kubernetes'), clues(inputs=['已部署的 Tetragon（Kubernetes 示例使用 Helm）']))
        self.assertNotIn(('requirements', 'network'), clues(when='调查期间或需要网络侧可见性时'))
        self.assertNotIn(('requirements', 'network'), clues(when='本地检查不需要网络'))
        self.assertIn(('task_action', 'ci'), clues('配置 CI/CD 流水线'))
        self.assertIn(('task_action', 'analyze'), clues('分析数据并给出结论'))
        self.assertIn(('tools', 'react'), clues('使用 React 实现列表'))
        self.assertIn(('tools', 'python'), clues(inputs=['Python 3.10+ 环境']))
        self.assertIn(('tools', 'rube_mcp'), clues('使用 Rube MCP 调用工具。'))
        self.assertNotIn(('tools', 'rube_mcp'), clues('仅展示示例：使用 Rube MCP 调用工具。'))
        self.assertNotIn(('tools', 'git'), clues('Generate a changelog with git-cliff using conventional commits.'))

    def test_explicit_negation_and_optional_evidence(self):
        self.assertNotIn(('task_action', 'manage_records'), clues(steps=['从不修改记录']))
        self.assertNotIn(('task_action', 'financial_calculation'), clues('本概览不计算税额'))
        self.assertNotIn(('task_action', 'operate_commands'), clues(steps=['Never run parallel scripts.']))
        self.assertIn(('task_action', 'manage_records'), clues('创建一条日历记录'))
        self.assertIn(('task_action', 'query_records'), clues('读取已有记录，不创建日历条目'))
        self.assertNotIn(('output_kind', 'document'), clues(outputs=['API 文档地址']))
        self.assertIn(('output_kind', 'document'), clues(outputs=['同时交付使用文档和 API 文档地址']))
        self.assertNotIn(('output_kind', 'document'), clues(outputs=['可选的提取后 handoff.json（由脚本生成，文档所述）']))
        self.assertIn(('output_kind', 'document'), clues(outputs=['按文档所述生成备忘录']))
        self.assertNotIn(('input_kind', 'structured_data'), clues(inputs=['可选参数（--json）', 'optional --json']))
        self.assertIn(('input_kind', 'structured_data'), clues(inputs=['可选：manifest.json']))
        task = {'goal': '', 'applicability': '', 'inputs': ['可选的 Python 环境'],
                'outputs': json.dumps(['可选报告', '项目计划或清单', '结果工作簿 .xlsx'])}
        roles = {(dimension, value): role for dimension, value, _field, _quote, role in task_evidence(task)}
        self.assertEqual(roles['output_kind', 'report'], 'optional')
        self.assertEqual(roles['output_kind', 'decision_or_plan'], 'alternative')
        self.assertEqual(roles['tools', 'python'], 'optional')
        self.assertIsNone(roles['output_kind', 'spreadsheet'])

    def test_component_authoring_and_design_references_are_distinct(self):
        found = clues('在 Figma 中构建新的按钮组件及其全部变体')
        self.assertIn(('task_action', 'structure_design'), found)
        self.assertIn(('tools', 'figma'), found)
        self.assertIn(('task_action', 'structure_design'), clues('Create reusable components in Figma'))
        self.assertNotIn(('task_action', 'structure_design'),
                         clues('将指定的 Figma 设计转成符合项目设计系统约定的界面'))
        self.assertNotIn(('task_action', 'structure_design'),
                         clues(steps=['调用工具获取结构化设计数据（布局和尺寸）', '遇到设计与设计系统令牌冲突时']))

    def test_verifying_citations_and_delivering_review_matrices(self):
        found = clues('核查英国判例或法条引用，并按分级结论报告结果', outputs=['逐项核查报告'])
        self.assertIn(('task_action', 'verify_source_support'), found)
        self.assertIn(('output_kind', 'report'), found)
        self.assertNotIn(('task_action', 'verify_source_support'), clues('核查引用格式'))
        self.assertNotIn(('task_action', 'verify_source_support'), clues('核对庭审记录，进行可追溯的核验、引用与自检'))
        found = clues('形成可操作的审查或决定矩阵及后续行动方案', outputs=['审查/决策矩阵：规范与证据'])
        self.assertIn(('task_action', 'document_findings'), found)
        self.assertIn(('output_kind', 'assessment_matrix'), found)
        self.assertNotIn(('output_kind', 'assessment_matrix'), clues(outputs=['作为后续审查/决策矩阵的基础']))

    def test_combining_sources_requires_a_shared_task(self):
        with sqlite3.connect(':memory:') as index:
            index.row_factory = sqlite3.Row
            index.execute('CREATE TABLE evidence (skill, task_position, dimension, value_id)')
            index.executemany('INSERT INTO evidence VALUES (?, ?, ?, ?)', [
                ('same', 1, 'task_action', 'test'), ('same', 1, 'tools', 'playwright'),
                ('same', 0, 'kind', 'execution_workflow'),
                ('cross', 1, 'task_action', 'test'), ('cross', 2, 'tools', 'playwright'),
                ('mixed', 2, 'task_action', 'test'),
                ('rejected', 1, 'task_action', 'test'), ('rejected', 1, 'tools', 'playwright'),
                ('rejected', 2, 'tools', 'playwright'),
            ])
            annotations = [{'record_id': 'mixed', 'facts': [{
                'dimension': 'tools', 'value_id': 'playwright', 'accepted': True, 'review_decision': 'accept',
                'scope': {'level': 'task', 'task_position': 2},
            }]}, {'record_id': 'rejected', 'facts': [{
                'dimension': 'tools', 'value_id': 'playwright', 'review_decision': 'reject',
                'scope': {'level': 'task', 'task_position': 1},
            }]}]
            filters = [('task_action', 'test'), ('tools', 'playwright')]
            self.assertEqual(match_evidence(index, annotations, filters, True), {'same': 1, 'mixed': 2})
            self.assertEqual(match_evidence(index, annotations, filters, False),
                             {'same': 1, 'cross': 1, 'mixed': 2, 'rejected': 1})
            self.assertEqual(match_evidence(index, annotations, [('kind', 'execution_workflow')], True), {'same': None})
            self.assertEqual(match_evidence(index, annotations, [('kind', 'execution_workflow'), filters[0]], True), {'same': 1})

    def test_multilingual_actions_keep_literal_goal_and_task_scope(self):
        found = clues('根据已收集的材料，核对上诉期限，起草上诉状。')
        self.assertEqual(found['task_action', 'deadlines'], ('goal', '核对上诉期限'))
        self.assertEqual(found['task_action', 'draft_legal'], ('goal', '起草上诉状'))
        self.assertIn(('task_action', 'draft_legal'), clues('Eine Klageschrift nach Vorgaben verfassen.'))
        self.assertIn(('task_action', 'financial_calculation'), clues('Compute taxable income and applicable deductions.'))
        self.assertNotIn(('task_action', 'deadlines'), clues('无需核对上诉期限。'))
        self.assertNotIn(('task_action', 'draft_legal'), clues('例如，结果可以是一份上诉状。'))
        self.assertNotIn(('task_action', 'draft_legal'), clues('准备合同终止时的离职清单'))
        self.assertNotIn(('task_action', 'diagnose_fix'), clues('覆盖争议解决以及平台特定问题'))
        self.assertNotIn(('task_action', 'bookkeeping'), clues('从输入的银行对账单计算税表关键行次'))
        self.assertNotIn(('task_action', 'invoke_api'), clues('在调用 workflow API 方法前了解可用资源'))
        self.assertIn(('task_action', 'convert_formats'), clues('在指定输入和输出路径之间转换图像格式'))
        self.assertNotIn(('task_action', 'author_skill'), clues('更新所有 Agent Skill 安装'))
        self.assertNotIn(('task_action', 'author_skill'), clues('用 update 保持 CLI 与所有 coding-agent skill 安装为最新'))
        self.assertNotIn(('task_action', 'compare_materials'), clues('并收集核对所需材料与证据'))
        self.assertEqual(clues('处理收到的新请求', steps=['查找适用判例。'])['task_action', 'legal_research'],
                         ('steps', '查找适用判例'))

    def test_material_kind_has_a_record_level_quote(self):
        self.assertEqual(material_kind({'record_title': 'Kenya Tax Overview', 'tasks': []}),
                         ('reference_guide', 'title', 'Kenya Tax Overview'))
        self.assertEqual(material_kind({'record_title': '项目测试', 'summary': '避免使用 deprecated API。',
                                        'tasks': [{'steps': ['编写最小用例', '执行用例并检查结果']}]}),
                         ('execution_workflow', 'steps', '编写最小用例'))
        self.assertEqual(material_kind({'record_title': '配置隐私档案', 'summary': '发现 [PLACEHOLDER] 后收集信息。',
                                        'tasks': [{'steps': ['访谈用户', '填写档案']}]}),
                         ('execution_workflow', 'steps', '访谈用户'))
        self.assertIsNone(material_kind({'record_title': '广告建议', 'summary': 'It does not provide direct TikTok API integration.',
                                         'tasks': []}))
        self.assertIsNone(material_kind({'record_title': 'Foo', 'tasks': [{'steps': ['单一的任务说明']}]}))

    def test_an_index_is_bound_to_one_catalogue_version(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            catalogue, index = root / 'catalog.sqlite3', root / FILENAME
            record_id = 'f' * 32
            with sqlite3.connect(catalogue) as con:
                con.executescript(SCHEMA)
                con.execute('INSERT INTO meta VALUES (?, ?)', ('as_of', json.dumps('current')))
                con.execute('INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (record_id, '条目', '', 'code', 'catalogue', '', 'unreviewed', '', 'owner/repo', '', 1, '', ''))
                con.execute('INSERT INTO catalog_tasks(skill,position,goal,applicability,outputs,tags) VALUES (?,?,?,?,?,?)',
                            (record_id, 1, '使用 Playwright 编写测试用例', '', '["核查报告"]', '{}'))
            result = build_index(catalogue, index)
            self.assertEqual(result['tagged'], 1)
            self.assertEqual(result['input_source_errors'], 1)
            with connect_readonly(catalogue) as con, open_index(con, index) as evidence:
                self.assertIsNotNone(evidence)
                self.assertEqual(evidence.execute('SELECT COUNT(*) FROM evidence').fetchone()[0], 3)
            with sqlite3.connect(catalogue) as con:
                con.execute('UPDATE meta SET value = ?', (json.dumps('next'),))
            with connect_readonly(catalogue) as con, open_index(con, index) as missing:
                self.assertIsNone(missing)
