# DataDoctor PK

**An AI-Assisted Data Quality Assessment and Automated Data Cleaning System**

DataDoctor PK is a web-based application that helps users identify, analyse and
improve the quality of structured datasets. Upload a CSV or Excel file and the
system profiles it, detects data-quality issues, calculates a 0–100 Data
Quality Score, recommends cleaning operations for your review, applies the
operations you approve to a working copy (your original file is never
modified), and lets you download the cleaned dataset and a PDF quality report.

Built from the SRS by **Hamza Naeem (F23BINFT1E02005)**.

## Features (mapped to the SRS)

| Area | What it does | SRS |
| --- | --- | --- |
| Upload & validation | CSV and `.xlsx` upload, 10 MB limit, corrupt/unsupported files rejected with a clear message, dataset preview | FR-01 – FR-05 |
| Profiling | Column names/types, missing and unique counts, mean/median/min/max/std for numeric columns | FR-06 – FR-10 |
| Quality assessment | Missing values, duplicate records, invalid email/phone/numeric/date formats, inconsistent categories (spaces/capitalisation), IQR outliers, Isolation Forest anomalies | FR-11 – FR-16, FR-26 |
| Quality score | 0–100 score: completeness 30%, validity 25%, consistency 20%, uniqueness 25%, with per-dimension scores and an explanation | FR-17 – FR-20, §6.4 |
| Recommendations | Rule-based, AI-assisted cleaning suggestions, each with a plain-language explanation; you approve or skip each one | FR-21 – FR-27 |
| Automated cleaning | Remove duplicates, median/mode imputation, text standardisation, numeric conversion, date standardisation, invalid email/phone handling, outlier capping — always on a copy | FR-28 – FR-34 |
| Dashboard | Score gauge, dimension bars, KPI cards, Plotly charts, before/after comparison | FR-35 – FR-39 |
| Export | Cleaned dataset as CSV or Excel, PDF data-quality report | FR-40 – FR-45 |
| History & privacy | SQLite processing history, delete uploads, originals preserved, nothing shared externally | §6.3, NFR-29 – NFR-31 |
| Optional login | Anyone can use the app as a guest; creating an account / logging in saves your history to your account (guest work from the same session is claimed on login). Passwords are stored only as salted hashes; saved datasets are private to their owner | §10 future enhancement, implemented |

## Tech stack (SRS §4.3)

- **Backend:** Python 3, Flask, Pandas, NumPy, scikit-learn (Isolation Forest), SQLite
- **Frontend:** HTML, CSS, JavaScript, Bootstrap 5, Plotly
- **Reports:** ReportLab (with a built-in fallback PDF writer)

## Run it locally

