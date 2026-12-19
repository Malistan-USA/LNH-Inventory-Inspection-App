// Everything that is held or unresolved, oldest first, so nothing is forgotten.
import { apiGet, esc, html } from "../api.js";
import { emptyRow, statusBadge } from "../ui.js";

// Nothing failed (yet): what is it waiting for? Inspections from before this page have no steps until re-checked.
const waiting = (r) => ({ needs_confirmation: "Waiting for your answer", hold_second_party: "Waiting for the QC / lab result",
  in_progress: "Waiting for setup (specification)" }[r.status] || `${r.discrepancy_type || "Problem found"} (press Re-run checks to see the steps)`);

export async function quarantine() {
  const rows = await apiGet("/receipts/open");
  const days = (ts) => Math.max(0, Math.floor((Date.now() - new Date(ts.replace(" ", "T"))) / 86400000));
  const el = html(`<section>
    <div class="page-head"><div><h1>Quarantine &amp; open items</h1>
      <p class="muted">Every item that is not released: on hold, in quarantine, or waiting for an answer. An item leaves this
        list when it passes, or when its final disposition is recorded.</p></div></div>
    <div class="card scroll-x"><table class="grid clickable">
      <thead><tr><th>#</th><th>Open</th><th>PO</th><th>Part # / lot</th><th class="num">Qty</th><th>Problem</th><th>Steps done</th><th>Status</th></tr></thead>
      <tbody>${rows.length ? rows.map((r) => `<tr data-id="${r.id}">
        <td><a href="#/receipts/${r.id}">${r.id}</a></td>
        <td>${days(r.created_at)} day${days(r.created_at) === 1 ? "" : "s"}</td><td>${esc(r.po_number)}</td>
        <td><b>${esc(r.part_number)}</b><br><small class="muted">Lot ${esc(r.lot_number || "-")}${r.item_number ? ` · ${esc(r.item_number)}` : ""}</small></td>
        <td class="num">${esc(r.physical_qty)}</td>
        <td>${esc(r.problems.join(", ") || waiting(r))}${r.capa_number ? `<br><code>${esc(r.capa_number)}</code>` : ""}</td>
        <td>${r.steps_total ? `${r.steps_done} of ${r.steps_total}` : "–"}</td>
        <td>${statusBadge(r.status, r.disposition)}</td></tr>`).join("") : emptyRow(8, "Nothing is open")}</tbody></table></div>
  </section>`);
  el.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (row && !e.target.closest("a")) location.hash = `#/receipts/${row.dataset.id}`;
  });
  return el;
}
