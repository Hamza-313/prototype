"""Unit tests for assessment, scoring and cleaning (run: python -m unittest)."""

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.cleaning import clean_dataset
from app.services.quality import assess_dataset


def messy_df():
    return pd.DataFrame({
        "name": ["Ali", "Sara", "Ali", "Bilal", None],
        "email": ["ali@example.com", "sara@example", "ali@example.com",
                  "bilal@example.com", "noor@example.com"],
        "city": ["Lahore", " lahore", "Lahore", "Karachi", "KARACHI"],
        "age": [28, 34, 28, "forty", 25],
        "income": [80000, 90000, 80000, 70000, 5000000],
    })


class AssessmentTests(unittest.TestCase):
    def test_detects_core_issues(self):
        result = assess_dataset(messy_df())
        types = {issue["type"] for issue in result["issues"]}
        self.assertIn("missing", types)
        self.assertIn("duplicate", types)
        self.assertIn("invalid_format", types)
        self.assertIn("inconsistent", types)
        self.assertEqual(result["summary"]["duplicate_rows"], 1)

    def test_score_is_weighted_and_in_range(self):
        result = assess_dataset(messy_df())
        score = result["score"]
        self.assertGreaterEqual(score["overall"], 0)
        self.assertLessEqual(score["overall"], 100)
        expected = sum(score["dimensions"][k] * score["weights"][k] for k in score["weights"])
        self.assertAlmostEqual(score["overall"], round(expected, 2), places=1)
        self.assertEqual(set(score["dimensions"]),
                         {"completeness", "validity", "consistency", "uniqueness"})

    def test_clean_dataset_scores_high(self):
        df = pd.DataFrame({"city": ["Lahore", "Karachi"], "age": [30, 40]})
        result = assess_dataset(df)
        self.assertEqual(result["score"]["overall"], 100.0)
        self.assertEqual(result["recommendations"], [])


class CleaningTests(unittest.TestCase):
    def test_cleaning_fixes_issues_and_preserves_original(self):
        df = messy_df()
        original = df.copy(deep=True)
        assessment = assess_dataset(df)
        all_ids = [r["id"] for r in assessment["recommendations"]]
        cleaned, summary = clean_dataset(df, all_ids, assessment["recommendations"])

        pd.testing.assert_frame_equal(df, original)  # FR-34
        self.assertEqual(int(cleaned.duplicated().sum()), 0)
        self.assertEqual(int(cleaned.isna().sum().sum()), 0)
        self.assertGreater(summary["after"]["score"]["overall"],
                           summary["before"]["score"]["overall"])
        self.assertTrue(summary["operations_applied"])

    def test_only_selected_operations_run(self):
        df = messy_df()
        assessment = assess_dataset(df)
        cleaned, summary = clean_dataset(df, ["remove_duplicates"],
                                         assessment["recommendations"])
        self.assertEqual(len(summary["operations_applied"]), 1)
        self.assertEqual(len(cleaned), len(df) - 1)


if __name__ == "__main__":
    unittest.main()
