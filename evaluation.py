"""AI/ML evaluation of the Isolation Forest anomaly detector.

Priority 2 improvement: instead of only claiming the ML works, this module
builds a *labelled* synthetic dataset (we know exactly which records are
anomalies), evaluates Isolation Forest on a held-out test split, and reports
precision, recall and F1-score with a confusion matrix.

Run it with:
    python -m evaluation.evaluate_isolation_forest
Results are written to evaluation/results.json and evaluation/RESULTS.md.
See docs/AI_ML_EVALUATION.md for method, results and limitations.
"""

import numpy as np
import pandas as pd

FEATURES = ["age", "monthly_income", "monthly_spending",
            "transactions_per_month", "account_age_months"]


def make_synthetic_dataset(n_normal=1000, n_anomalies=60, seed=42):
    """Labelled synthetic customer data: label 1 = injected anomaly.

    Normal records follow realistic correlated patterns (spending grows
    with income, transactions grow with account age). Anomalies break those
    patterns: extreme incomes, spending far above income, impossible
    transaction counts, or very young accounts with huge activity.
    """
    rng = np.random.default_rng(seed)

    age = np.clip(rng.normal(38, 11, n_normal), 18, 75)
    income = np.clip(rng.normal(95_000, 28_000, n_normal), 25_000, 220_000)
    spending = np.clip(income * rng.normal(0.55, 0.12, n_normal), 5_000, None)
    account_age = np.clip(rng.normal(36, 18, n_normal), 1, 120)
    transactions = np.clip(8 + account_age * 0.35 + rng.normal(0, 6, n_normal), 1, None)

    normal = pd.DataFrame({
        "age": age.round(0),
        "monthly_income": income.round(0),
        "monthly_spending": spending.round(0),
        "transactions_per_month": transactions.round(0),
        "account_age_months": account_age.round(0),
        "label": 0,
    })

    anomaly_rows = []
    for i in range(n_anomalies):
        kind = i % 4
        if kind == 0:      # extreme income outlier
            row = [rng.integers(20, 65), rng.integers(900_000, 2_500_000),
                   rng.integers(20_000, 80_000), rng.integers(5, 40), rng.integers(2, 60)]
        elif kind == 1:    # spending far above income
            inc = rng.integers(30_000, 70_000)
            row = [rng.integers(20, 60), inc, inc * rng.uniform(3.5, 6),
                   rng.integers(10, 50), rng.integers(2, 48)]
        elif kind == 2:    # impossible transaction volume
            row = [rng.integers(20, 60), rng.integers(50_000, 130_000),
                   rng.integers(30_000, 90_000), rng.integers(600, 1500),
                   rng.integers(2, 60)]
        else:              # brand-new account, huge activity
            row = [rng.integers(18, 30), rng.integers(400_000, 900_000),
                   rng.integers(300_000, 700_000), rng.integers(200, 500),
                   rng.integers(1, 3)]
        anomaly_rows.append(row)

    anomalies = pd.DataFrame(anomaly_rows, columns=FEATURES)
    anomalies["label"] = 1

    dataset = pd.concat([normal, anomalies], ignore_index=True)
    return dataset.sample(frac=1, random_state=seed).reset_index(drop=True)


def evaluate_isolation_forest(dataset=None, contamination=0.05, seed=42):
    """Train/test split evaluation; returns a JSON-safe metrics dict."""
    from sklearn.ensemble import IsolationForest
    from sklearn.metrics import (confusion_matrix, f1_score, precision_score,
                                 recall_score)
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import StandardScaler

    if dataset is None:
        dataset = make_synthetic_dataset(seed=seed)

    train, test = train_test_split(
        dataset, test_size=0.3, random_state=seed, stratify=dataset["label"])

    scaler = StandardScaler()
    x_train = scaler.fit_transform(train[FEATURES])
    x_test = scaler.transform(test[FEATURES])

    model = IsolationForest(contamination=contamination, random_state=seed)
    model.fit(x_train)
    # Isolation Forest predicts -1 for anomalies, +1 for normal records.
    predicted = (model.predict(x_test) == -1).astype(int)
    actual = test["label"].to_numpy()

    tn, fp, fn, tp = confusion_matrix(actual, predicted, labels=[0, 1]).ravel()
    return {
        "dataset": {
            "total_records": int(len(dataset)),
            "normal_records": int((dataset["label"] == 0).sum()),
            "anomaly_records": int((dataset["label"] == 1).sum()),
            "features": FEATURES,
            "seed": seed,
        },
        "split": {"train_records": int(len(train)), "test_records": int(len(test))},
        "model": {"algorithm": "Isolation Forest", "contamination": contamination},
        "confusion_matrix": {
            "true_negatives": int(tn), "false_positives": int(fp),
            "false_negatives": int(fn), "true_positives": int(tp),
        },
        "precision": round(float(precision_score(actual, predicted, zero_division=0)), 4),
        "recall": round(float(recall_score(actual, predicted, zero_division=0)), 4),
        "f1_score": round(float(f1_score(actual, predicted, zero_division=0)), 4),
    }
