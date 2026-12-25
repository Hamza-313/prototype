# Isolation Forest Evaluation Results

Labelled synthetic dataset: 1060 records
(1000 normal, 60 injected anomalies),
features: age, monthly_income, monthly_spending, transactions_per_month, account_age_months.
Stratified 70/30 train/test split (test = 318 records),
Isolation Forest contamination = 0.05, seed = 42.

| Metric | Value |
| --- | --- |
| Precision | 1.0000 |
| Recall | 0.7778 |
| F1-score | 0.8750 |

Confusion matrix on the test split:

|  | Predicted normal | Predicted anomaly |
| --- | --- | --- |
| Actually normal | 300 (TN) | 0 (FP) |
| Actually anomaly | 4 (FN) | 14 (TP) |

See `docs/AI_ML_EVALUATION.md` for method and limitations.
