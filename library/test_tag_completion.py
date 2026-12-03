from contextlib import closing
import json
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tag_completion import (bind_direct_decisions, catalogue_coverage, explicit_draft_reference, explicit_reference, explicit_stub,
                            file_sha256, open_ledger, writer_lock)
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

    def test_descriptive_draft_source_does_not_supersede_a_workflow(self):
        description = b'description: Source-cited draft: tax rates. Unverified; pending local-accountant review.'
        raw = b'---\n' + description + b'\n---\n# Tax rates\nA statement about rates.\n'
        self.assertEqual(explicit_draft_reference(raw), (2, description.decode('utf-8')))
        self.assertIsNone(explicit_draft_reference(raw + b'1. Calculate taxable income.\n'))
        self.assertIsNone(explicit_draft_reference(raw + b'## Filing checklist\nCollect the supporting forms.\n'))
        self.assertIsNone(explicit_draft_reference(b'# Quoted in a guide\n' + description))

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
        row = {'id':'x', 'source':json.dumps({'title':'Draft and file', 'category':'legal', 'record_sha256':'digest'})}
        record = {'tasks':[{'goal':'Before filing, gather the required documents.'},
                           {'goal':'Draft a formal application using the supplied facts.'}]}
        with patch('tag_completion_model.open_source', return_value=record):
            evidence = make_input(row)
        self.assertEqual(evidence['position'], 2)
        self.assertEqual(evidence['quote'], record['tasks'][1]['goal'])

    def test_source_retry_prefers_a_new_task_goal_over_a_prerequisite(self):
        row = {'id':'x', 'source':json.dumps({'title':'Legal drafting', 'category':'legal', 'record_sha256':'digest'}),
               'result':json.dumps({'quote':'Decide whether the entry applies.'})}
        record = {'tasks':[{'goal':'Decide whether the entry applies.',
                            'steps':[{'action':'Ask the client to provide the full brief.'}]},
                           {'goal':'Draft a formal application using the supplied facts.', 'steps':[]}]}
        with patch('tag_completion_model.open_source', return_value=record):
            evidence = make_input(row, revisit=True)
        self.assertEqual((evidence['position'], evidence['field']), (2, 'goal'))
        self.assertEqual(evidence['quote'], record['tasks'][1]['goal'])

    def test_correction_preserves_the_prior_model_review(self):
        with tempfile.TemporaryDirectory() as staging, closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            previous = {'check_call': 72, 'value': 'review_requirements', 'quote': 'Read the brief.'}
            db.execute('CREATE TABLE work(id, source, state, result)')
            db.execute('INSERT INTO work VALUES (?,?,?,?)',
                       ('x', '{"record_sha256":"record","sha256":"entry"}', 'manual_bound', json.dumps(previous)))
            db.commit()
            path = Path(staging) / 'change.json'
            decision = {'id':'x', 'dimension':'task_action', 'value':'structure_design', 'task_position':2,
                        'field':'goal', 'note':'The design is described in the next task.', 'previous_check_call':71}
            with patch('tag_completion.require_catalogue'), patch('tag_completion.status'), \
                    patch('tag_completion.verified_source', return_value=b'# Design'), \
                    patch('tag_completion_model.open_source', return_value={'tasks':[
                        {'goal':'Read the brief.'}, {'goal':'Design a reusable component system.'}]}):
                path.write_text(json.dumps([decision]))
                with self.assertRaisesRegex(ValueError, 'previous model review'):
                    bind_direct_decisions(path, db, path)
                decision['previous_check_call'] = 72
                path.write_text(json.dumps([decision]))
                bind_direct_decisions(path, db, path)
                bind_direct_decisions(path, db, path)
            updated = json.loads(db.execute('SELECT result FROM work').fetchone()[0])
            self.assertEqual(updated['previous_model_review'], previous)
            self.assertEqual(updated['facts'][0][:4], [2, 'task_action', 'structure_design', 'goal'])

    def test_raw_action_requires_the_reviewed_line_and_no_normalized_task(self):
        with tempfile.TemporaryDirectory() as staging, closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.execute('CREATE TABLE work(id, source, state, result)')
            db.execute('INSERT INTO work VALUES (?,?,?,?)',
                       ('x', '{"record_sha256":"record","sha256":"entry"}', 'needs_raw', None))
            db.commit()
            path = Path(staging) / 'decisions.json'
            quote = 'Extract repeated behavior into reusable functions.'
            decision = {'id':'x', 'dimension':'task_action', 'value':'coding_conventions', 'task_position':0,
                        'field':'raw_text', 'line':2, 'quote':quote, 'note':'The original gives a code style rule.'}
            path.write_text(json.dumps([decision]))
            with patch('tag_completion.require_catalogue'), patch('tag_completion.status'), \
                    patch('tag_completion.verified_source', return_value=f'# Style\n{quote}'.encode()), \
                    patch('tag_completion_model.open_source', return_value={'tasks':[{'goal':'Review code'}]}):
                with self.assertRaisesRegex(ValueError, 'Invalid evidence position'):
                    bind_direct_decisions(path, db, path)
            with patch('tag_completion.require_catalogue'), patch('tag_completion.status'), \
                    patch('tag_completion.verified_source', return_value=f'# Style\n{quote}'.encode()), \
                    patch('tag_completion_model.open_source', return_value={'tasks':[]}):
                path.write_text(json.dumps([dict(decision, quote='Use stylistic conventions.')]))
                with self.assertRaisesRegex(ValueError, 'reviewed source quote'):
                    bind_direct_decisions(path, db, path)
                path.write_text(json.dumps([decision]))
                bind_direct_decisions(path, db, path)
            result = json.loads(db.execute('SELECT result FROM work').fetchone()[0])
            self.assertEqual(result['source_scope'], 'pinned_entry_action')
            self.assertEqual(result['facts'], [[0, 'task_action', 'coding_conventions', 'raw_text', quote, None]])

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
