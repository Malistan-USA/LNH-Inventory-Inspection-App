import { apiGet, esc, html } from "../api.js";
import { currentUser } from "../auth.js";
import { emptyRow, statusBadge, when } from "../ui.js";

// Today's numbers, the hold lists, and a quick search.
export async function dashboard() {
  const d = await apiGet("/receipts/summary");
  const c = d.counts;
  const tile = (n, label, cls, status) =>
    `<a class="tile ${cls}" href="#/history?status=${status || ""}"><b>${n || 0}</b><span>${label}</span></a>`;

  const list = (rows, title, hint, extra = (r) => "") => `
    <div class="card">
      <div class="card-head"><h3>${title}</h3><span class="count">${rows.length}</span></div>
      ${hint ? `<p class="muted small">${hint}</p>` : ""}
      <table class="grid clickable compact"><tbody>
        ${rows.length ? rows.map((r) => `<tr data-id="${r.id}">
            <td><b>${esc(r.part_number)}</b><br><small class="muted">PO ${esc(r.po_number)} · Lot ${esc(r.lot_number || "-")}</small></td>
            <td>${extra(r)}</td><td class="right muted small">${when(r.created_at)}</td></tr>`).join("")
          : emptyRow(3, "Nothing here")}
      </tbody></table></div>`;

  const el = html(`<section>
    <div class="page-head">
      <div><h1>Good ${new Date().getHours() < 12 ? "morning" : new Date().getHours() < 18 ? "afternoon" : "evening"}, ${esc(currentUser().name.split(" ")[0])}</h1>
        <p class="muted">Receiving inspections for ${esc(d.today)}</p></div>
      <div class="actions">
        <form class="search"><input name="q" type="search" placeholder="Search PO, part # or lot…"></form>
        <a class="button big" href="#/new-inspection">+ New Inspection</a>
      </div>
    </div>

    <div class="tiles">
      ${tile(d.total_today, "Inspected today", "plain", "")}
      ${tile(c.passed, "Passed", "ok", "passed")}
      ${tile(c.discrepancy, "Discrepancies", "bad", "discrepancy")}
      ${tile((c.hold_capa || 0) + (c.hold_certificate || 0) + (c.hold_second_party || 0), "On hold", "warn", "")}
      ${tile((c.needs_confirmation || 0) + (c.in_progress || 0), "Need your attention", "info", "needs_confirmation")}
    </div>

    <div class="dash-grid">
      ${list(d.needs_attention, "Needs your attention", "Answer the open questions or fix setup, then the result is final.",
             (r) => statusBadge(r.status))}
      ${list(d.hold_certificate, "Waiting for certificate", "Upload the certificate when the vendor emails it.")}
      ${list(d.hold_capa, "On hold: CAPA", "", (r) => r.capa_number ? `<code>${esc(r.capa_number)}</code>` : `<span class="badge bad">No CAPA # yet</span>`)}
      ${list(d.hold_second_party, "On hold: 2nd party", "Enter the result when QC / the lab reports back.")}
    </div>

    <div class="card">
      <div class="card-head"><h3>Today's inspections</h3><a href="#/history">All inspections →</a></div>
      <table class="grid clickable">
        <thead><tr><th>Time</th><th>PO</th><th>Part #</th><th>Lot</th><th>Spec</th><th>Inspector</th><th>Status</th></tr></thead>
        <tbody>${d.recent.length ? d.recent.map((r) => `<tr data-id="${r.id}">
          <td>${when(r.created_at)}</td><td>${esc(r.po_number)}</td><td><b>${esc(r.part_number)}</b></td>
          <td>${esc(r.lot_number || "-")}</td><td>${esc(r.item_number || "")}</td><td>${esc(r.inspector || "")}</td>
          <td>${statusBadge(r.status)}</td></tr>`).join("") : emptyRow(7, "No inspections yet today")}</tbody>
      </table>
    </div>

    <p class="muted small center">Library: ${d.library.specs} current specifications · ${d.library.certs} certificates ·
      ${d.library.receipts} inspections on record</p>
  </section>`);

  el.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (row) location.hash = `#/receipts/${row.dataset.id}`;
  });
  el.querySelector(".search").addEventListener("submit", (e) => {
    e.preventDefault();
    location.hash = `#/history?q=${encodeURIComponent(e.target.q.value.trim())}`;
  });
  return el;
}
