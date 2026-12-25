"""Data-quality assessment, scoring and cleaning recommendations.

Implements FR-11 to FR-27 and the weighted score from SRS section 6.4:
completeness 30%, validity 25%, consistency 20%, uniqueness 25%.
"""

import re

import pandas as pd

from .dataset_io import is_valid_email, is_valid_phone
from .profiling import infer_column_type, numeric_series, profile_dataset

WEIGHTS = {"completeness": 0.30, "validity": 0.25, "consistency": 0.20, "uniqueness": 0.25}
_ISOLATION_FOREST = None  # cached import; sklearn import is expensive


def _normalise_text(value):
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _outlier_bounds(values):
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    iqr = q3 - q1
    if iqr == 0:
        return None
    return q1 - 1.5 * iqr, q3 + 1.5 * iqr


def _isolation_forest_anomalies(df, numeric_columns):
    """FR-26: ML anomaly detection; returns flagged row positions or None.

    Flagged records are only *reported* for user review (Priority 3):
    they are never removed automatically.
    """
    if len(numeric_columns) < 2 or len(df) < 20:
        return None
    global _ISOLATION_FOREST
    if _ISOLATION_FOREST is None:
        try:
            from sklearn.ensemble import IsolationForest
        except ImportError:
            _ISOLATION_FOREST = False
            return None
        _ISOLATION_FOREST = IsolationForest
    if _ISOLATION_FOREST is False:
        return None
    IsolationForest = _ISOLATION_FOREST
    matrix = pd.DataFrame({c: numeric_series(df[c]) for c in numeric_columns})
    matrix = matrix.fillna(matrix.median())
    if matrix.shape[0] < 20:
        return None
    model = IsolationForest(contamination="auto", random_state=42, n_jobs=-1)
    predictions = model.fit_predict(matrix)
    return [int(i) for i, pred in enumerate(predictions) if pred == -1]


