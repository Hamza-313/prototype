"use strict";

/* DataDoctor PK frontend: talks to the Flask REST API with fetch(). */

const $ = (id) => document.getElementById(id);
let currentDatasetId = null;

function setStatus(message, kind = "") {
  const el = $("status");
  el.textContent = message;
  el.className = "status " + kind;
  if (kind === "ok" || kind === "error") toast(message, kind);
}

function toast(message, kind = "info") {
  const area = $("toastArea");
  if (!area) return;
  const el = document.createElement("div");
  el.className = "toast-msg " + kind;
  el.textContent = (kind === "ok" ? "✓ " : kind === "error" ? "⚠ " : "") + message;
  area.appendChild(el);
  setTimeout(() => el.remove(), 5200);
}

function confirmDialog(title, text, yesLabel = "Apply fixes") {
  return new Promise((resolve) => {
    const dialog = $("confirmDialog");
    $("confirmTitle").textContent = title;
    $("confirmText").textContent = text;
    $("confirmYes").textContent = yesLabel;
    const done = (value) => { dialog.close(); resolve(value); };
    $("confirmYes").onclick = () => done(true);
    $("confirmNo").onclick = () => done(false);
    dialog.oncancel = () => resolve(false);
    dialog.showModal();
  });
}

/* KPI cards: real totals from stored analysis via /api/stats */
async function loadStats() {
  try {
    const { stats } = await api("/api/stats");
    $("kpiDatasets").textContent = stats.datasets_checked.toLocaleString();
    $("kpiRows").textContent = stats.rows_processed.toLocaleString();
    $("kpiIssues").textContent = stats.issues_found.toLocaleString();
    $("kpiFixes").textContent = stats.fixes_applied.toLocaleString();
  } catch { /* KPIs stay at last known values if stats cannot load */ }
}

/* Semicircular gauges (arc length 195) */
let currentIssueTotal = 0;
function setGauge(arcId, pct) {
  const arc = $(arcId);
  if (arc) arc.style.strokeDashoffset = String(195 * (1 - Math.max(0, Math.min(100, pct)) / 100));
}
function updateResolvedGauge(beforeIssues, afterIssues) {
  const resolved = Math.max(0, beforeIssues - afterIssues);
  const pct = beforeIssues ? (100 * resolved) / beforeIssues : 100;
  $("resolvedValue").textContent = pct.toFixed(1) + "%";
  $("resolvedNote").textContent = beforeIssues
    ? `${resolved} of ${beforeIssues} issues resolved`
    : "No issues were found";
  setGauge("resolvedGaugeArc", pct);
}
function issueTotal(summary) {
  return (summary.missing_cells || 0) + (summary.duplicate_rows || 0) +
         (summary.invalid_cells || 0) + (summary.inconsistent_cells || 0);
}

async function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  if (method !== "GET") {
    const token = document.querySelector('meta[name="csrf-token"]')?.content;
    options = { ...options, headers: { ...(options.headers || {}), "X-CSRFToken": token } };
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Request failed. Please try again.");
  return data;
}

/* ---------------- Upload ---------------- */

async function uploadFile(file) {
  if (!file) return;
  const name = file.name.toLowerCase();
  if (!name.endsWith(".csv") && !name.endsWith(".xlsx")) {
    setStatus("Unsupported file format. Please upload a .csv or .xlsx file.", "error");
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    setStatus("File is too large. Maximum upload size is 10 MB.", "error");
    return;
  }
  setStatus(`Uploading and assessing ${file.name}…`, "busy");
  const form = new FormData();
  form.append("file", file);
  try {
    const data = await uploadWithProgress(form, file.name);
    showResults(data);
    loadStats();
    setStatus("Assessment complete. Review the issues and recommendations below.", "ok");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    setTimeout(() => { $("uploadProgress").hidden = true; }, 600);
  }
}

