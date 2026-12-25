"""Evaluate Isolation Forest on the labelled synthetic anomaly dataset.

Usage:
    python -m evaluation.evaluate_isolation_forest

Writes:
    evaluation/synthetic_anomaly_dataset.csv  (labelled dataset)
    evaluation/results.json                   (metrics)
    evaluation/RESULTS.md                     (human-readable report)
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.evaluation import evaluate_isolation_forest, make_synthetic_dataset

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    dataset = make_synthetic_dataset()
    dataset.to_csv(os.path.join(HERE, "synthetic_anomaly_dataset.csv"), index=False)

    results = evaluate_isolation_forest(dataset)
    with open(os.path.join(HERE, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)

    cm = results["confusion_matrix"]
    report = f"""# Isolation Forest Evaluation Results

Labelled synthetic dataset: {results['dataset']['total_records']} records
({results['dataset']['normal_records']} normal, {results['dataset']['anomaly_records']} injected anomalies),
features: {', '.join(results['dataset']['features'])}.
Stratified 70/30 train/test split (test = {results['split']['test_records']} records),
Isolation Forest contamination = {results['model']['contamination']}, seed = {results['dataset']['seed']}.

| Metric | Value |
| --- | --- |
| Precision | {results['precision']:.4f} |
| Recall | {results['recall']:.4f} |
| F1-score | {results['f1_score']:.4f} |

Confusion matrix on the test split:

|  | Predicted normal | Predicted anomaly |
| --- | --- | --- |
| Actually normal | {cm['true_negatives']} (TN) | {cm['false_positives']} (FP) |
| Actually anomaly | {cm['false_negatives']} (FN) | {cm['true_positives']} (TP) |

See `docs/AI_ML_EVALUATION.md` for method and limitations.
"""
    with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8") as fh:
        fh.write(report)

    print(report)


if __name__ == "__main__":
    main()
