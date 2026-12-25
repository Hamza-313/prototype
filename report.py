"""PDF data-quality report generation (FR-42 to FR-45).

Uses ReportLab when available and falls back to a small built-in PDF writer
so report download still works in a minimal environment.
"""

import io
from datetime import datetime, timezone


def build_report_pdf(filename, assessment, cleaning=None):
    lines = _report_lines(filename, assessment, cleaning)
    try:
        return _reportlab_pdf(lines)
    except ImportError:
        return _simple_pdf(lines)


def _report_lines(filename, assessment, cleaning):
    score = assessment["score"]
    summary = assessment["summary"]
    lines = [
        ("title", "DataDoctor PK - Data Quality Report"),
        ("text", f"Dataset: {filename}"),
        ("text", f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"),
        ("heading", "Overall Data Quality Score"),
        ("text", f"{score['overall']:.1f} / 100  ({score['grade']})"),
    ]
    for name, value in score["dimensions"].items():
        lines.append(("text", f"  {name.title()}: {value:.1f} / 100"))
    lines.append(("heading", "How the score was calculated"))
    lines += [("text", f"  - {item}") for item in score["explanation"]]

    lines.append(("heading", "Dataset Summary"))
    lines += [
        ("text", f"  Rows: {summary['rows']}   Columns: {summary['columns']}"),
        ("text", f"  Missing cells: {summary['missing_cells']}"),
        ("text", f"  Duplicate records: {summary['duplicate_rows']}"),
        ("text", f"  Invalid values: {summary['invalid_cells']}"),
        ("text", f"  Inconsistent values: {summary['inconsistent_cells']}"),
        ("text", f"  Potential outlier cells: {summary['outlier_cells']}"),
    ]

    lines.append(("heading", "Detected Issues"))
    if assessment["issues"]:
        lines += [("text", f"  - {issue['message']}") for issue in assessment["issues"]]
    else:
        lines.append(("text", "  No data-quality issues were detected."))

    lines.append(("heading", "Column Profile"))
    for col in assessment["profile"]["columns"]:
        lines.append((
            "text",
            f"  {col['name']}: type={col['type']}, missing={col['missing']} "
            f"({col['missing_pct']}%), unique={col['unique']}",
        ))

    lines.append(("heading", "Cleaning Operations"))
    if cleaning and cleaning.get("operations_applied"):
        for op in cleaning["operations_applied"]:
            lines.append(("text", f"  - {op['detail']}"))
        after = cleaning["after"]["score"]["overall"]
        lines.append(("text", f"  Score after cleaning: {after:.1f} / 100 "
                               f"(improvement {cleaning['score_improvement']:+.1f})"))
        lines.append(("text", f"  Rows removed: {cleaning['rows_removed']}"))
    else:
        lines.append(("text", "  No cleaning operations have been applied yet."))

    lines.append(("text", ""))
    lines.append(("text", "Recommendations are suggestions generated from the detected "
                           "issues; please review them before relying on cleaned data."))
    return lines


def _reportlab_pdf(lines):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            title="DataDoctor PK - Data Quality Report")
    styles = getSampleStyleSheet()
    style_map = {"title": styles["Title"], "heading": styles["Heading2"], "text": styles["BodyText"]}
    story = []
    for kind, text in lines:
        if text == "":
            story.append(Spacer(1, 4 * mm))
        else:
            story.append(Paragraph(escape(text).replace("  ", "&nbsp;&nbsp;"), style_map[kind]))
    doc.build(story)
    return buffer.getvalue()


def _simple_pdf(lines):
    """Minimal single-font PDF writer (fallback when ReportLab is absent)."""
    text_lines = []
    for kind, text in lines:
        size = 16 if kind == "title" else 13 if kind == "heading" else 10
        text_lines.append((size, text))
    # Paginate at ~46 lines per page.
    pages = [text_lines[i:i + 46] for i in range(0, len(text_lines), 46)] or [[]]

    objects = []

    def add(obj):
        objects.append(obj if isinstance(obj, bytes) else obj.encode("latin-1", "replace"))
        return len(objects)

    font_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    content_ids = []
    for page in pages:
        stream = ["BT /F1 10 Tf 50 800 Td"]
        first = True
        for size, text in page:
            safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            safe = safe.encode("latin-1", "replace").decode("latin-1")
            if not first:
                stream.append("0 -16 Td")
            stream.append(f"/F1 {size} Tf ({safe}) Tj")
            first = False
        stream.append("ET")
        data = "\n".join(stream).encode("latin-1", "replace")
        content_ids.append(add(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"))
        page_ids.append(None)  # filled below, after Pages object exists

    kids = " ".join(f"{len(objects) + 2 + i} 0 R" for i in range(len(pages)))
    pages_id = add(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    for i, content_id in enumerate(content_ids):
        page_ids[i] = add(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        )
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    return bytes(out)