function uploadWithProgress(form, filename) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/datasets");
    xhr.setRequestHeader("X-CSRFToken",
      document.querySelector('meta[name="csrf-token"]')?.content || "");
    const wrap = $("uploadProgress");
    wrap.hidden = false;
    $("uploadProgressText").textContent = `Uploading ${filename}…`;
    const setPct = (pct, label) => {
      $("uploadProgressBar").style.width = pct + "%";
      $("uploadProgressPct").textContent = Math.round(pct) + "%";
      $("uploadProgressBarWrap").setAttribute("aria-valuenow", String(Math.round(pct)));
      if (label) $("uploadProgressText").textContent = label;
    };
    setPct(0);
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) setPct((100 * e.loaded) / e.total);
    });
    xhr.upload.addEventListener("load", () =>
      setPct(100, `Analysing ${filename}…`));
    xhr.addEventListener("load", () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* handled below */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.error || "Upload failed. Please try again."));
    });
    xhr.addEventListener("error", () =>
      reject(new Error("Upload failed. Check your connection and try again.")));
    xhr.send(form);
  });
}

$("fileInput").addEventListener("change", (e) => uploadFile(e.target.files[0]));

const dropZone = $("dropZone");
["dragenter", "dragover"].forEach((event) =>
  dropZone.addEventListener(event, (e) => { e.preventDefault(); dropZone.classList.add("dragging"); }));
["dragleave", "drop"].forEach((event) =>
  dropZone.addEventListener(event, (e) => { e.preventDefault(); dropZone.classList.remove("dragging"); }));
dropZone.addEventListener("drop", (e) => uploadFile(e.dataTransfer.files[0]));
dropZone.addEventListener("click", (e) => {
  if (e.target === dropZone || e.target.classList.contains("drop-title")) $("fileInput").click();
});

$("sampleBtn").addEventListener("click", async () => {
  setStatus("Loading the sample dataset…", "busy");
  try {
    const data = await api("/api/datasets/sample", { method: "POST" });
    showResults(data);
    loadStats();
    setStatus("Sample dataset assessed. It contains duplicates, missing values, " +
              "invalid emails and inconsistent city names — try cleaning it.", "ok");
  } catch (err) {
    setStatus(err.message, "error");
  }
});

/* ---------------- Rendering results ---------------- */

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const tableState = {};
const PAGE_SIZE = 10;

function renderTable(table, preview) {
  const key = table.id === "cleanedTable" ? "cleaned" : "preview";
  tableState[key] = { table, preview, page: 1, query: "" };
  const search = $(key + "Search");
  if (search) {
    search.value = "";
    search.oninput = () => {
      tableState[key].query = search.value.trim().toLowerCase();
      tableState[key].page = 1;
      drawTable(key);
    };
  }
  $(key + "Prev").onclick = () => { tableState[key].page--; drawTable(key); };
  $(key + "Next").onclick = () => { tableState[key].page++; drawTable(key); };
  drawTable(key);
}

function drawTable(key) {
  const state = tableState[key];
  if (!state) return;
  const { table, preview } = state;
  const filtered = state.query
    ? preview.rows.filter((row) =>
        row.some((v) => String(v ?? "").toLowerCase().includes(state.query)))
    : preview.rows;
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  state.page = Math.max(1, Math.min(state.page, pages));
  const start = (state.page - 1) * PAGE_SIZE;
  const pageRows = filtered.slice(start, start + PAGE_SIZE);
  const head = "<thead><tr>" + preview.columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("") + "</tr></thead>";
  const body = "<tbody>" + (pageRows.length ? pageRows.map((row) =>
    "<tr>" + row.map((v) => v === null
      ? '<td class="missing">missing</td>'
      : `<td>${escapeHtml(v)}</td>`).join("") + "</tr>").join("")
    : `<tr><td colspan="${preview.columns.length}" class="text-muted">No rows match your search.</td></tr>`) + "</tbody>";
  table.innerHTML = head + body;
  $(key + "PageInfo").textContent = filtered.length
    ? `Showing ${start + 1}–${start + pageRows.length} of ${filtered.length} rows` +
      (state.query ? ` matching “${state.query}”` : "")
    : "No rows to show";
  $(key + "Prev").disabled = state.page <= 1;
  $(key + "Next").disabled = state.page >= pages;
  $(key + "PageNums").innerHTML = Array.from({ length: pages }, (_, i) =>
    `<button type="button" class="page-num ${i + 1 === state.page ? "active" : ""}" data-page="${i + 1}">${i + 1}</button>`).join("");
  $(key + "PageNums").querySelectorAll("[data-page]").forEach((btn) =>
    btn.addEventListener("click", () => { state.page = Number(btn.dataset.page); drawTable(key); }));
}

