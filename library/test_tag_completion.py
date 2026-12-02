from contextlib import closing
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tag_completion import catalogue_coverage, explicit_reference, explicit_stub, file_sha256, open_ledger, writer_lock
from tag_completion_model import generate_prompt, make_input, schema_for
from task_labels import fixture_path


class TagCompletionTests(unittest.TestCase):
    def test_baseline_counts_only_filterable_tags(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.execute('CREATE TABLE evidence(skill, task_position, dimension, value_id)')
            db.executemany('INSERT INTO evidence VALUES (?,?,?,?)', [('fixture', 0, 'kind', 'test_fixture'),
                                                                   ('blocked', 1, 'task_action', 'test')])
            annotations = [{'record_id': 'blocked', 'facts': [
                {'dimension':'task_action', 'value_id':'test', 'review_decision':'reject',
                 'scope': {'level':'task', 'task_position':1}},
            ]}, {'record_id':'reviewed','facts':[
                {'dimension':'tools', 'value_id':'playwright', 'review_decision':'accept', 'accepted':True},
            ]}]
            self.assertEqual(catalogue_coverage(db, annotations), {'fixture':{'kind'}, 'reviewed':{'tools'}})

    def test_fixture_matches_explicit_test_directory(self):
        self.assertTrue(fixture_path('project/tests/fixtures/incomplete/SKILL.md'))
        self.assertTrue(fixture_path('scripts/tests/skill-scan-fixtures/incomplete/SKILL.md'))
        self.assertFalse(fixture_path('guides/fixtures/SKILL.md'))
        self.assertFalse(fixture_path('guides/test-fixtures/SKILL.md'))

    def test_source_stub_requires_a_literal_pointer_or_an_explicit_placeholder(self):
        self.assertEqual(explicit_stub(b'../../../project/skills/run/SKILL.md\n'),
                         (1, '../../../project/skills/run/SKILL.md'))
        self.assertEqual(explicit_stub(b'---\ndescription: Translation in progress\n---\n'),
                         (2, 'description: Translation in progress'))
        self.assertIsNone(explicit_stub(b'---\ndescription: A complete guide to pricing\n---\n'))
        self.assertIsNone(explicit_stub(b'How to configure a project\n1. Prepare a sample\n2. Verify the result\n'))

    def test_reference_with_a_procedure_stays_open(self):
        self.assertEqual(explicit_reference(b'# Tax Overview\n\n## Rates\nA note on rates.\n'), (1, '# Tax Overview'))
        self.assertIsNone(explicit_reference(b'# Tax Overview\n\n## Steps\nFollow the listed inputs.\n'))
        self.assertIsNone(explicit_reference(b'# Tax Overview\n\n1. Calculate taxable income.\n2. File with the relevant authority.\n'))

    def test_model_material_and_task_options_preserve_scope(self):
        inputs = [{'id':'x', 'title':'项目构建', 'category':'code', 'position':1, 'field':'goal', 'quote':'编译已有项目'},
                  {'id':'y', 'title':'参考说明', 'category':'code', 'position':0, 'field':'summary', 'quote':'项目配置参考'}]
        prompt, choices = generate_prompt(inputs)
        self.assertIn('编译已有项目', prompt)
        self.assertIn('build_project', choices[0])
        self.assertNotIn('build_project', choices[1])
        self.assertIn('reference_guide', choices[1])
        self.assertNotIn('reference_guide', choices[0])
        schema = schema_for(inputs, choices)
        self.assertEqual(schema['required'], ['1', '2'])
        self.assertFalse(schema['additionalProperties'])

    def test_model_input_prefers_the_first_substantive_task(self):
        import json

        row = {'id':'x', 'source':json.dumps({'title':'Draft and file', 'category':'legal', 'record_sha256':'digest'})}
        record = {'tasks':[{'goal':'Before filing, gather the required documents.'},
                           {'goal':'Draft a formal application using the supplied facts.'}]}
        with patch('tag_completion_model.open_source', return_value=record):
            evidence = make_input(row)
        self.assertEqual(evidence['position'], 2)
        self.assertEqual(evidence['quote'], record['tasks'][1]['goal'])

    def test_ledger_open_and_lock_keep_existing_work(self):
        with tempfile.TemporaryDirectory() as staging:
            ledger = Path(staging) / 'ledger.sqlite3'
            with self.assertRaises(sqlite3.OperationalError):
                open_ledger(ledger)
            with writer_lock(ledger):
                with self.assertRaises(SystemExit):
                    with writer_lock(ledger):
                        pass
                with closing(open_ledger(ledger, create=True)) as db, db:
                    db.execute('CREATE TABLE settled(id)')
                    db.execute('INSERT INTO settled VALUES (1)')
            initial = file_sha256(ledger)
            with closing(open_ledger(ledger)) as db:
                self.assertEqual(db.execute('SELECT id FROM settled').fetchone()[0], 1)
            self.assertEqual(initial, file_sha256(ledger))


if __name__ == '__main__':
    unittest.main()
