"""Automated cleaning operations (FR-28 to FR-34).

Cleaning always works on a copy; the caller's DataFrame (and the original
uploaded file) is never modified.
"""

import re

import pandas as pd

from .dataset_io import is_valid_email, is_valid_phone
from .profiling import numeric_series
from .quality import _outlier_bounds, assess_dataset

# Safe execution order: fix formats first, fill gaps, then de-duplicate.
_ORDER = {
    "standardise_text": 1,
    "convert_numeric": 2,
    "standardise_dates": 2,
    "fix_invalid_email": 3,
    "fix_invalid_phone": 3,
    "fill_missing_median": 4,
    "fill_missing_mode": 4,
    "cap_outliers": 5,
    "remove_duplicates": 6,
}


def clean_dataset(df, operation_ids, recommendations, before_assessment=None):
    """Apply the user-approved operations and return (cleaned_df, summary)."""
    by_id = {r["id"]: r for r in recommendations}
    selected = [by_id[op_id] for op_id in operation_ids if op_id in by_id]
    selected.sort(key=lambda r: _ORDER.get(r["operation"], 99))

    before = before_assessment or assess_dataset(df)
    work = df.copy(deep=True)
    applied = []

    for rec in selected:
        operation, column = rec["operation"], rec["column"]
        if column is not None and column not in work.columns:
            continue
        changed = _apply(work, operation, column)
        # _apply mutates `work` in place via returned frame for row ops.
        work = changed.pop("df")
        applied.append({
            "id": rec["id"],
            "title": rec["title"],
            "affected": int(changed["affected"]),
            "detail": changed["detail"],
        })

    after = assess_dataset(work)
    summary = {
        "operations_applied": applied,
        "before": {"score": before["score"], "summary": before["summary"]},
        "after": {"score": after["score"], "summary": after["summary"]},
        "rows_removed": int(len(df) - len(work)),
        "score_improvement": round(after["score"]["overall"] - before["score"]["overall"], 2),
    }
    return work, summary


def _apply(df, operation, column):
    if operation == "remove_duplicates":
        before_rows = len(df)
        df = df.drop_duplicates(keep="first").reset_index(drop=True)
        removed = before_rows - len(df)
        return {"df": df, "affected": removed, "detail": f"Removed {removed} duplicate record(s)."}

    series = df[column]

    if operation == "standardise_text":
        def fix(value):
            if pd.isna(value):
                return value
            text = re.sub(r"\s+", " ", str(value).strip())
            return text.title() if text.islower() or text.isupper() or " " in text else text

        new = series.map(fix)
        affected = int((series.fillna("") != new.fillna("")).sum())
        df[column] = new
        return {"df": df, "affected": affected, "detail": f"Standardised {affected} value(s) in '{column}'."}

    if operation == "convert_numeric":
        parsed = numeric_series(series)
        invalid = int((series.notna() & parsed.isna()).sum())
        median = parsed.median()
        df[column] = parsed.fillna(median if pd.notna(median) else 0)
        return {"df": df, "affected": invalid,
                "detail": f"Converted '{column}' to numbers; {invalid} invalid entr(ies) filled with the median."}

    if operation == "standardise_dates":
        parsed = pd.to_datetime(series, errors="coerce", format="mixed")
        invalid = int((series.notna() & parsed.isna()).sum())
        df[column] = parsed.dt.strftime("%Y-%m-%d")
        return {"df": df, "affected": int(parsed.notna().sum()),
                "detail": f"Standardised dates in '{column}' to YYYY-MM-DD; {invalid} invalid date(s) cleared."}

    if operation == "fix_invalid_email":
        mask = series.isna() | ~series.astype(str).map(is_valid_email)
        df[column] = series.astype(object)
        df.loc[mask, column] = "not_provided@example.com"
        return {"df": df, "affected": int(mask.sum()),
                "detail": f"Replaced {int(mask.sum())} missing/invalid email(s) in '{column}' with a placeholder."}

    if operation == "fix_invalid_phone":
        mask = series.isna() | ~series.astype(str).map(is_valid_phone)
        df[column] = series.astype(object)
        df.loc[mask, column] = "Not provided"
        return {"df": df, "affected": int(mask.sum()),
                "detail": f"Replaced {int(mask.sum())} missing/invalid phone number(s) in '{column}' with 'Not provided'."}

    if operation == "fill_missing_median":
        values = numeric_series(series)
        median = values.median()
        missing = int(values.isna().sum())
        df[column] = values.fillna(median if pd.notna(median) else 0)
        return {"df": df, "affected": missing,
                "detail": f"Filled {missing} missing value(s) in '{column}' with the median ({median})."}

    if operation == "fill_missing_mode":
        mode = series.mode(dropna=True)
        fill = mode.iloc[0] if not mode.empty else "Unknown"
        missing = int(series.isna().sum())
        df[column] = series.fillna(fill)
        return {"df": df, "affected": missing,
                "detail": f"Filled {missing} missing value(s) in '{column}' with '{fill}' (most common value)."}

    if operation == "cap_outliers":
        values = numeric_series(series)
        bounds = _outlier_bounds(values.dropna())
        if not bounds:
            return {"df": df, "affected": 0, "detail": f"No outlier range could be calculated for '{column}'."}
        low, high = bounds
        capped = values.clip(lower=low, upper=high)
        affected = int((values.fillna(0) != capped.fillna(0)).sum())
        df[column] = capped
        return {"df": df, "affected": affected,
                "detail": f"Capped {affected} outlier(s) in '{column}' to [{low:,.2f}, {high:,.2f}]."}

    return {"df": df, "affected": 0, "detail": f"Unknown operation '{operation}' skipped."}