function showResults(data) {
  currentDatasetId = data.dataset.id;
  $("results").hidden = false;
  $("cleanedSection").hidden = true;
  $("datasetName").textContent = data.dataset.filename;
  $("datasetMeta").textContent =
    `${data.summary.rows} rows · ${data.summary.columns} columns · uploaded ${new Date(data.dataset.created_at).toLocaleString()}`;

  // Score + dimension bars (FR-17 to FR-20)
  $("scoreValue").textContent = data.score.overall.toFixed(1);
  setGauge("scoreGaugeArc", data.score.overall);
  currentIssueTotal = issueTotal(data.summary);
  updateResolvedGauge(currentIssueTotal, currentIssueTotal);
  $("scoreGrade").textContent = data.score.grade + " data quality";
  const weightPct = { completeness: 30, validity: 25, consistency: 20, uniqueness: 25 };
  $("dimensionBars").innerHTML =
    '<p class="text-muted small mb-2">Each part is scored out of 100. ' +
    'The % weight shows how much that part counts toward the final score ' +
    '(30 + 25 + 20 + 25 = 100%).</p>' +
    Object.entries(data.score.dimensions).map(([name, value]) => `
    <div class="dimension">
      <div class="label"><span>${escapeHtml(name[0].toUpperCase() + name.slice(1))} <small class="text-muted">(${weightPct[name]}% weight)</small></span><span>${value.toFixed(1)} / 100</span></div>
      <div class="bar"><div class="fill" style="width:${value}%"></div></div>
    </div>`).join("");
  $("scoreExplanation").innerHTML =
    data.score.explanation.map((line) => `<li>${escapeHtml(line)}</li>`).join("");

  // KPI cards
  const kpis = [
    ["Rows", data.summary.rows],
    ["Columns", data.summary.columns],
    ["Missing cells", data.summary.missing_cells],
    ["Duplicate records", data.summary.duplicate_rows],
    ["Invalid values", data.summary.invalid_cells],
    ["Potential outliers", data.summary.outlier_cells],
  ];
  $("kpiCards").innerHTML = kpis.map(([label, value]) => `
    <div class="col-6 col-lg-4"><div class="card-panel kpi">
      <div class="value">${value}</div><div class="label">${label}</div>
    </div></div>`).join("");

  drawCharts(data);
  renderTable($("previewTable"), data.preview);

  // Column profile (FR-06 to FR-10)
  $("profileTable").querySelector("tbody").innerHTML = data.profile.columns.map((col) => {
    const s = col.stats || {};
    const top = (col.top_values || []).map((t) => `${escapeHtml(t.value)} (${t.count})`).join(", ");
    const fmt = (v) => (v === undefined ? "–" : Number(v).toLocaleString());
    return `<tr><td><strong>${escapeHtml(col.name)}</strong></td><td>${escapeHtml(col.type)}</td>
      <td>${col.missing} (${col.missing_pct}%)</td><td>${col.unique}</td>
      <td>${fmt(s.mean)}</td><td>${fmt(s.median)}</td><td>${fmt(s.min)}</td>
      <td>${fmt(s.max)}</td><td>${fmt(s.std)}</td><td>${top || "–"}</td></tr>`;
  }).join("");

  // Issues (FR-16)
  $("issueList").innerHTML = data.issues.length
    ? data.issues.map((issue) => `<li>${escapeHtml(issue.message)}</li>`).join("")
    : '<li class="none">No data-quality issues were detected. This dataset looks clean.</li>';

  // Recommendations (FR-21 to FR-27): user reviews and approves each one.
  $("recommendationList").innerHTML = data.recommendations.length
    ? data.recommendations.map((rec) => `
      <label class="recommendation">
        <input type="checkbox" class="rec-checkbox" value="${escapeHtml(rec.id)}" checked>
        <span><span class="title">${escapeHtml(rec.title)}</span><br>
        <span class="why">${escapeHtml(rec.explanation)}</span></span>
        <span class="affected">${rec.affected} affected</span>
      </label>`).join("")
    : "<p class='text-muted'>No cleaning recommendations — nothing needs fixing.</p>";
  $("cleanBtn").disabled = !data.recommendations.length;
  $("previewBtn").disabled = !data.recommendations.length;
  $("cleaningPreview").hidden = true;
  renderAnomalyReview(data.anomaly_review);

  // Downloads (report is ready immediately; cleaned files after cleaning)
  $("reportBtn").href = `/api/datasets/${currentDatasetId}/download/report.pdf`;
  setDownloadEnabled(false);
  $("results").scrollIntoView({ behavior: "smooth", block: "start" });
}

