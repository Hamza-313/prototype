"""Dataset profiling (FR-06 to FR-10) and column-type inference."""

import pandas as pd


def infer_column_type(series, name=""):
    """Infer a friendly type: numeric, date, boolean, categorical or text."""
    non_null = series.dropna()
    if non_null.empty:
        return "empty"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    lowered_name = str(name).lower()
    if any(key in lowered_name for key in ("phone", "mobile", "contact")):
        return "text"  # phone numbers are identifiers, not quantities
    if lowered_name == "id" or lowered_name.endswith("_id"):
        return "categorical"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"

    lowered = str(name).lower()
    if "date" in lowered or "dob" in lowered:
        parsed = pd.to_datetime(non_null, errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.5:
            return "date"

    numeric = pd.to_numeric(non_null.astype(str).str.replace(",", "", regex=False), errors="coerce")
    if numeric.notna().mean() >= 0.8:
        return "numeric"

    if non_null.nunique() <= max(20, 0.2 * len(non_null)):
        return "categorical"
    return "text"


def numeric_series(series):
    """Best-effort numeric view of a column (invalid entries become NaN)."""
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    cleaned = series.astype(str).str.replace(",", "", regex=False).str.strip()
    cleaned = cleaned.where(series.notna())
    return pd.to_numeric(cleaned, errors="coerce")


def profile_dataset(df):
    columns = []
    for name in df.columns:
        series = df[name]
        col_type = infer_column_type(series, name)
        missing = int(series.isna().sum())
        entry = {
            "name": str(name),
            "dtype": str(series.dtype),
            "type": col_type,
            "missing": missing,
            "missing_pct": round(100 * missing / len(df), 2) if len(df) else 0.0,
            "unique": int(series.nunique(dropna=True)),
            "duplicate_values": int(series.duplicated(keep="first").sum()),
        }
        if col_type == "numeric":
            values = numeric_series(series).dropna()
            if not values.empty:
                entry["stats"] = {
                    "mean": round(float(values.mean()), 4),
                    "median": round(float(values.median()), 4),
                    "min": round(float(values.min()), 4),
                    "max": round(float(values.max()), 4),
                    "std": round(float(values.std(ddof=0)), 4),
                }
        if col_type in ("categorical", "boolean"):
            top = series.dropna().astype(str).value_counts().head(5)
            entry["top_values"] = [
                {"value": str(v), "count": int(c)} for v, c in top.items()
            ]
        columns.append(entry)

    return {
        "rows": int(df.shape[0]),
        "columns_count": int(df.shape[1]),
        "total_cells": int(df.shape[0] * df.shape[1]),
        "missing_cells": int(df.isna().sum().sum()),
        "duplicate_rows": int(df.duplicated(keep="first").sum()),
        "columns": columns,
    }
