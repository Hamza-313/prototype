"""Web pages and REST API for DataDoctor PK.

Frontend (browser)  --HTTP/JSON-->  Flask routes  -->  services  -->  SQLite/files
"""

import os
import re
import shutil
import uuid

from flask import (Blueprint, current_app, jsonify, render_template, request,
                   send_file, session)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from . import db
from .services.cleaning import clean_dataset, preview_cleaning, remove_approved_rows
from .services.dataset_io import (
    ALLOWED_EXTENSIONS,
    DatasetError,
    dataframe_to_excel_bytes,
    extension_of,
    load_dataset,
    preview_rows,
    save_cleaned,
)
from .services.quality import assess_dataset
from .services.report import build_report_pdf

bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    return render_template("index.html")


@bp.route("/api/health")
def health():
    return jsonify(status="ok", service="DataDoctor PK")



# --------------------------------------------------------------------------
# Optional login: guests can use everything; logging in saves history.
# --------------------------------------------------------------------------

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.get_user_by_id(current_app.config["DATABASE"], user_id)


def _public_user(user):
    return {"id": user["id"], "name": user["name"], "email": user["email"]} if user else None


def _log_in(user):
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True


@bp.route("/api/auth/me")
def auth_me():
    return jsonify(user=_public_user(_current_user()))


@bp.route("/api/auth/register", methods=["POST"])
def auth_register():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    guest_ids = session.get("guest_dataset_ids", [])
    if not name:
        return jsonify(error="Please enter your name."), 400
    if not EMAIL_RE.match(email):
        return jsonify(error="Please enter a valid email address."), 400
    if len(password) < 8:
        return jsonify(error="Password must be at least 8 characters."), 400
    user = db.create_user(current_app.config["DATABASE"], name, email,
                          generate_password_hash(password))
    if user is None:
        return jsonify(error="An account with this email already exists. Please log in."), 409
    claimed = db.claim_datasets(current_app.config["DATABASE"], user["id"], guest_ids)
    _log_in(user)
    return jsonify(user=_public_user(user), claimed_datasets=claimed,
                   message="Account created. Your history will now be saved."), 201


@bp.route("/api/auth/login", methods=["POST"])
def auth_login():
    body = request.get_json(silent=True) or {}
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    guest_ids = session.get("guest_dataset_ids", [])
    user = db.get_user_by_email(current_app.config["DATABASE"], email)
    if user is None or not check_password_hash(user["password_hash"], password):
        return jsonify(error="Email or password is incorrect."), 401
    claimed = db.claim_datasets(current_app.config["DATABASE"], user["id"], guest_ids)
    _log_in(user)
    return jsonify(user=_public_user(user), claimed_datasets=claimed,
                   message=f"Welcome back, {user['name']}.")


@bp.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.clear()
    return jsonify(message="Logged out. You can keep using DataDoctor PK as a guest.")

# --------------------------------------------------------------------------
# Dataset upload / sample (FR-01 to FR-05)
# --------------------------------------------------------------------------

@bp.route("/api/datasets", methods=["POST"])
def upload_dataset():
    if "file" not in request.files or request.files["file"].filename == "":
        return jsonify(error="Please choose a CSV or Excel (.xlsx) file to upload."), 400
    upload = request.files["file"]
    filename = secure_filename(upload.filename)
    ext = extension_of(filename)
    if ext not in ALLOWED_EXTENSIONS:
        return jsonify(error="Unsupported file format. Please upload a .csv or .xlsx file."), 400

    dataset_id = uuid.uuid4().hex
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], dataset_id)
    os.makedirs(folder, exist_ok=True)
    original_path = os.path.join(folder, f"original{ext}")
    upload.save(original_path)
    return _register_dataset(dataset_id, filename, original_path)


@bp.route("/api/datasets/sample", methods=["POST"])
def sample_dataset():
    sample_path = os.path.join(
        os.path.dirname(current_app.root_path), "sample_data", "messy_customers.csv"
    )
    if not os.path.exists(sample_path):
        return jsonify(error="Sample dataset is not available."), 404
    dataset_id = uuid.uuid4().hex
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], dataset_id)
    os.makedirs(folder, exist_ok=True)
    original_path = os.path.join(folder, "original.csv")
    shutil.copyfile(sample_path, original_path)
    return _register_dataset(dataset_id, "messy_customers.csv (sample)", original_path)


def _register_dataset(dataset_id, filename, original_path):
    try:
        df = load_dataset(original_path)
    except DatasetError as exc:
        shutil.rmtree(os.path.dirname(original_path), ignore_errors=True)
        return jsonify(error=str(exc)), 400

    assessment = assess_dataset(df)
    user = _current_user()
    db.insert_dataset(
        current_app.config["DATABASE"], dataset_id, filename, original_path,
        int(df.shape[0]), int(df.shape[1]), assessment,
        user_id=user["id"] if user else None,
    )
    if not user:
        guest_ids = session.get("guest_dataset_ids", [])
        session["guest_dataset_ids"] = (guest_ids + [dataset_id])[-20:]
    return jsonify(_dataset_payload(dataset_id, df, assessment)), 201


