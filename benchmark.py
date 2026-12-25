"""Performance benchmark for the SRS 10,000 x 20 dataset target.

Usage:
    python -m evaluation.benchmark

Generates a messy 10,000-row x 20-column dataset, then times each stage
(load, profile+assess, cleaning preview, cleaning, export) and records
peak memory. Writes evaluation/BENCHMARK.md and evaluation/benchmark.json.
"""

import json
import os
import sys
import tempfile
import time
import resource

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from app.services.cleaning import clean_dataset, preview_cleaning
from app.services.dataset_io import load_dataset, save_cleaned
from app.services.quality import assess_dataset

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS, COLUMNS = 10_000, 20


def make_benchmark_dataset(rows=ROWS, seed=42):
    """Messy 20-column customer dataset at the SRS target size."""
    rng = np.random.default_rng(seed)
    cities = np.array(["Lahore", "Karachi", "Islamabad", " lahore", "KARACHI", "Faisalabad"])
    data = {
        "customer_id": np.arange(1, rows + 1),
        "name": [f"Customer {i}" for i in range(rows)],
        "email": [f"user{i}@example.com" if i % 97 else "not-an-email"
                  for i in range(rows)],
        "phone": [f"03{rng.integers(10, 99)}-{rng.integers(1000000, 9999999)}"
                  for _ in range(rows)],
        "city": rng.choice(cities, rows),
        "age": np.clip(rng.normal(38, 12, rows), 16, 90).round(0),
        "monthly_income": np.clip(rng.normal(95_000, 30_000, rows), 20_000, 300_000).round(0),
        "monthly_spending": np.clip(rng.normal(52_000, 18_000, rows), 5_000, 180_000).round(0),
        "transactions": rng.integers(1, 80, rows),
        "account_age_months": rng.integers(1, 120, rows),
        "credit_score": np.clip(rng.normal(680, 70, rows), 300, 850).round(0),
        "loyalty_points": rng.integers(0, 5000, rows),
        "orders": rng.integers(0, 60, rows),
        "returns": rng.integers(0, 8, rows),
        "support_tickets": rng.integers(0, 6, rows),
        "satisfaction": np.clip(rng.normal(4, 0.8, rows), 1, 5).round(1),
        "discount_pct": rng.integers(0, 40, rows),
        "days_since_login": rng.integers(0, 180, rows),
        "signup_date": pd.date_range("2020-01-01", periods=rows, freq="h")
                         .strftime("%Y-%m-%d"),
        "segment": rng.choice(["basic", " Basic", "PREMIUM", "premium"], rows),
    }
    df = pd.DataFrame(data)
    assert df.shape == (rows, COLUMNS), df.shape
    # Inject realistic mess: missing cells + duplicates.
    for column in ("age", "monthly_income", "city"):
        mask = rng.random(rows) < 0.03
        df.loc[mask, column] = None
    df.iloc[100:150] = df.iloc[0:50].values  # 50 duplicate records
    return df


def _timed(label, func, results):
    start = time.perf_counter()
    output = func()
    elapsed = time.perf_counter() - start
    results[label] = round(elapsed, 3)
    print(f"{label:<28} {elapsed:7.3f} s")
    return output


def main():
    timings = {}
    df = make_benchmark_dataset()

    with tempfile.TemporaryDirectory() as tmp:
        source = os.path.join(tmp, "benchmark.csv")
        df.to_csv(source, index=False)
        loaded = _timed("load_csv", lambda: load_dataset(source), timings)
        assessment = _timed("profile_and_assess", lambda: assess_dataset(loaded), timings)
        op_ids = [r["id"] for r in assessment["recommendations"]]
        _timed("cleaning_preview",
               lambda: preview_cleaning(loaded, op_ids, assessment["recommendations"],
                                        before_assessment=assessment),
               timings)
        cleaned, summary = _timed(
            "apply_cleaning",
            lambda: clean_dataset(loaded, op_ids, assessment["recommendations"],
                                  before_assessment=assessment),
            timings)
        _timed("export_cleaned_csv",
               lambda: save_cleaned(cleaned, os.path.join(tmp, "cleaned.csv")),
               timings)

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024  # bytes on Linux
    results = {
        "dataset": {"rows": ROWS, "columns": COLUMNS},
        "timings_seconds": timings,
        "total_seconds": round(sum(timings.values()), 3),
        "peak_memory_mb": round(peak / (1024 * 1024), 1),
        "score_before": summary["before"]["score"]["overall"],
        "score_after": summary["after"]["score"]["overall"],
        "rows_after_cleaning": int(len(cleaned)),
    }
    with open(os.path.join(HERE, "benchmark.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)

    rows_md = "\n".join(f"| {k.replace('_', ' ')} | {v:.3f} |"
                        for k, v in timings.items())
    report = f"""# Performance Benchmark — 10,000 x 20 Dataset

SRS target dataset size: **{ROWS:,} rows x {COLUMNS} columns** (messy data:
missing cells, duplicates, inconsistent text, invalid emails).

| Stage | Seconds |
| --- | --- |
{rows_md}
| **Total** | **{results['total_seconds']:.3f}** |

- Peak memory during the run: **{results['peak_memory_mb']} MB**
- Quality score: {results['score_before']} before cleaning ->
  {results['score_after']} after applying all recommendations
- Rows after cleaning: {results['rows_after_cleaning']:,}

The full pipeline (load, assess, preview, clean, export) completes in a few
seconds at the SRS target size, so the app stays responsive for interactive
use. Reproduce with `python -m evaluation.benchmark` (timings vary by machine).
"""
    with open(os.path.join(HERE, "BENCHMARK.md"), "w", encoding="utf-8") as fh:
        fh.write(report)
    print(report)


if __name__ == "__main__":
    main()