function setDownloadEnabled(enabled) {
  for (const [id, suffix] of [["cleanedCsvBtn", "cleaned.csv"], ["cleanedXlsxBtn", "cleaned.xlsx"]]) {
    const btn = $(id);
    btn.classList.toggle("disabled", !enabled);
    btn.setAttribute("aria-disabled", String(!enabled));
    btn.href = enabled ? `/api/datasets/${currentDatasetId}/download/${suffix}` : "#";
  }
}

/* ---------------- Charts (Plotly, with a no-CDN fallback) ---------------- */

function drawCharts(data) {
  const missing = data.profile.columns.filter((c) => c.missing > 0);
  const issueEntries = Object.entries(data.issue_counts);
  const issueLabels = {
    missing: "Missing", duplicate: "Duplicates", invalid_format: "Invalid format",
    inconsistent: "Inconsistent", outlier: "Outliers", anomaly: "Anomalies",
  };

  if (window.Plotly) {
    const layout = { margin: { t: 10, r: 10, b: 60, l: 45 }, height: 240,
                     paper_bgcolor: "transparent", plot_bgcolor: "transparent" };
    Plotly.newPlot("missingChart",
      [{ x: missing.map((c) => c.name), y: missing.map((c) => c.missing),
         type: "bar", marker: { color: "#0e7c5b" } }],
      { ...layout, yaxis: { title: "Missing cells" } }, { responsive: true, displayModeBar: false });
    Plotly.newPlot("issueChart",
      [{ labels: issueEntries.map(([k]) => issueLabels[k] || k),
         values: issueEntries.map(([, v]) => v), type: "pie", hole: 0.45 }],
      layout, { responsive: true, displayModeBar: false });
    if (!missing.length) $("missingChart").innerHTML = "<p class='text-muted'>No missing values.</p>";
    if (!issueEntries.length) $("issueChart").innerHTML = "<p class='text-muted'>No issues detected.</p>";
  } else {
    $("missingChart").innerHTML = missing.length
      ? missing.map((c) => fallbackBar(c.name, c.missing, Math.max(...missing.map((m) => m.missing)))).join("")
      : "<p class='text-muted'>No missing values.</p>";
    $("issueChart").innerHTML = issueEntries.length
      ? issueEntries.map(([k, v]) => fallbackBar(issueLabels[k] || k, v,
          Math.max(...issueEntries.map(([, n]) => n)))).join("")
      : "<p class='text-muted'>No issues detected.</p>";
  }
}

function fallbackBar(label, value, max) {
  const width = max ? Math.max(2, (100 * value) / max) : 2;
  return `<div class="fallback-bar">${escapeHtml(label)}: <strong>${value}</strong>
          <div class="bar" style="width:${width}%"></div></div>`;
}

/* ---------------- Cleaning ---------------- */

$("selectAllBtn").addEventListener("click", () => {
  document.querySelectorAll(".rec-checkbox").forEach((box) => { box.checked = true; });
});

$("cleanBtn").addEventListener("click", async () => {
  const operationIds = [...document.querySelectorAll(".rec-checkbox:checked")].map((b) => b.value);
  if (!operationIds.length) {
    setStatus("Select at least one cleaning recommendation first.", "error");
    return;
  }
  const approved = await confirmDialog(
    "Apply selected cleaning?",
    `${operationIds.length} fix(es) will be applied to a copy of your dataset. ` +
    "Your original file stays unchanged, and anomalies are retained unless you approve removal in Anomaly Review.");
  if (!approved) {
    setStatus("Cleaning cancelled. Nothing was changed.", "");
    return;
  }
  $("cleanBtn").disabled = true;
  setStatus("Applying the selected cleaning operations to a working copy…", "busy");
  try {
    const data = await api(`/api/datasets/${currentDatasetId}/clean`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operation_ids: operationIds }),
    });
    showCleaned(data);
    setStatus("Cleaning complete. Your original file was not changed — download the cleaned dataset below.", "ok");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    $("cleanBtn").disabled = false;
  }
});