def _dataset_payload(dataset_id, df, assessment):
    record = db.get_dataset(current_app.config["DATABASE"], dataset_id)
    return {
        "dataset": _public_record(record),
        "preview": preview_rows(df, limit=100),
        "profile": assessment["profile"],
        "issues": assessment["issues"],
        "issue_counts": assessment["issue_counts"],
        "recommendations": assessment["recommendations"],
        "anomaly_review": assessment.get("anomaly_review")
        or assess_dataset(df)["anomaly_review"],
        "score": assessment["score"],
        "summary": assessment["summary"],
    }


def _public_record(record):
    return {k: v for k, v in record.items()
            if k not in ("original_path", "cleaned_path", "assessment", "cleaning", "user_id")}


def _load_record(dataset_id):
    record = db.get_dataset(current_app.config["DATABASE"], dataset_id)
    if record is None:
        return None, (jsonify(error="Dataset not found. It may have been deleted."), 404)
    if record["user_id"] is not None:
        user = _current_user()
        if not user or user["id"] != record["user_id"]:
            return None, (jsonify(error="Dataset not found. It may have been deleted."), 404)
    return record, None


@bp.route("/api/datasets/<dataset_id>")
def get_dataset(dataset_id):
    record, error = _load_record(dataset_id)
    if error:
        return error
    df = load_dataset(record["original_path"])
    payload = _dataset_payload(dataset_id, df, record["assessment"])
    payload["cleaning"] = record["cleaning"]
    if record["cleaned_path"] and os.path.exists(record["cleaned_path"]):
        payload["cleaned_preview"] = preview_rows(load_dataset(record["cleaned_path"]), limit=100)
    return jsonify(payload)


@bp.route("/api/stats")
def stats():
    """Dashboard KPIs from actual stored analysis (never placeholder data)."""
    user = _current_user()
    if user:
        result = db.dashboard_stats(current_app.config["DATABASE"], user_id=user["id"])
        return jsonify(stats=result, guest=False)
    result = db.dashboard_stats(
        current_app.config["DATABASE"],
        dataset_ids=session.get("guest_dataset_ids", []))
    return jsonify(stats=result, guest=True)


@bp.route("/api/history")
def history():
    user = _current_user()
    if not user:
        return jsonify(datasets=[], guest=True,
                       message="You are using DataDoctor PK as a guest. "
                               "Log in to save and see your history.")
    records = db.list_datasets(current_app.config["DATABASE"], user["id"])
    return jsonify(datasets=[_public_record(r) for r in records], guest=False)


@bp.route("/api/datasets/<dataset_id>", methods=["DELETE"])
def delete_dataset(dataset_id):
    record, error = _load_record(dataset_id)
    if error:
        return error
    shutil.rmtree(os.path.dirname(record["original_path"]), ignore_errors=True)
    db.delete_dataset(current_app.config["DATABASE"], dataset_id)
    return jsonify(message="Dataset and its files were deleted.")


# --------------------------------------------------------------------------
# Cleaning (FR-28 to FR-34)
# --------------------------------------------------------------------------

@bp.route("/api/datasets/<dataset_id>/clean", methods=["POST"])
def clean(dataset_id):
    record, error = _load_record(dataset_id)
    if error:
        return error
    body = request.get_json(silent=True) or {}
    operation_ids = body.get("operation_ids") or []
    if not isinstance(operation_ids, list) or not operation_ids:
        return jsonify(error="Select at least one cleaning recommendation to apply."), 400

    df = load_dataset(record["original_path"])
    assessment = record["assessment"] or assess_dataset(df)
    cleaned, summary = clean_dataset(df, operation_ids, assessment["recommendations"],
                                     before_assessment=assessment)
    if not summary["operations_applied"]:
        return jsonify(error="None of the selected operations could be applied."), 400

    cleaned_path = os.path.join(os.path.dirname(record["original_path"]), "cleaned.csv")
    save_cleaned(cleaned, cleaned_path)
    db.save_cleaning(current_app.config["DATABASE"], dataset_id, cleaned_path, summary)

    return jsonify({
        "cleaning": summary,
        "anomaly_review": assess_dataset(cleaned)["anomaly_review"],
        "cleaned_preview": preview_rows(cleaned, limit=100),
        "downloads": {
            "cleaned_csv": f"/api/datasets/{dataset_id}/download/cleaned.csv",
            "cleaned_xlsx": f"/api/datasets/{dataset_id}/download/cleaned.xlsx",
            "report_pdf": f"/api/datasets/{dataset_id}/download/report.pdf",
        },
    })


