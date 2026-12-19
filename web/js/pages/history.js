// Every inspection, searchable by PO, part # or lot; filter by status. Photos show as thumbnails.
import { apiGet, esc, html } from "../api.js";
import { emptyRow, hashParams, STATUS, statusBadge, when } from "../ui.js";

export async function history() {
  const start = hashParams();
  const el = html(`<section>
    <div class="page-head"><div><h1>Inspections</h1>
      <p class="muted">Item history: every receipt with its photo and result.</p></div>
      <a class="button" href="#/new-inspection">+ New Inspection</a></div>
    <div class="card">
      <div class="toolbar">
        <input type="search" name="q" placeholder="Search PO, part #, lot or LNH item #" value="${esc(start.q || "")}">
        <select name="status"><option value="">All statuses</option>
          ${Object.entries(STATUS).map(([k, [label]]) => `<option value="${k}" ${k === start.status ? "selected" : ""}>${label}</option>`).join("")}
        </select>
      </div>
      <table class="grid clickable">
        <thead><tr><th></th><th>Date</th><th>PO</th><th>Part #</th><th>Lot</th><th>Qty</th><th>Spec</th>
          <th>Inspector</th><th>Status</th></tr></thead>
        <tbody></tbody>
      </table>
    </div></section>`);

  const q = el.querySelector("[name=q]");
  const status = el.querySelector("[name=status]");
  const tbody = el.querySelector("tbody");

  async function refresh() {
    const params = new URLSearchParams({ q: q.value.trim(), status: status.value });
    const rows = await apiGet(`/receipts?${params}`);
    tbody.innerHTML = rows.length ? rows.map((r) => `<tr data-id="${r.id}">
        <td>${r.has_photo ? `<img class="thumb" src="/api/receipts/${r.id}/file/photo" alt="" loading="lazy">` : ""}</td>
        <td>${esc(when(r.created_at))}</td><td>${esc(r.po_number)}</td><td><b>${esc(r.part_number)}</b></td>
        <td>${esc(r.lot_number || "-")}</td><td>${esc(r.physical_qty)}</td>
        <td>${r.item_number ? `${esc(r.item_number)} <small class="muted">Rev ${esc(r.revision)}</small>` : ""}</td>
        <td>${esc(r.inspector || "")}</td>
        <td>${statusBadge(r.status, r.disposition)}${r.discrepancy_type ? `<br><small class="muted">${esc(r.discrepancy_type)}</small>` : ""}</td></tr>`).join("")
      : emptyRow(9, "No inspections found");
  }

  let timer;
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(refresh, 250); });
  status.addEventListener("change", refresh);
  tbody.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (row) location.hash = `#/receipts/${row.dataset.id}`;
  });
  await refresh();
  return el;
}