def assess_dataset(df):
    profile = profile_dataset(df)
    rows, cols = df.shape
    total_cells = max(rows * cols, 1)
    issues = []
    recommendations = []

    missing_cells = int(df.isna().sum().sum())
    duplicate_rows = int(df.duplicated(keep="first").sum())

    invalid_cells = 0
    checked_cells = 0
    inconsistent_cells = 0
    text_cells = 0
    outlier_cells = 0
    numeric_columns = []

    for name in df.columns:
        series = df[name]
        col_type = infer_column_type(series, name)
        lowered = str(name).lower()
        non_null = series.dropna()
        missing = int(series.isna().sum())

        # --- Missing values (FR-11, FR-22) -------------------------------
        if missing:
            issues.append(_issue("missing", name, missing,
                                 f"{missing} missing value(s) in '{name}'."))
            if any(k in lowered for k in ("email", "mail", "phone", "mobile", "contact")):
                pass  # handled by the format-validity recommendation below
            elif col_type == "numeric":
                recommendations.append(_rec(
                    f"fill_missing_median:{name}", "fill_missing_median", name,
                    f"Fill missing '{name}' with the median",
                    "The median is robust to outliers, so it fills gaps without "
                    "being pulled by extreme values.", missing))
            else:
                recommendations.append(_rec(
                    f"fill_missing_mode:{name}", "fill_missing_mode", name,
                    f"Fill missing '{name}' with the most common value",
                    "For category/text columns the mode (most frequent value) is "
                    "the safest simple replacement.", missing))

        # --- Format validity (FR-13) --------------------------------------
        if "email" in lowered or "mail" in lowered:
            checked_cells += len(non_null)
            invalid = int((~non_null.astype(str).map(is_valid_email)).sum())
            if invalid:
                invalid_cells += invalid
                issues.append(_issue("invalid_format", name, invalid,
                                     f"{invalid} invalid email address(es) in '{name}'."))
            if invalid or missing:
                recommendations.append(_rec(
                    f"fix_invalid_email:{name}", "fix_invalid_email", name,
                    f"Replace missing/invalid emails in '{name}' with a placeholder",
                    "Missing or invalid addresses are replaced with "
                    "not_provided@example.com so the problem is visible instead "
                    "of silently wrong.", invalid + missing))
        elif "phone" in lowered or "mobile" in lowered or "contact" in lowered:
            checked_cells += len(non_null)
            invalid = int((~non_null.astype(str).map(is_valid_phone)).sum())
            if invalid:
                invalid_cells += invalid
                issues.append(_issue("invalid_format", name, invalid,
                                     f"{invalid} invalid phone number(s) in '{name}'."))
            if invalid or missing:
                recommendations.append(_rec(
                    f"fix_invalid_phone:{name}", "fix_invalid_phone", name,
                    f"Replace missing/invalid phone numbers in '{name}'",
                    "Missing numbers and values that cannot be valid phone "
                    "numbers are replaced with 'Not provided' so they do not "
                    "mislead later analysis.", invalid + missing))
        elif col_type == "numeric" and not pd.api.types.is_numeric_dtype(series):
            parsed = numeric_series(series)
            invalid = int((series.notna() & parsed.isna()).sum())
            checked_cells += len(non_null)
            if invalid:
                invalid_cells += invalid
                issues.append(_issue("invalid_format", name, invalid,
                                     f"{invalid} non-numeric value(s) in numeric column '{name}'."))
                recommendations.append(_rec(
                    f"convert_numeric:{name}", "convert_numeric", name,
                    f"Convert '{name}' to numbers",
                    "Values are converted to numbers; entries that cannot be "
                    "converted are filled with the column median.", invalid))
        elif col_type == "date":
            parsed = pd.to_datetime(non_null, errors="coerce", format="mixed")
            invalid = int(parsed.isna().sum())
            checked_cells += len(non_null)
            if invalid:
                invalid_cells += invalid
                issues.append(_issue("invalid_format", name, invalid,
                                     f"{invalid} invalid date(s) in '{name}'."))
            if len(non_null):
                recommendations.append(_rec(
                    f"standardise_dates:{name}", "standardise_dates", name,
                    f"Standardise dates in '{name}' to YYYY-MM-DD",
                    "A single consistent date format prevents parsing errors "
                    "in other tools.", int(len(non_null))))

        # --- Consistency of categorical / text values (FR-14, FR-24) -----
        if col_type in ("categorical", "text") and not any(
                k in lowered for k in ("email", "mail", "phone", "mobile", "contact")):
            text_cells += len(non_null)
            variants = {}
            affected = 0
            for value in non_null.astype(str):
                key = _normalise_text(value)
                variants.setdefault(key, set()).add(value)
            for value in non_null.astype(str):
                if len(variants[_normalise_text(value)]) > 1 or value != value.strip():
                    affected += 1
            if affected:
                inconsistent_cells += affected
                issues.append(_issue(
                    "inconsistent", name, affected,
                    f"{affected} inconsistent value(s) in '{name}' "
                    "(extra spaces or different capitalisation)."))
                recommendations.append(_rec(
                    f"standardise_text:{name}", "standardise_text", name,
                    f"Standardise '{name}' (trim spaces, consistent capitalisation)",
                    "Values like ' Lahore ', 'lahore' and 'LAHORE' become one "
                    "consistent category.", affected))

        # --- Outliers (FR-15) ---------------------------------------------
        if col_type == "numeric":
            numeric_columns.append(name)
            values = numeric_series(series).dropna()
            if len(values) >= 8:
                bounds = _outlier_bounds(values)
                if bounds:
                    low, high = bounds
                    outliers = int(((values < low) | (values > high)).sum())
                    if outliers:
                        outlier_cells += outliers
                        issues.append(_issue(
                            "outlier", name, outliers,
                            f"{outliers} potential outlier(s) in '{name}' "
                            f"(outside {low:,.2f} to {high:,.2f}, IQR method)."))
                        recommendations.append(_rec(
                            f"cap_outliers:{name}", "cap_outliers", name,
                            f"Cap outliers in '{name}' to the normal range",
                            "Extreme values are pulled back to the IQR boundary "
                            "instead of deleting whole records.", outliers))

    # --- Duplicate records (FR-12, FR-23) ---------------------------------
    if duplicate_rows:
        issues.append(_issue("duplicate", None, duplicate_rows,
                             f"{duplicate_rows} duplicate record(s) found."))
        recommendations.append(_rec(
            "remove_duplicates", "remove_duplicates", None,
            "Remove duplicate records",
            "Exact duplicate rows are removed, keeping the first copy of each.",
            duplicate_rows))

    anomaly_positions = _isolation_forest_anomalies(df, numeric_columns)
    anomalies = len(anomaly_positions) if anomaly_positions is not None else None
    anomaly_records = []
    if anomaly_positions:
        issues.append(_issue(
            "anomaly", None, anomalies,
            f"{anomalies} anomalous record(s) detected across numeric columns "
            "(Isolation Forest). They are kept unless you review and approve removal."))
        for position in anomaly_positions[:50]:
            row = df.iloc[position]
            anomaly_records.append({
                "row_index": position,
                "row_number": position + 1,  # 1-based, as users count rows
                "values": {str(c): (None if pd.isna(row[c]) else str(row[c]))
                           for c in df.columns},
            })

    # --- Quality score (FR-17 to FR-20, SRS 6.4) --------------------------
    completeness = 100 * (1 - missing_cells / total_cells)
    uniqueness = 100 * (1 - duplicate_rows / rows) if rows else 100.0
    validity = 100 * (1 - invalid_cells / checked_cells) if checked_cells else 100.0
    consistency = 100 * (1 - inconsistent_cells / text_cells) if text_cells else 100.0
    dimensions = {
        "completeness": round(max(completeness, 0), 2),
        "validity": round(max(validity, 0), 2),
        "consistency": round(max(consistency, 0), 2),
        "uniqueness": round(max(uniqueness, 0), 2),
    }
    overall = round(sum(dimensions[k] * WEIGHTS[k] for k in WEIGHTS), 2)

    explanation = [
        f"Completeness {dimensions['completeness']:.1f}/100 (30% weight): "
        f"{missing_cells} of {total_cells} cells are missing.",
        f"Validity {dimensions['validity']:.1f}/100 (25% weight): "
        f"{invalid_cells} invalid value(s) among {checked_cells} format-checked cells.",
        f"Consistency {dimensions['consistency']:.1f}/100 (20% weight): "
        f"{inconsistent_cells} inconsistent text value(s) among {text_cells} text cells.",
        f"Uniqueness {dimensions['uniqueness']:.1f}/100 (25% weight): "
        f"{duplicate_rows} duplicate record(s) among {rows} rows.",
    ]
    if outlier_cells:
        explanation.append(
            f"{outlier_cells} potential outlier cell(s) were found; they are reported "
            "for review and do not directly reduce the score.")

    issue_counts = {}
    for issue in issues:
        issue_counts[issue["type"]] = issue_counts.get(issue["type"], 0) + issue["count"]

    return {
        "profile": profile,
        "issues": issues,
        "issue_counts": issue_counts,
        "recommendations": recommendations,
        # Priority 3: flagged records for retain/remove review. Default is
        # retain; nothing here is ever deleted without explicit approval.
        "anomaly_review": {
            "count": anomalies,
            "records": anomaly_records,
            "truncated": bool(anomalies and anomalies > len(anomaly_records)),
            "policy": "Anomalies are never removed automatically. "
                      "Review each flagged record and approve removal explicitly.",
        },
        "score": {
            "overall": overall,
            "grade": _grade(overall),
            "dimensions": dimensions,
            "weights": WEIGHTS,
            "explanation": explanation,
        },
        "summary": {
            "rows": int(rows),
            "columns": int(cols),
            "missing_cells": missing_cells,
            "duplicate_rows": duplicate_rows,
            "invalid_cells": int(invalid_cells),
            "inconsistent_cells": int(inconsistent_cells),
            "outlier_cells": int(outlier_cells),
            "anomalous_records": anomalies,
        },
    }


def _grade(score):
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 60:
        return "Fair"
    if score >= 40:
        return "Poor"
    return "Critical"


def _issue(issue_type, column, count, message):
    return {"type": issue_type, "column": column, "count": int(count), "message": message}


def _rec(rec_id, operation, column, title, explanation, affected):
    return {
        "id": rec_id,
        "operation": operation,
        "column": column,
        "title": title,
        "explanation": explanation,
        "affected": int(affected),
    }
