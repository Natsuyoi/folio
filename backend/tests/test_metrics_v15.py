import importlib.util
import json
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('benchmark_v15', ROOT / 'scripts/benchmark_v15.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class MetricsV15Tests(unittest.TestCase):
    def test_binary_metrics_multigold_and_duplicates(self):
        result = bench.ranking_metrics(['a', 'b'], ['x', 'a', 'a', 'b'])
        self.assertEqual(result['hit'], 1)
        self.assertEqual(result['recall'], 1)
        self.assertEqual(result['mrr'], .5)
        expected = (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
        self.assertAlmostEqual(result['ndcg'], expected)
        self.assertEqual(bench.ranking_metrics(['a'], ['x'])['hit'], 0)
        with self.assertRaises(ValueError):
            bench.ranking_metrics([], [])

    def test_refusal_and_source_denominators(self):
        rows = [dict(gold=['a'], hits=[], source_checks=[], elapsed_ms=1),
                dict(gold=[], hits=['b'], source_checks=[True], elapsed_ms=2),
                dict(gold=[], hits=[], source_checks=[], elapsed_ms=3)]
        summary = bench.summarize(rows)
        self.assertEqual(summary['unanswerable_empty_rate'], .5)
        self.assertEqual(summary['answerable_empty_rate'], 1)
        self.assertEqual(summary['source_exact_substring_rate'], 1)
        self.assertIsNone(summary['ttft_ms'])
        self.assertIsNone(bench.summarize(rows[:1])['source_exact_substring_rate'])

    def test_fixtures_and_known_annotations(self):
        for split in ('dev', 'test'):
            data = json.loads((ROOT / f'backend/tests/fixtures/rag_v15_{split}.json').read_text(encoding='utf-8'))
            chunks = bench.validate(data, split)
            self.assertEqual(len(chunks), 28)
            self.assertEqual(len(data['questions']), 60)
            self.assertEqual(sum(not q['gold'] for q in data['questions']), 12)
        self.assertEqual(data['questions'][43]['gold'], ['test-d13:c1', 'test-d13:c2', 'test-d01:c2'])
