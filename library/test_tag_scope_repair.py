import json
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
import unittest
from unittest.mock import patch

from enrichment import Store, fact, manifest_digest, map_record, run_enrichment, search_annotations, source_digest
from tag_scope_repair import load_plan, merge_review, prepare, publish, published, read, write


class Reviewer:
    def __init__(self, session_id='fresh-review'):
        self.session_id = session_id

    def request(self, prompt, title, attempt, timeout=None):
        self.timeout = timeout
        self.payload = json.loads(prompt[prompt.index('{"source_scope"'):])
        decisions = [{'fact_id': item['fact_id'], 'decision': 'accept'} for item in self.payload['candidates']]
        return {'text': json.dumps({'axes': {'source_fidelity': 'limited'}, 'fact_decisions': decisions}),
                'session_id': self.session_id, 'usage': {'cost_status': 'zero'}, 'events': [], 'exit_code': 0}


class ScopeRepairTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / 'scope'
        self.store = Store(self.root / 'published')
        self.record_id = 'a' * 32
        self.skill = {'id': self.record_id, 'category': 'code', 'topic': 'test', 'summary': '工具参考。',
                      'tasks': [{'id': 101, 'position': 1, 'goal': '生成 PNG 图片。'},
                                {'id': 102, 'position': 2, 'goal': '读取 PDF 文档。'}]}
        source_hash = source_digest(self.skill)
        self.old = map_record(self.skill, [], source_hash=source_hash)
        image = fact(self.record_id, {'level': 'skill'}, 'output_kind', 'image', 'required', 'direct_explicit',
                     '生成 PNG 图片。', 'model_quote', source_hash, 'model_generation')
        doc = fact(self.record_id, {'level': 'task', 'task_position': 2, 'task_id': 102},
                   'input_kind', 'document', 'required', 'direct_explicit', '读取 PDF 文档。', 'model_quote', source_hash, 'model_generation')
        same_task = fact(self.record_id, {'level': 'task', 'task_position': 1, 'task_id': 101},
                         'kind', 'execution_workflow', 'required', 'direct_explicit', '生成 PNG 图片。', 'model_quote', source_hash, 'model_generation')
        for item in (image, doc, same_task):
            item.update(accepted=True, candidate=False, review_decision='accept', program_evidence=True)
        self.old['facts'] = [image, doc, same_task]
        self.old['fingerprint'] = 'independently-reviewed-before'
        origin = self.root / 'original'
        attempt = origin / 'attempts' / self.record_id / 'generate'
        attempt.mkdir(parents=True)
        (attempt / 'prompt.txt').write_text('Historical context.', encoding='utf-8')
        (origin / 'ledger').mkdir()
        (origin / 'ledger/model_runs.jsonl').write_text(''.join(json.dumps({
            'record_id': self.record_id, 'phase': phase, 'session_id': sid, 'fee_proven': True,
        }) + '\n' for phase, sid in (('generated', 'historical-generation'), ('reviewed', 'historical-review'))),
            encoding='utf-8')
        self.old['quality'].update(grade='D1', model_review='completed', published_from=str(origin))
        write(origin / 'batch-state.json', {'completed': {self.record_id: {
            'phase': 'reviewed', 'session_id': 'historical-review', 'source_hash': source_hash, 'annotation': self.old,
        }}})
        self.before = self.store.apply([self.old], 'before')['snapshot']
        rows = [{'id': self.record_id, 'source_hash': source_hash}]
        self.manifest = {'ids': [self.record_id], 'records': rows, 'sha256': manifest_digest([self.record_id], rows)}
        self.assertEqual(prepare([self.skill], self.manifest, self.store, self.out)['candidates'], 1)
        self.plan = load_plan(self.out, self.manifest)

    def review(self, client):
        with patch('enrichment.global_writer_lock', side_effect=TemporaryFile):
            return run_enrichment(client, self.out, [self.skill], manifest=self.manifest,
                                  phase='review', scope_repairs=self.plan['records'], workers=1)

    def test_independent_review_repairs_only_target_and_preserves_rollback(self):
        fake = Reviewer()
        self.assertTrue(self.review(fake)['fee_proven_all'])
        self.assertGreater(fake.timeout, 1)
        self.assertEqual(len(fake.payload['candidates']), 1)
        self.assertEqual(fake.payload['source']['tasks'][0]['position'], 1)
        self.assertEqual(fake.payload['candidates'][0]['scope']['task_position'], 1)
        _, previous = published(self.store)
        with patch('tag_scope_repair.global_writer_lock', side_effect=TemporaryFile):
            preview = publish([self.skill], self.plan, self.store, self.out)
            self.assertEqual(preview['writes'], 0)
            self.assertEqual(self.store.current()['snapshot'], self.before)
            result = publish([self.skill], self.plan, self.store, self.out, apply=True)
            again = publish([self.skill], self.plan, self.store, self.out, apply=True)
        self.assertEqual(len(result['corrected']), 1)
        self.assertEqual(again['writes'], 0)
        self.assertEqual(again['pending'], [])
        _, current = published(self.store)
        self.assertEqual(current[self.record_id]['facts'][1:], previous[self.record_id]['facts'][1:])
        self.assertEqual(current[self.record_id]['quality'], previous[self.record_id]['quality'])
        self.assertEqual(search_annotations(list(previous.values()),
                                            [('output_kind', ['image'], None), ('input_kind', ['document'], None)]),
                         [self.record_id])
        self.assertEqual(search_annotations(list(current.values()),
                                            [('output_kind', ['image'], None), ('input_kind', ['document'], None)]), [])
        self.assertEqual(search_annotations(list(current.values()),
                                            [('output_kind', ['image'], None), ('kind', ['execution_workflow'], None)]),
                         [self.record_id])
        self.assertTrue(self.store.rollback(self.before)['rolled_back'])
        self.assertEqual(published(self.store)[1], previous)

    def test_reused_review_or_concurrent_record_change_cannot_replace_a_fact(self):
        self.review(Reviewer('historical-review'))
        _, old = published(self.store)
        reviewed = read(self.out / 'batch-state.json')['completed'][self.record_id]
        plan = self.plan['records'][self.record_id]
        self.assertEqual(merge_review(old[self.record_id], self.skill, plan, reviewed)[2], 'review_unavailable')
        old[self.record_id]['quality']['new_entry'] = 'concurrent local change'
        self.assertEqual(merge_review(old[self.record_id], self.skill, plan, reviewed)[2], 'published_record_changed')


if __name__ == '__main__':
    unittest.main()
