"""Edge-case tests (Priority 4): Excel, large/malformed files, cleaning
edge cases, anomaly review and cleaning preview."""

import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pandas as pd

from app import create_app
from app.services.cleaning import preview_cleaning, remove_approved_rows
from app.services.quality import assess_dataset


def anomaly_frame():
    """40 normal records + 2 extreme ones Isolation Forest should flag."""
    rows = [{"age": 30 + (i % 10), "income": 80_000 + i * 500,
             "spending": 40_000 + i * 250} for i in range(40)]
    rows.append({"age": 25, "income": 5_000_000, "spending": 4_000_000})
    rows.append({"age": 90, "income": 9_000_000, "spending": 8_000_000})
    return pd.DataFrame(rows)


class ApiEdgeCaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
            "DATABASE": os.path.join(self.tmp.name, "test.db"),
            "UPLOAD_FOLDER": os.path.join(self.tmp.name, "uploads"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, filename, payload):
        return self.client.post(
            "/api/datasets",
            data={"file": (io.BytesIO(payload), filename)},
            content_type="multipart/form-data")

    # --- Excel ------------------------------------------------------------
    def test_excel_upload_assess_and_download(self):
        buffer = io.BytesIO()
        pd.DataFrame({"name": ["Ali", "Sara", "Ali"],
                      "age": [30, None, 30]}).to_excel(buffer, index=False)
        response = self.upload("people.xlsx", buffer.getvalue())
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertEqual(data["summary"]["rows"], 3)
        dataset_id = data["dataset"]["id"]
        op_ids = [r["id"] for r in data["recommendations"]]
        cleaned = self.client.post(f"/api/datasets/{dataset_id}/clean",
                                   json={"operation_ids": op_ids})
        self.assertEqual(cleaned.status_code, 200)
        download = self.client.get(
            f"/api/datasets/{dataset_id}/download/cleaned.xlsx")
        self.assertEqual(download.status_code, 200)
        self.assertGreater(len(download.data), 0)

    # --- Large / malformed files ------------------------------------------
    def test_oversized_file_is_rejected(self):
        payload = b"name,age\n" + b"Ali,30\n" * 2_000_000  # > 10 MB
        response = self.upload("huge.csv", payload)
        self.assertEqual(response.status_code, 413)
        self.assertIn("10 MB", response.get_json()["error"])

    def test_malformed_and_unsupported_files_are_rejected(self):
        cases = [
            ("data.txt", b"name,age\nAli,30\n"),          # unsupported type
            ("data.xlsx", b"this is not a real excel file"),  # corrupt Excel
            ("data.csv", b""),                            # empty file
            ("data.csv", b"only_one_column\n"),           # header only, no rows
        ]
        for filename, payload in cases:
            with self.subTest(filename=filename, payload=payload[:20]):
                response = self.upload(filename, payload)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.get_json()["error"])

    def test_ragged_csv_does_not_crash(self):
        response = self.upload("ragged.csv",
                               b"name,age,city\nAli,30\nSara,25,Lahore,extra\n")
        self.assertIn(response.status_code, (201, 400))  # handled, never 500

    # --- Anomaly review (Priority 3) ---------------------------------------
    def test_anomalies_flagged_for_review_and_never_auto_removed(self):
        buffer = io.BytesIO()
        anomaly_frame().to_csv(buffer, index=False)
        response = self.upload("anomalies.csv", buffer.getvalue())
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        review = data["anomaly_review"]
        self.assertGreaterEqual(review["count"], 1)
        self.assertTrue(review["records"])
        self.assertIn("never removed automatically", review["policy"])
        # Nothing was removed by assessment or by cleaning recommendations.
        self.assertEqual(data["summary"]["rows"], 42)
        dataset_id = data["dataset"]["id"]

        # Empty approval removes nothing.
        empty = self.client.post(f"/api/datasets/{dataset_id}/anomalies/remove",
                                 json={"row_indices": []})
        self.assertEqual(empty.status_code, 400)

        # Unflagged rows cannot be removed through this endpoint.
        flagged = {r["row_index"] for r in review["records"]}
        unflagged = next(i for i in range(42) if i not in flagged)
        rejected = self.client.post(
            f"/api/datasets/{dataset_id}/anomalies/remove",
            json={"row_indices": [unflagged]})
        self.assertEqual(rejected.status_code, 400)

        # Approving exactly one flagged record removes only that one.
        approved = review["records"][0]["row_index"]
        removed = self.client.post(
            f"/api/datasets/{dataset_id}/anomalies/remove",
            json={"row_indices": [approved]})
        self.assertEqual(removed.status_code, 200)
        result = removed.get_json()["anomaly_removal"]
        self.assertEqual(result["rows_removed"], 1)
        self.assertEqual(result["after"]["summary"]["rows"], 41)

    # --- Cleaning preview (Priority 5) -------------------------------------
    def test_cleaning_preview_does_not_modify_dataset(self):
        sample = self.client.post("/api/datasets/sample").get_json()
        dataset_id = sample["dataset"]["id"]
        op_ids = [r["id"] for r in sample["recommendations"]]
        response = self.client.post(
            f"/api/datasets/{dataset_id}/clean/preview",
            json={"operation_ids": op_ids})
        self.assertEqual(response.status_code, 200)
        preview = response.get_json()["preview"]
        self.assertTrue(preview["preview_only"])
        self.assertGreater(preview["score_after"], preview["score_before"])
        # Preview must not create a cleaned file / downloads stay unavailable.
        download = self.client.get(
            f"/api/datasets/{dataset_id}/download/cleaned.csv")
        self.assertEqual(download.status_code, 409)  # cleaned file not created yet