function showCleaned(data) {
  const { before, after } = data.cleaning;
  $("cleanedSection").hidden = false;
  const cells = [
    ["Quality score", before.score.overall.toFixed(1), after.score.overall.toFixed(1),
     `${data.cleaning.score_improvement >= 0 ? "+" : ""}${data.cleaning.score_improvement.toFixed(1)} points`],
    ["Rows", before.summary.rows, after.summary.rows,
     data.cleaning.rows_removed ? `${data.cleaning.rows_removed} removed` : "unchanged"],
    ["Missing cells", before.summary.missing_cells, after.summary.missing_cells, ""],
    ["Duplicate records", before.summary.duplicate_rows, after.summary.duplicate_rows, ""],
    ["Invalid values", before.summary.invalid_cells, after.summary.invalid_cells, ""],
    ["Inconsistent values", before.summary.inconsistent_cells, after.summary.inconsistent_cells, ""],
  ];
  $("comparison").innerHTML = cells.map(([label, b, a, delta]) => `
    <div class="cell"><div class="label">${label}</div>
      <div class="vals">${b} <span class="arrow">→</span> ${a}</div>
      ${delta ? `<div class="delta">${escapeHtml(delta)}</div>` : ""}</div>`).join("");
  $("appliedList").innerHTML =
    data.cleaning.operations_applied.map((op) => `<li>${escapeHtml(op.detail)}</li>`).join("");
  renderTable($("cleanedTable"), data.cleaned_preview);
  if (data.anomaly_review) renderAnomalyReview(data.anomaly_review);
  setGauge("scoreGaugeArc", after.score.overall);
  $("scoreValue").textContent = after.score.overall.toFixed(1);
  updateResolvedGauge(issueTotal(before.summary), issueTotal(after.summary));
  loadStats();
  setDownloadEnabled(true);
  $("cleanedSection").scrollIntoView({ behavior: "smooth", block: "start" });
}


/* -------- Cleaning preview (dry run, nothing saved) -------- */