@bp.route("/api/datasets/<dataset_id>/clean/preview", methods=["POST"])
def clean_preview(dataset_id):
    """Priority 5: dry-run selected fixes; nothing is saved or changed."""
    record, error = _load_record(dataset_id)
    if error:
        return error
    body = request.get_json(silent=True) or {}
    operation_ids = body.get("operation_ids") or []
    if not isinstance(operation_ids, list) or not operation_ids:
        return jsonify(error="Select at least one cleaning recommendation to preview."), 400
    df = load_dataset(record["original_path"])
    assessment = record["assessment"] or assess_dataset(df)
    return jsonify(preview=preview_cleaning(df, operation_ids,
                                            assessment["recommendations"],
                                            before_assessment=assessment))


@bp.route("/api/datasets/<dataset_id>/anomalies/remove", methods=["POST"])
def remove_anomalies(dataset_id):
    """Priority 3: remove ONLY flagged records the user explicitly approved.

    Anomalies are retained by default. The request must list the exact
    flagged row positions to remove; anything not currently flagged is
    rejected, so this endpoint can never delete arbitrary or unreviewed rows.
    """
    record, error = _load_record(dataset_id)
    if error:
        return error
    body = request.get_json(silent=True) or {}
    row_indices = body.get("row_indices")
    if not isinstance(row_indices, list) or not row_indices:
        return jsonify(error="Select at least one flagged record to remove. "
                             "Unselected anomalies are retained."), 400

    base_path = record["cleaned_path"] or record["original_path"]
    df = load_dataset(base_path)
    flagged = {r["row_index"] for r in assess_dataset(df)["anomaly_review"]["records"]}
    requested = set()
    for value in row_indices:
        if isinstance(value, bool) or not isinstance(value, int):
            return jsonify(error="Row indices must be whole numbers."), 400
        requested.add(value)
    if not requested.issubset(flagged):
        return jsonify(error="Only currently flagged anomalous records can be "
                             "removed here. Refresh the assessment and review again."), 400

    cleaned, summary = remove_approved_rows(df, sorted(requested))
    cleaned_path = os.path.join(os.path.dirname(record["original_path"]), "cleaned.csv")
    save_cleaned(cleaned, cleaned_path)
    db.save_cleaning(current_app.config["DATABASE"], dataset_id, cleaned_path,
                     {"operations_applied": [{
                         "id": "remove_approved_anomalies",
                         "title": "Removed user-approved anomalous records",
                         "affected": summary["rows_removed"],
                         "detail": f"Removed {summary['rows_removed']} flagged record(s) "
                                   "after explicit user review; all other anomalies retained.",
                     }], **summary})
    return jsonify({
        "anomaly_removal": summary,
        "anomaly_review": assess_dataset(cleaned)["anomaly_review"],
        "cleaned_preview": preview_rows(cleaned, limit=100),
        "downloads": {
            "cleaned_csv": f"/api/datasets/{dataset_id}/download/cleaned.csv",
            "cleaned_xlsx": f"/api/datasets/{dataset_id}/download/cleaned.xlsx",
            "report_pdf": f"/api/datasets/{dataset_id}/download/report.pdf",
        },
    })


# --------------------------------------------------------------------------
# Downloads: cleaned dataset + PDF report (FR-40 to FR-45)
# --------------------------------------------------------------------------

@bp.route("/api/datasets/<dataset_id>/download/cleaned.csv")
def download_cleaned_csv(dataset_id):
    record, error = _cleaned_record(dataset_id)
    if error:
        return error
    return send_file(record["cleaned_path"], as_attachment=True,
                     download_name=_download_name(record, "cleaned.csv"))


@bp.route("/api/datasets/<dataset_id>/download/cleaned.xlsx")
def download_cleaned_xlsx(dataset_id):
    record, error = _cleaned_record(dataset_id)
    if error:
        return error
    import io

    df = load_dataset(record["cleaned_path"])
    return send_file(
        io.BytesIO(dataframe_to_excel_bytes(df)), as_attachment=True,
        download_name=_download_name(record, "cleaned.xlsx"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.route("/api/datasets/<dataset_id>/download/report.pdf")
def download_report(dataset_id):
    record, error = _load_record(dataset_id)
    if error:
        return error
    import io

    pdf = build_report_pdf(record["filename"], record["assessment"], record["cleaning"])
    return send_file(io.BytesIO(pdf), as_attachment=True,
                     download_name=_download_name(record, "quality_report.pdf"),
                     mimetype="application/pdf")


def _cleaned_record(dataset_id):
    record, error = _load_record(dataset_id)
    if error:
        return None, error
    if not record["cleaned_path"] or not os.path.exists(record["cleaned_path"]):
        return None, (jsonify(
            error="No cleaned dataset yet. Apply cleaning operations first."), 409)
    return record, None


def _download_name(record, suffix):
    base = os.path.splitext(secure_filename(record["filename"]))[0] or "dataset"
    return f"{base}_{suffix}"