Requires Python 3.10+.

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Start the app
python run.py
```

Then open <http://127.0.0.1:5000> in your browser. Click
**“Try the sample dataset”** to see it work immediately on
`sample_data/messy_customers.csv`, a deliberately messy dataset with
duplicates, missing values, an invalid email, inconsistent city names, a
non-numeric age and an income outlier.

## Dashboard design

Refined mixed design: colourful purple-to-blue gradient hero (compact) with
the 1 Upload -> 2 See Score -> 3 Pick Fixes -> 4 Download stepper, clean
white cards on a soft lavender background, and a professional left sidebar
(Overview, Upload & Check, Issues, Cleaning, Anomaly Review, History,
Reports, Login). KPI cards (Datasets Checked, Rows Processed, Issues Found,
Fixes Applied) are aggregated from actual stored analysis via `GET
/api/stats` — guest session or the logged-in user's saved history, never
placeholder numbers. Teal semicircular Data Quality gauge, amber Issues
Resolved gauge, upload progress, toast notifications, cleaning confirmation
dialog, and searchable/paginated dataset preview tables. Fully responsive:
the sidebar collapses to an icon rail on tablet/mobile.

## Security configuration

- `SECRET_KEY` is read from the environment — there is **no hardcoded
  fallback**. In production (`FLASK_ENV=production`) the app refuses to start
  without it; locally an ephemeral random key is used and sessions reset on
  restart. See `.env.example`; never commit a real secret.
- **CSRF protection** (Flask-WTF) covers every state-changing request
  (upload, clean, delete, register, login, logout).
- Session cookies are **HttpOnly + SameSite=Lax**, and **Secure** (HTTPS
  only) in production, with HSTS and other security headers
  (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, CSP).
- Passwords are stored only as salted hashes; saved datasets are private to
  their owner; uploads are restricted to CSV/XLSX, capped at 10 MB, never
  executed, and originals are never modified.

## AI/ML evaluation

Isolation Forest is evaluated on a labelled synthetic anomaly dataset
(1,060 records, 60 injected anomalies) with a held-out test split:
**precision 1.0000, recall 0.7778, F1-score 0.8750** at contamination 0.05.
Reproduce with `python -m evaluation.evaluate_isolation_forest`; method,
sensitivity analysis and limitations are in
[`docs/AI_ML_EVALUATION.md`](docs/AI_ML_EVALUATION.md).

## Anomaly review (retain or remove)

Flagged anomalous records are listed in a review table and are **retained
by default**. The user ticks only the records they approve removing;
unselected anomalies stay, the original file is never changed, and the API
rejects any attempt to remove a record that is not currently flagged.
Anomalies are never deleted automatically.

## Cleaning preview

"Preview cleaning first" dry-runs the selected operations on a copy and
shows the predicted score, row count, issue counts and a sample of changed
cells — nothing is saved until the user presses Apply.

## Performance

Benchmarked at the SRS target size of **10,000 x 20**: load 0.06s,
profile+assess 2.46s (includes the one-time scikit-learn import),
cleaning preview 0.94s, apply cleaning 0.88s, export 0.08s — about
**4.4s total**. Reproduce with `python -m evaluation.benchmark`;
see `evaluation/BENCHMARK.md`.

## Run the tests

```bash
python -m unittest discover -s tests -v
```

## Project structure

```
DataDoctorPK/
├── run.py                  # entry point
├── requirements.txt
├── sample_data/
│   └── messy_customers.csv
├── app/
│   ├── __init__.py         # Flask app factory, error handling
│   ├── routes.py           # pages + REST API
│   ├── db.py               # SQLite metadata / history
│   ├── services/           # data processing, separate from the web layer
│   │   ├── dataset_io.py   # CSV/Excel reading, validation, preview
│   │   ├── profiling.py    # column types + statistics
│   │   ├── quality.py      # issue detection, scoring, recommendations
│   │   ├── cleaning.py     # approved cleaning operations
│   │   └── report.py       # PDF report generation
│   ├── templates/index.html
│   └── static/css/style.css, js/app.js
└── tests/
    ├── test_quality.py
    └── test_api.py
```

Uploaded files and the SQLite database are stored under `instance/`
(created automatically, excluded from git). Each upload keeps its original
file untouched next to its cleaned version.

## API summary

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/datasets` | Upload a CSV/XLSX file (multipart `file`) and assess it |
| `POST` | `/api/datasets/sample` | Assess the bundled sample dataset |
| `GET` | `/api/datasets/<id>` | Dataset, profile, issues, score, recommendations |
| `POST` | `/api/datasets/<id>/clean` | Apply approved operations: `{"operation_ids": [...]}` |
| `GET` | `/api/datasets/<id>/download/cleaned.csv` | Download cleaned CSV |
| `GET` | `/api/datasets/<id>/download/cleaned.xlsx` | Download cleaned Excel |
| `GET` | `/api/datasets/<id>/download/report.pdf` | Download PDF quality report |
| `POST` | `/api/auth/register` | Create an account (`name`, `email`, `password`) |
| `POST` | `/api/auth/login` | Log in (`email`, `password`) |
| `POST` | `/api/auth/logout` | Log out (continue as guest) |
| `GET` | `/api/auth/me` | Current logged-in user, or `null` for guests |
| `GET` | `/api/history` | Saved history for the logged-in user (empty for guests) |
| `DELETE` | `/api/datasets/<id>` | Delete a dataset and its files |

## Notes & limitations

- Datasets up to ~10,000 rows × 20 columns are the design target (NFR-03);
  uploads are capped at 10 MB.
- Recommendations are suggestions, not guaranteed corrections (NFR-27) —
  review them before applying, especially outlier capping and placeholder
  emails.
- User accounts are implemented as optional login (guest use + saved
  history). JSON/database sources and custom validation rules remain
  future enhancements from the SRS (§10).