$("previewBtn").addEventListener("click", async () => {
  const operationIds = [...document.querySelectorAll(".rec-checkbox:checked")].map((b) => b.value);
  if (!operationIds.length) {
    setStatus("Select at least one cleaning recommendation to preview.", "error");
    return;
  }
  $("previewBtn").disabled = true;
  setStatus("Previewing the selected fixes on a copy — nothing will be changed yet…", "busy");
  try {
    const { preview } = await api(`/api/datasets/${currentDatasetId}/clean/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operation_ids: operationIds }),
    });
    const changes = preview.sample_changed_rows.length
      ? preview.sample_changed_rows.map((row) =>
          `<li>Row ${row.row_number}: ` + Object.entries(row.changes).map(
            ([col, c]) => `${escapeHtml(col)}: ${escapeHtml(c.before ?? "∅")} → ${escapeHtml(c.after ?? "∅")}`
          ).join("; ") + "</li>").join("")
      : "<li>No cell values would change in the sampled rows.</li>";
    $("cleaningPreview").hidden = false;
    $("cleaningPreview").innerHTML = `
      <div class="alert alert-info mb-0">
        <strong>Preview only — nothing has been applied.</strong><br>
        Score ${preview.score_before.toFixed(1)} → <strong>${preview.score_after.toFixed(1)}</strong>
        (${preview.score_improvement >= 0 ? "+" : ""}${preview.score_improvement.toFixed(1)} points) ·
        Rows ${preview.rows_before} → ${preview.rows_after} ·
        Missing ${preview.summary_before.missing_cells} → ${preview.summary_after.missing_cells} ·
        Duplicates ${preview.summary_before.duplicate_rows} → ${preview.summary_after.duplicate_rows}
        <div class="mt-2"><strong>Sample of changes:</strong><ul class="mb-1">${changes}</ul></div>
        Happy with this? Press “Apply selected cleaning operations”.
      </div>`;
    setStatus("Preview ready. Nothing has been changed yet.", "ok");
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    $("previewBtn").disabled = false;
  }
});

/* -------- Anomaly review: retain by default -------- */

function renderAnomalyReview(review) {
  const section = $("anomalySection");
  if (!review || !review.records || !review.records.length) {
    section.hidden = true;
    return;
  }
  section.hidden = false;
  const columns = Object.keys(review.records[0].values);
  $("anomalyTable").innerHTML =
    `<thead><tr><th>Remove?</th><th>Row</th>${columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>` +
    "<tbody>" + review.records.map((record) => `
      <tr>
        <td><input type="checkbox" class="anomaly-checkbox" value="${record.row_index}"
                   aria-label="Approve removal of row ${record.row_number}"></td>
        <td>${record.row_number}</td>
        ${columns.map((c) => `<td>${escapeHtml(record.values[c] ?? "∅")}</td>`).join("")}
      </tr>`).join("") + "</tbody>";
  updateAnomalySelection();
  document.querySelectorAll(".anomaly-checkbox").forEach((box) =>
    box.addEventListener("change", updateAnomalySelection));
}

function updateAnomalySelection() {
  const total = document.querySelectorAll(".anomaly-checkbox").length;
  const selected = document.querySelectorAll(".anomaly-checkbox:checked").length;
  $("removeAnomaliesBtn").disabled = selected === 0;
  $("anomalySelectionNote").textContent = selected
    ? `${selected} selected for removal · ${total - selected} will be retained`
    : `All ${total} flagged record(s) will be retained`;
}

$("retainAllBtn").addEventListener("click", () => {
  document.querySelectorAll(".anomaly-checkbox").forEach((box) => { box.checked = false; });
  updateAnomalySelection();
  setStatus("All flagged anomalies will be retained. Nothing was removed.", "ok");
});

$("removeAnomaliesBtn").addEventListener("click", async () => {
  const rowIndices = [...document.querySelectorAll(".anomaly-checkbox:checked")]
    .map((b) => Number(b.value));
  if (!rowIndices.length) return;
  const approved = await confirmDialog(
    "Remove selected anomalies?",
    `Remove ${rowIndices.length} flagged record(s)? All unselected anomalies will be ` +
    "retained, and your original file stays unchanged.", "Remove selected");
  if (!approved) return;
  $("removeAnomaliesBtn").disabled = true;
  setStatus("Removing only the records you approved…", "busy");
  try {
    const data = await api(`/api/datasets/${currentDatasetId}/anomalies/remove`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ row_indices: rowIndices }),
    });
    showCleaned({
      cleaning: {
        before: data.anomaly_removal.before,
        after: data.anomaly_removal.after,
        rows_removed: data.anomaly_removal.rows_removed,
        score_improvement: data.anomaly_removal.score_improvement,
        operations_applied: [{
          detail: `Removed ${data.anomaly_removal.rows_removed} user-approved anomalous record(s); ` +
                  "all other flagged records were retained.",
        }],
      },
      cleaned_preview: data.cleaned_preview,
      anomaly_review: data.anomaly_review,
    });
    setStatus("Done. Only the approved anomalies were removed; the rest were retained.", "ok");
  } catch (err) {
    setStatus(err.message, "error");
    updateAnomalySelection();
  }
});

/* ---------------- History ---------------- */

$("historyBtn").addEventListener("click", async () => {
  const section = $("historySection");
  section.hidden = !section.hidden;
  if (section.hidden) return;
  try {
    const data = await api("/api/history");
    $("historyNote").innerHTML = data.guest
      ? 'You are using DataDoctor PK as a guest, so nothing is saved. ' +
        '<button class="btn btn-link btn-sm p-0 align-baseline" type="button" data-open-login>Log in to save your history</button>'
      : "These checks are saved to your account.";
    $("historyTable").querySelector("tbody").innerHTML = data.datasets.length
      ? data.datasets.map((d) => `<tr>
          <td>${escapeHtml(d.filename)}</td><td>${d.rows}</td><td>${d.columns}</td>
          <td>${d.quality_score?.toFixed(1) ?? "–"}</td>
          <td>${new Date(d.created_at).toLocaleString()}</td>
          <td>${d.has_cleaned ? "Yes" : "No"}</td>
          <td class="text-nowrap">
            <button class="btn btn-outline-primary btn-sm" data-open="${d.id}">Open</button>
            <button class="btn btn-outline-danger btn-sm" data-delete="${d.id}">Delete</button>
          </td></tr>`).join("")
      : `<tr><td colspan="7" class="text-muted">${data.guest ? "No saved history yet — log in and your checks will be saved here." : "No datasets processed yet."}</td></tr>`;
  } catch (err) {
    setStatus(err.message, "error");
  }
});

$("historyTable").addEventListener("click", async (e) => {
  const openId = e.target.dataset?.open;
  const deleteId = e.target.dataset?.delete;
  try {
    if (openId) {
      const data = await api(`/api/datasets/${openId}`);
      showResults(data);
      if (data.cleaning && data.cleaned_preview) {
        showCleaned({ cleaning: data.cleaning, cleaned_preview: data.cleaned_preview });
      }
    } else if (deleteId) {
      await api(`/api/datasets/${deleteId}`, { method: "DELETE" });
      e.target.closest("tr").remove();
      loadStats();
      setStatus("Dataset deleted.", "ok");
    }
  } catch (err) {
    setStatus(err.message, "error");
  }
});


/* ---------------- Optional login (guest use + saved history) ---------------- */

let currentUser = null;
let authMode = "login";

function renderAuthArea() {
  $("authArea").innerHTML = currentUser
    ? `<span class="auth-user">Hi, ${escapeHtml(currentUser.name)}</span>
       <button id="logoutBtn" class="btn btn-outline-light btn-sm" type="button">Log out</button>`
    : `<button id="loginBtn" class="btn btn-light btn-sm" type="button">Log in to save history</button>`;
  const loginBtn = $("loginBtn");
  if (loginBtn) loginBtn.addEventListener("click", () => openAuth("login"));
  const logoutBtn = $("logoutBtn");
  if (logoutBtn) logoutBtn.addEventListener("click", logout);
}

async function refreshAuth() {
  try {
    const data = await api("/api/auth/me");
    currentUser = data.user;
  } catch {
    currentUser = null;
  }
  renderAuthArea();
}

function openAuth(mode) {
  authMode = mode;
  const registering = mode === "register";
  $("authTitle").textContent = registering
    ? "Create your free account" : "Log in to save your history";
  $("nameField").hidden = !registering;
  $("authName").required = registering;
  $("authSubmit").textContent = registering ? "Create account" : "Log in";
  $("authToggle").textContent = registering
    ? "Already have an account? Log in" : "New here? Create an account";
  $("authPassword").autocomplete = registering ? "new-password" : "current-password";
  $("authError").textContent = "";
  const dialog = $("authDialog");
  if (!dialog.open) dialog.showModal();
}

$("authToggle").addEventListener("click", () =>
  openAuth(authMode === "login" ? "register" : "login"));
$("authCancel").addEventListener("click", () => $("authDialog").close());
document.addEventListener("click", (e) => {
  if (e.target.matches("[data-open-login]")) openAuth("login");
});

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    name: $("authName").value.trim(),
    email: $("authEmail").value.trim(),
    password: $("authPassword").value,
  };
  try {
    const data = await api(`/api/auth/${authMode === "register" ? "register" : "login"}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    currentUser = data.user;
    renderAuthArea();
    loadStats();
    $("authDialog").close();
    const claimed = data.claimed_datasets
      ? ` ${data.claimed_datasets} check(s) from this session were saved to your history.` : "";
    setStatus(data.message + claimed, "ok");
  } catch (err) {
    $("authError").textContent = err.message;
  }
});

async function logout() {
  try {
    const data = await api("/api/auth/logout", { method: "POST" });
    currentUser = null;
    renderAuthArea();
    loadStats();
    setStatus(data.message, "ok");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

/* Sidebar navigation */
document.querySelectorAll(".side-link[data-target]").forEach((link) => {
  link.addEventListener("click", () => {
    document.querySelectorAll(".side-link").forEach((l) => l.classList.remove("active"));
    link.classList.add("active");
    const target = $(link.dataset.target);
    if (!target) return;
    if (target.hidden || target.closest("[hidden]")) {
      toast("Upload or open a dataset first to see this section.", "info");
      $("overviewSection").scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  });
});
$("sideHistoryBtn").addEventListener("click", () => {
  document.querySelectorAll(".side-link").forEach((l) => l.classList.remove("active"));
  $("sideHistoryBtn").classList.add("active");
  if ($("historySection").hidden) $("historyBtn").click();
  $("historySection").scrollIntoView({ behavior: "smooth", block: "start" });
});

refreshAuth();
loadStats();
