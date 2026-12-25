"""Reading and writing uploaded datasets (FR-01 to FR-05, FR-40, FR-41)."""

import math
import os
import re

import numpy as np
import pandas as pd

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
# Common placeholder strings that should count as missing values.
MISSING_MARKERS = ["", "NA", "N/A", "n/a", "null", "NULL", "None", "none", "?", "-", "--"]


class DatasetError(ValueError):
    """Raised when an uploaded file cannot be used as a dataset."""


def extension_of(filename):
    return os.path.splitext(filename or "")[1].lower()


def load_dataset(path):
    """Load a CSV or Excel file into a DataFrame, or raise DatasetError."""
    ext = extension_of(path)
    if ext not in ALLOWED_EXTENSIONS:
        raise DatasetError("Unsupported file format. Please upload a .csv or .xlsx file.")
    try:
        if ext == ".csv":
            df = pd.read_csv(path, na_values=MISSING_MARKERS, keep_default_na=True)
        else:
            df = pd.read_excel(path, na_values=MISSING_MARKERS, keep_default_na=True)
    except Exception as exc:  # corrupted / unreadable file (FR-04)
        raise DatasetError(
            "The file could not be read. It may be corrupted or in an unexpected format."
        ) from exc

    if df.shape[1] == 0:
        raise DatasetError("The dataset has no columns.")
    if df.shape[0] == 0:
        raise DatasetError("The dataset is empty (it contains no data rows).")

    # Normalise column names: strip spaces and make duplicates unique so the
    # rest of the pipeline can address every column unambiguously.
    df.columns = _unique_columns([str(c).strip() or "column" for c in df.columns])
    # Treat whitespace-only strings as missing too.
    df = df.replace(r"^\s*$", np.nan, regex=True)
    return df


def _unique_columns(columns):
    seen, result = {}, []
    for col in columns:
        if col in seen:
            seen[col] += 1
            result.append(f"{col}_{seen[col]}")
        else:
            seen[col] = 1
            result.append(col)
    return result


def save_cleaned(df, path):
    df.to_csv(path, index=False)


def dataframe_to_excel_bytes(df):
    import io

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Cleaned Data")
    return buffer.getvalue()


def preview_rows(df, limit=10):
    """JSON-safe preview of the first rows of a dataset (FR-05)."""
    head = df.head(limit)
    return {
        "columns": [str(c) for c in df.columns],
        "rows": [[_json_safe(v) for v in row] for row in head.itertuples(index=False, name=None)],
    }


def _json_safe(value):
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return round(float(value), 4)
    if isinstance(value, (pd.Timestamp,)):
        return value.strftime("%Y-%m-%d")
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value)


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(value):
    return bool(EMAIL_RE.match(str(value).strip()))


def is_valid_phone(value):
    digits = re.sub(r"\D", "", str(value))
    return 7 <= len(digits) <= 15