class CleaningEdgeCaseTests(unittest.TestCase):
    def test_single_row_and_constant_column(self):
        df = pd.DataFrame({"age": [30], "city": ["Lahore"]})
        result = assess_dataset(df)
        self.assertEqual(result["summary"]["rows"], 1)
        self.assertGreaterEqual(result["score"]["overall"], 0)

    def test_all_missing_column(self):
        df = pd.DataFrame({"age": [None, None, None], "name": ["A", "B", "C"]})
        result = assess_dataset(df)
        self.assertEqual(result["summary"]["missing_cells"], 3)

    def test_all_rows_duplicated(self):
        df = pd.DataFrame({"name": ["Ali"] * 5, "age": [30] * 5})
        result = assess_dataset(df)
        self.assertEqual(result["summary"]["duplicate_rows"], 4)

    def test_remove_approved_rows_validates_indices(self):
        df = anomaly_frame()
        with self.assertRaises(ValueError):
            remove_approved_rows(df, [])
        with self.assertRaises(ValueError):
            remove_approved_rows(df, [999])
        with self.assertRaises(ValueError):
            remove_approved_rows(df, ["1"])
        cleaned, summary = remove_approved_rows(df, [41])
        self.assertEqual(len(cleaned), 41)
        self.assertEqual(summary["removed_row_indices"], [41])
        self.assertEqual(len(df), 42)  # original untouched

    def test_preview_is_dry_run(self):
        df = pd.DataFrame({"name": [" ali ", "SARA"], "age": [30, None]})
        assessment = assess_dataset(df)
        op_ids = [r["id"] for r in assessment["recommendations"]]
        preview = preview_cleaning(df, op_ids, assessment["recommendations"])
        self.assertTrue(preview["preview_only"])
        self.assertEqual(df["name"].iloc[0], " ali ")  # unchanged


if __name__ == "__main__":
    unittest.main()


class DashboardStatsTests(unittest.TestCase):
    """KPI cards must come from actual stored analysis, never placeholders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({
            "TESTING": True, "WTF_CSRF_ENABLED": False, "SECRET_KEY": "test",
            "DATABASE": os.path.join(self.tmp.name, "test.db"),
            "UPLOAD_FOLDER": os.path.join(self.tmp.name, "uploads"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_stats_start_at_zero_and_reflect_real_analysis(self):
        empty = self.client.get("/api/stats").get_json()["stats"]
        self.assertEqual(empty, {"datasets_checked": 0, "rows_processed": 0,
                                 "issues_found": 0, "fixes_applied": 0})
        sample = self.client.post("/api/datasets/sample").get_json()
        stats = self.client.get("/api/stats").get_json()["stats"]
        self.assertEqual(stats["datasets_checked"], 1)
        self.assertEqual(stats["rows_processed"], sample["summary"]["rows"])
        self.assertEqual(stats["issues_found"],
                         sum(sample["issue_counts"].values()))
        self.assertEqual(stats["fixes_applied"], 0)
        op_ids = [r["id"] for r in sample["recommendations"]]
        self.client.post(f"/api/datasets/{sample['dataset']['id']}/clean",
                         json={"operation_ids": op_ids})
        stats = self.client.get("/api/stats").get_json()["stats"]
        self.assertEqual(stats["fixes_applied"], len(op_ids))

    def test_dashboard_markup_present(self):
        page = self.client.get("/").get_data(as_text=True)
        for marker in ("sidebar", "Datasets Checked", "Rows Processed",
                       "Issues Found", "Fixes Applied", "Data Quality Score",
                       "Issues Resolved", "uploadProgress", "previewSearch",
                       "confirmDialog", "toastArea", "Anomaly Review",
                       "Reports", "Maximum file size"):
            self.assertIn(marker, page)
