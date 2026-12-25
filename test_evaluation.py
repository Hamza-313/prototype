"""AI/ML evaluation tests: labelled dataset + precision/recall/F1."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.evaluation import (FEATURES, evaluate_isolation_forest,
                                     make_synthetic_dataset)


class EvaluationTests(unittest.TestCase):
    def test_dataset_is_labelled_and_deterministic(self):
        first = make_synthetic_dataset()
        second = make_synthetic_dataset()
        self.assertEqual(len(first), 1060)
        self.assertEqual(int((first["label"] == 1).sum()), 60)
        self.assertTrue(set(FEATURES).issubset(first.columns))
        self.assertTrue(first.equals(second))

    def test_isolation_forest_metrics(self):
        results = evaluate_isolation_forest()
        self.assertEqual(results["split"]["test_records"], 318)
        cm = results["confusion_matrix"]
        self.assertEqual(sum(cm.values()), 318)
        # Documented results (docs/AI_ML_EVALUATION.md), seed = 42.
        self.assertEqual(results["precision"], 1.0)
        self.assertAlmostEqual(results["recall"], 0.7778, places=3)
        self.assertAlmostEqual(results["f1_score"], 0.875, places=3)


if __name__ == "__main__":
    unittest.main()