def remove_approved_rows(df, row_indices):
    """Remove only the rows the user explicitly approved (Priority 3).

    Anomalies are retained by default; this runs solely with the exact
    row positions the user selected in the anomaly review. Invalid or
    out-of-range positions raise ValueError so nothing is removed silently.
    """
    positions = []
    for value in row_indices or []:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Row indices must be whole numbers.")
        if value < 0 or value >= len(df):
            raise ValueError(f"Row index {value} is outside the dataset.")
        positions.append(value)
    positions = sorted(set(positions))
    if not positions:
        raise ValueError("Select at least one flagged record to remove.")
    before = assess_dataset(df)
    work = df.drop(df.index[positions]).reset_index(drop=True)
    after = assess_dataset(work)
    summary = {
        "removed_row_indices": positions,
        "rows_removed": len(positions),
        "before": {"score": before["score"], "summary": before["summary"]},
        "after": {"score": after["score"], "summary": after["summary"]},
        "score_improvement": round(
            after["score"]["overall"] - before["score"]["overall"], 2),
    }
    return work, summary


def preview_cleaning(df, operation_ids, recommendations, sample_size=5,
                     before_assessment=None):
    """Dry-run the selected operations (Priority 5: cleaning previews).

    Applies the operations to an in-memory copy only and reports the
    predicted score, row count, issue counts and a sample of changed rows,
    so the user sees the effect before approving anything. The stored
    dataset is not modified.
    """
    cleaned, summary = clean_dataset(df, operation_ids, recommendations,
                                     before_assessment=before_assessment)
    changed_rows = []
    common = min(len(df), len(cleaned))
    for position in range(common):
        before_row = df.iloc[position]
        after_row = cleaned.iloc[position]
        changes = {}
        for column in df.columns:
            old, new = before_row[column], after_row[column]
            if (pd.isna(old) and pd.isna(new)) or str(old) == str(new):
                continue
            changes[str(column)] = {
                "before": None if pd.isna(old) else str(old),
                "after": None if pd.isna(new) else str(new),
            }
        if changes:
            changed_rows.append({"row_number": position + 1, "changes": changes})
        if len(changed_rows) >= sample_size:
            break
    return {
        "preview_only": True,
        "operations": summary["operations_applied"],
        "rows_before": int(len(df)),
        "rows_after": int(len(cleaned)),
        "rows_removed": summary["rows_removed"],
        "score_before": summary["before"]["score"]["overall"],
        "score_after": summary["after"]["score"]["overall"],
        "score_improvement": summary["score_improvement"],
        "summary_before": summary["before"]["summary"],
        "summary_after": summary["after"]["summary"],
        "sample_changed_rows": changed_rows,
    }
