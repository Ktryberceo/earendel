"""Verified-trajectory dataset (training/build_dataset.py): filter, dedupe, split by task."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('build_dataset', ROOT / 'training' / 'build_dataset.py')
dataset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dataset)

TRAIN_TASK = next(t for t in ('hw-cobs-rust', 'ml-kmeans-python', 'sw-line-diff-rust', 'sys-hexdump-rust')
                  if not dataset.heldout(t))
HELDOUT_TASK = next(t for t in ('hw-cobs-rust', 'ml-kmeans-python', 'sw-line-diff-rust', 'sys-hexdump-rust',
                                'u05-python-mlp-circle', 'ml-logreg-rust') if dataset.heldout(t))


def call(name, arguments):
    return {'role': 'assistant', 'content': '', 'thinking': 'plan',
            'tool_calls': [{'id': 'c', 'function': {'name': name, 'arguments': arguments}}]}


def answer(name, body):
    return {'role': 'tool', 'tool_name': name, 'content': json.dumps(body)}


def transcript(extra=()):
    return [{'role': 'system', 'content': 'You are a careful software engineer'},
            {'role': 'user', 'content': '<request>do it</request>'},
            call('write_file', {'path': 'main.rs', 'content': 'fn main(){}'}), answer('write_file', {'ok': True}),
            *extra,
            call('finish', {'summary': 'done'}), answer('finish', {'ok': True, 'verified': True})]


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.evidence = self.tmp / 'output' / 'bench'
        self.results = self.tmp / 'results.jsonl'
        self.results.write_text('')

    def run_dir(self, name, task=TRAIN_TASK, ok=True, verdict='pass', messages=None, source='fn main(){}',
                model='qwen3.8:27b', date='2026-10-25'):
        directory = self.evidence / '2026-10-25' / name
        (directory / 'project').mkdir(parents=True)
        (directory / 'project' / 'main.rs').write_text(source)
        run = {'runner': 'bench/run.py v1', 'loop': 'tool', 'task': task, 'model': model, 'level': 'L3',
               'job': {'ok': ok}, 'verifier': {'verdict': verdict, 'summary': 's'},
               'evidence': f'output/bench/2026-10-25/{name}', 'git': 'abc', 'date': date}
        (directory / 'run.json').write_text(json.dumps(run))
        (directory / 'transcript.json').write_text(json.dumps(messages if messages is not None else transcript()))
        return directory

    def build(self):
        out = self.tmp / 'out'
        manifest = dataset.build(self.evidence, self.results, out)
        records = [json.loads(line) for split in ('train', 'heldout')
                   for line in (out / f'{split}.jsonl').read_text().splitlines()]
        return manifest, records

    def test_verified_run_is_kept_in_the_exact_tool_format(self):
        self.run_dir('a')
        manifest, records = self.build()
        self.assertEqual(manifest['reasons'], {'accepted': 1})
        self.assertEqual(records[0]['messages'], transcript())
        self.assertEqual(records[0]['split'], 'train')
        self.assertTrue((self.tmp / 'out' / 'tools.json').is_file())

    def test_only_delivered_and_verified_runs_enter(self):
        self.run_dir('failed-job', ok=False)
        self.run_dir('verifier-fail', verdict='fail')
        manifest, records = self.build()
        self.assertEqual(records, [])
        self.assertEqual(manifest['reasons'], {'job_not_delivered': 1, 'verifier_not_pass': 1})

    def test_outside_agent_runs_never_enter(self):
        (self.run_dir('bridge') / 'exchange').mkdir()
        self.run_dir('claude', model='claude-opus')
        manifest, _ = self.build()
        self.assertEqual(manifest['reasons'], {'outside_agent': 2})

    def test_audit_line_demotes_a_pass(self):
        self.run_dir('a')
        self.results.write_text(json.dumps({'runner': 'bench/run.py v1', 'evidence': 'output/bench/2026-10-25/a',
                                            'outcome': 'pass'}) + '\n'
                                + json.dumps({'runner': 'audit', 'supersedes': 1, 'outcome': 'fail'}) + '\n')
        manifest, _ = self.build()
        self.assertEqual(manifest['reasons'], {'audited_away': 1})

    def test_malformed_unfinished_elided_and_looping_transcripts_are_refused(self):
        self.run_dir('no-finish', messages=transcript()[:4])
        unanswered = transcript()
        del unanswered[3]
        self.run_dir('unanswered', messages=unanswered)
        self.run_dir('elided', messages=transcript([call('write_file', {'path': 'x', 'content': '[512 bytes elided]'}),
                                                    answer('write_file', {'ok': True})]))
        loops = [step for _ in range(3) for step in (call('read_file', {'path': 'main.rs'}),
                                                    answer('read_file', {'ok': False, 'reason': 'repeated_call'}))]
        self.run_dir('loops', messages=transcript(loops))
        self.run_dir('unknown', messages=transcript([call('teleport', {}), answer('teleport', {'ok': True})]))
        manifest, records = self.build()
        self.assertEqual(records, [])
        self.assertEqual(manifest['reasons'], {'elided_marker': 1, 'malformed': 2, 'repeat_loops': 1,
                                               'unknown_tool': 1})

    def test_same_delivered_sources_keep_the_shortest_trajectory(self):
        self.run_dir('long', messages=transcript([call('list_files', {}), answer('list_files', {'ok': True})]))
        self.run_dir('short')
        manifest, records = self.build()
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]['source']['evidence'].endswith('/short'))
        self.assertEqual(manifest['reasons']['duplicate'], 1)

    def test_runs_from_before_the_tool_loop_rebuild_are_left_out(self):
        self.run_dir('old', date='2026-10-19')
        manifest, records = self.build()
        self.assertEqual(records, [])
        self.assertEqual(manifest['reasons'], {'old_harness': 1})

    def test_split_is_by_task_never_by_run(self):
        self.run_dir('a', task=TRAIN_TASK)
        self.run_dir('b', task=HELDOUT_TASK, source='other')
        self.run_dir('c', task=HELDOUT_TASK, source='third')
        manifest, records = self.build()
        self.assertEqual(manifest['records'], {'train': 1, 'heldout': 2})
        self.assertEqual({r['task'] for r in records if r['split'] == 'heldout'}, {HELDOUT_TASK})
        train = (self.tmp / 'out' / 'train.jsonl').read_text()
        self.assertNotIn(HELDOUT_TASK, train)


spec = importlib.util.spec_from_file_location('to_chat_samples', ROOT / 'training' / 'to_chat_samples.py')
chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chat)


class ChatSamples(unittest.TestCase):
    def record(self):
        steps = [step for i in range(4) for step in (call('read_file', {'path': f'f{i}'}),
                                                     answer('read_file', {'ok': True, 'content': 'x' * 400}))]
        return {'id': 'r', 'task': TRAIN_TASK, 'messages': transcript(steps)}

    def test_one_sample_per_assistant_turn_ending_with_that_turn(self):
        record = self.record()
        rows = list(chat.samples(record, [], 100000))
        turns = [m for m in record['messages'] if m['role'] == 'assistant']
        self.assertEqual(len(rows), len(turns))
        for row, turn in zip(rows, turns):
            last = row['messages'][-1]
            self.assertEqual(last['tool_calls'][0]['function'], turn['tool_calls'][0]['function'])
            self.assertEqual(last['reasoning_content'], 'plan')
            self.assertEqual([m['role'] for m in row['messages'][:2]], ['system', 'user'])

    def test_a_small_window_keeps_whole_exchanges_and_never_cuts_the_learned_turn(self):
        rows = list(chat.samples(self.record(), [], 1500))
        for row in rows:
            self.assertNotEqual(row['messages'][2]['role'], 'tool')
        self.assertLess(len(rows[-1]['messages']), len(self.record()['messages']))
        self.assertEqual(rows[-1]['messages'][-1]['tool_calls'][0]['function']['name'], 'finish')


spec = importlib.util.spec_from_file_location('tinker_sft', ROOT / 'training' / 'tinker_sft.py')
sft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sft)   # no tinker import at module level: the SDK lives only in its own venv


class TinkerConversion(unittest.TestCase):
    def test_tool_results_answer_their_calls_and_reasoning_is_kept(self):
        two = {'role': 'assistant', 'content': '', 'thinking': 'read both',
               'tool_calls': [{'function': {'name': 'read_file', 'arguments': {'path': 'a'}}},
                              {'function': {'name': 'read_file', 'arguments': {'path': 'b'}}}]}
        record = {'messages': transcript([two, answer('read_file', {'ok': True}), answer('read_file', {'ok': True})])}
        system, messages = sft.plain_messages(record)
        self.assertIn('careful software engineer', system)
        self.assertEqual(messages[0]['role'], 'user')
        calls = [c['id'] for m in messages if m['role'] == 'assistant' for c in m.get('tool_calls', [])]
        answered = [m['tool_call_id'] for m in messages if m['role'] == 'tool']
        self.assertEqual(answered, calls)
        self.assertEqual(messages[3]['content'][0], {'type': 'thinking', 'thinking': 'read both'})
        self.assertEqual(json.loads(messages[3]['tool_calls'][1]['arguments']), {'path': 'b'})

    def test_turn_windows_keep_the_request_and_never_start_on_a_tool_result(self):
        _, messages = sft.plain_messages({'messages': transcript(
            [step for i in range(5) for step in (call('read_file', {'path': str(i)}), answer('read_file', {'ok': True}))])})
        count = lambda ms: 10 * len(ms)
        for window, index in sft.windows(messages, count, 45):
            self.assertEqual(window[0]['role'], 'user')
            self.assertNotEqual(window[1]['role'] if len(window) > 2 else 'assistant', 'tool')
            self.assertIs(window[-1], messages[index])


if __name__ == '__main__':
    unittest.main()
