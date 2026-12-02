import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from build import SCHEMA
from enrichment import connect_readonly
from tag_evidence import FILENAME, build_index, match_evidence, open_index, task_evidence


def clues(goal='', when='', inputs=(), outputs=()):
    task = {'goal': goal, 'applicability': when, 'inputs': inputs, 'outputs': json.dumps(outputs, ensure_ascii=False)}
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

    def test_combining_sources_requires_a_shared_task(self):
        with sqlite3.connect(':memory:') as index:
            index.row_factory = sqlite3.Row
            index.execute('CREATE TABLE evidence (skill, task_position, dimension, value_id)')
            index.executemany('INSERT INTO evidence VALUES (?, ?, ?, ?)', [
                ('same', 1, 'task_action', 'test'), ('same', 1, 'tools', 'playwright'),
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
