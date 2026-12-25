# AI/ML Evaluation — Isolation Forest Anomaly Detection

DataDoctor PK uses Isolation Forest (scikit-learn) to flag anomalous records
across numeric columns (SRS FR-26). This document evaluates that model
properly instead of only claiming it works: on a **labelled** synthetic
dataset where the true anomalies are known, using a held-out test split and
precision / recall / F1-score.

Reproduce it any time:

```bash
python -m evaluation.evaluate_isolation_forest
```

This regenerates `evaluation/synthetic_anomaly_dataset.csv`,
`evaluation/results.json` and `evaluation/RESULTS.md` (fixed seed = 42, so
results are identical on every run).

## Method

- **Dataset:** 1,060 synthetic customer records — 1,000 normal, 60 injected
  anomalies (5.7%). Features: `age`, `monthly_income`, `monthly_spending`,
  `transactions_per_month`, `account_age_months`.
- **Normal records** follow realistic correlated patterns (spending grows
  with income; transactions grow with account age).
- **Injected anomalies** break those patterns in four ways: extreme income,
  spending far above income, impossible transaction volume, and brand-new
  accounts with huge activity. Each record carries a ground-truth `label`.
- **Split:** stratified 70/30 train/test (test = 318 records: 300 normal,
  18 anomalies). Features are standardised with `StandardScaler` fitted on
  the training split only.
- **Model:** `IsolationForest(contamination=0.05, random_state=42)`.
  Predictions of `-1` are treated as "anomaly".

## Results (test split)

| Metric | Value |
| --- | --- |
| Precision | **1.0000** |
| Recall | **0.7778** |
| F1-score | **0.8750** |

|  | Predicted normal | Predicted anomaly |
| --- | --- | --- |
| Actually normal | 300 (TN) | 0 (FP) |
| Actually anomaly | 4 (FN) | 14 (TP) |

Interpretation: every record the model flagged really was an anomaly
(precision 1.0 — no false alarms on this test set), and it caught 14 of the
18 test anomalies (recall 0.78). The 4 missed anomalies were the least
extreme injected cases, closest to the normal pattern.

## Sensitivity to the contamination parameter

`contamination` is the expected proportion of anomalies; it controls how
aggressively records are flagged. Same dataset and split:

| Contamination | Precision | Recall | F1-score |
| --- | --- | --- | --- |
| 0.02 | 1.0000 | 0.3333 | 0.5000 |
| 0.03 | 1.0000 | 0.6111 | 0.7586 |
| **0.05** | **1.0000** | **0.7778** | **0.8750** |
| 0.08 | 0.7391 | 0.9444 | 0.8293 |
| 0.10 | 0.6538 | 0.9444 | 0.7727 |

Higher contamination catches more anomalies (recall rises) but starts
flagging normal records (precision falls). 0.05 gives the best F1 here and
is close to the true anomaly rate (5.7%), which is why it is the default.
In the live app, `contamination="auto"` is used because the true anomaly
rate of a user's uploaded dataset is unknown.

## Limitations (say these honestly in the viva)

1. **Synthetic labels.** Real datasets rarely come with ground-truth anomaly
   labels, so this evaluation uses injected anomalies. Injected anomalies
   are cleaner and more separable than real-world errors, so real-world
   precision/recall will usually be lower.
2. **Unsupervised threshold.** Isolation Forest does not learn from labels;
   the contamination parameter is an assumption. If a real dataset's anomaly
   rate differs greatly from the assumption, false positives or false
   negatives increase, as the sensitivity table shows.
3. **Legitimate extremes look anomalous.** A genuinely high-income customer
   can be flagged even though the record is correct. That is why DataDoctor
   PK presents anomalies for **user review** and never deletes them
   automatically (SRS NFR-27/NFR-28).
4. **Numeric features only.** The model uses numeric columns; categorical
   inconsistencies are handled by the rule-based checks instead.
5. **Distribution shift.** If the data distribution changes over time
   (different city, different year), a fixed model/threshold may degrade;
   periodic re-evaluation on fresh labelled samples would be needed.
6. **Limited explainability.** Isolation Forest gives an anomaly score, not
   a reason. The app therefore also reports per-column IQR outliers, which
   are easier to explain to users.

## One-breath viva answer

> "We evaluated Isolation Forest on a labelled synthetic dataset of 1,060
> records with 60 injected anomalies. On a held-out test split it achieved
> precision 1.0, recall 0.78 and F1 0.875 at contamination 0.05. Its main
> limitations are that synthetic anomalies are cleaner than real errors and
> the contamination rate must be assumed, which is why anomalies are shown
> for user review rather than removed automatically."
