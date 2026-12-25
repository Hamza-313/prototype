"""SQLite storage for users, dataset metadata and cleaning history.

Only metadata and summaries are stored in the database (SRS section 6.3).
The uploaded files themselves live under instance/uploads/<dataset-id>/ and
the original file is never modified (FR-34).

Login is optional: guests can use every feature, but only datasets belonging
to a logged-in user (datasets.user_id) appear in that user's saved history.
Passwords are stored only as salted hashes (see routes.py).
"""

import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    filename TEXT NOT NULL,
    original_path TEXT NOT NULL,
    cleaned_path TEXT,
    row_count INTEGER NOT NULL,
    column_count INTEGER NOT NULL,
    quality_score REAL,
    assessment_json TEXT,
    cleaning_json TEXT,
    created_at TEXT NOT NULL,
    cleaned_at TEXT
);
"""


def _connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    with _connect(db_path) as conn:
        conn.executescript(SCHEMA)
        # Migrate databases created before optional login existed.
        columns = [r[1] for r in conn.execute("PRAGMA table_info(datasets)")]
        if "user_id" not in columns:
            conn.execute("ALTER TABLE datasets ADD COLUMN user_id INTEGER REFERENCES users(id)")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Users (optional login)
# --------------------------------------------------------------------------

def create_user(db_path, name, email, password_hash):
    """Create a user; returns the new user dict, or None if email is taken."""
    try:
        with _connect(db_path) as conn:
            cursor = conn.execute(
                "INSERT INTO users (name, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (name, email.lower(), password_hash, _now()),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        return None
    return get_user_by_id(db_path, user_id)


def get_user_by_email(db_path, email):
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.lower(),)
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(db_path, user_id):
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def claim_datasets(db_path, user_id, dataset_ids):
    """Attach datasets created as a guest in this session to the user."""
    if not dataset_ids:
        return 0
    placeholders = ",".join("?" for _ in dataset_ids)
    with _connect(db_path) as conn:
        cursor = conn.execute(
            f"UPDATE datasets SET user_id = ? WHERE user_id IS NULL AND id IN ({placeholders})",
            (user_id, *dataset_ids),
        )
        return cursor.rowcount


# --------------------------------------------------------------------------
# Datasets
# --------------------------------------------------------------------------

def insert_dataset(db_path, dataset_id, filename, original_path, rows, columns,
                   assessment, user_id=None):
    with _connect(db_path) as conn:
        conn.execute(
            """INSERT INTO datasets
               (id, user_id, filename, original_path, row_count, column_count,
                quality_score, assessment_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dataset_id,
                user_id,
                filename,
                original_path,
                rows,
                columns,
                assessment["score"]["overall"],
                json.dumps(assessment),
                _now(),
            ),
        )


def get_dataset(db_path, dataset_id):
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    return _row_to_dict(row) if row else None


def list_datasets(db_path, user_id, limit=50):
    """Saved history for one logged-in user (guests have no saved history)."""
    with _connect(db_path) as conn:
        rows = conn.execute(
            """SELECT * FROM datasets WHERE user_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (user_id, limit),
        ).fetchall()
    return [_row_to_dict(r, include_payload=False) for r in rows]


def save_cleaning(db_path, dataset_id, cleaned_path, cleaning_summary):
    with _connect(db_path) as conn:
        conn.execute(
            """UPDATE datasets
               SET cleaned_path = ?, cleaning_json = ?, cleaned_at = ?
               WHERE id = ?""",
            (cleaned_path, json.dumps(cleaning_summary), _now(), dataset_id),
        )


def delete_dataset(db_path, dataset_id):
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))


def _row_to_dict(row, include_payload=True):
    data = {
        "id": row["id"],
        "user_id": row["user_id"],
        "filename": row["filename"],
        "original_path": row["original_path"],
        "cleaned_path": row["cleaned_path"],
        "rows": row["row_count"],
        "columns": row["column_count"],
        "quality_score": row["quality_score"],
        "created_at": row["created_at"],
        "cleaned_at": row["cleaned_at"],
        "has_cleaned": bool(row["cleaned_path"]),
    }
    if include_payload:
        data["assessment"] = json.loads(row["assessment_json"]) if row["assessment_json"] else None
        data["cleaning"] = json.loads(row["cleaning_json"]) if row["cleaning_json"] else None
    return data


def dashboard_stats(db_path, user_id=None, dataset_ids=None):
    """Real dashboard KPIs aggregated from stored assessments/cleanings.

    Logged-in users: their saved datasets. Guests: only the datasets from
    their current session. No placeholder numbers are ever returned.
    """
    with _connect(db_path) as conn:
        if user_id is not None:
            rows = conn.execute(
                "SELECT row_count, assessment_json, cleaning_json "
                "FROM datasets WHERE user_id = ?", (user_id,)).fetchall()
        elif dataset_ids:
            marks = ",".join("?" * len(dataset_ids))
            rows = conn.execute(
                f"SELECT row_count, assessment_json, cleaning_json "
                f"FROM datasets WHERE id IN ({marks}) AND user_id IS NULL",
                list(dataset_ids)).fetchall()
        else:
            rows = []
    issues_found = 0
    fixes_applied = 0
    for row in rows:
        assessment = json.loads(row["assessment_json"]) if row["assessment_json"] else {}
        issues_found += sum((assessment.get("issue_counts") or {}).values())
        cleaning = json.loads(row["cleaning_json"]) if row["cleaning_json"] else {}
        fixes_applied += len(cleaning.get("operations_applied") or [])
    return {
        "datasets_checked": len(rows),
        "rows_processed": int(sum(r["row_count"] or 0 for r in rows)),
        "issues_found": int(issues_found),
        "fixes_applied": int(fixes_applied),
    }
