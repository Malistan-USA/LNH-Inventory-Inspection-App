import { apiDelete, apiGet, apiPost, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import {
  CATEGORIES, DIMENSIONAL, GRAPHICS, HANDLING_ROWS, ITEM_TYPES, LABEL_ITEMS, PARTIES, STATUS_BADGE,
} from "../spec-fields.js";

const tick = (v) => (v ? "☑" : "☐");
const val = (v) => (v === null || v === undefined || v === "" ? '<span class="muted">—</span>' : esc(v));

export async function specView(id) {
  const s = await apiGet(`/specs/${id}`);
  const certs = [s.cert_coc && "CoC", s.cert_coa && "CoA", s.cert_other && `Other: ${s.cert_other}`].filter(Boolean);

  const el = html(`<section>
    <div class="page-head">
      <div>
        <a href="#/specifications" class="back">← Specification Library</a>
        <h1>${esc(s.item_number)} <small>Rev ${esc(s.revision)}</small> ${STATUS_BADGE[s.status]}</h1>
        <p class="muted">${esc(s.item_description)}</p>
      </div>
      <div class="actions">
        ${s.pdf_path ? `<a class="button secondary" href="/api/specs/${s.id}/pdf" target="_blank">Open PDF</a>` : ""}
        ${isAdmin() ? `
          <a class="button" href="#/specifications/${s.id}/revise">New revision</a>
          <a class="button secondary" href="#/specifications/${s.id}/edit">Edit</a>
          ${s.status === "current" ? `<button class="secondary" data-act="retire">Retire</button>` : ""}
          <button class="danger" data-act="delete">Delete</button>` : ""}
      </div>
    </div>
    <p class="msg err"></p>

    <div class="sheet">
      <div class="card"><h3>General</h3><dl>
        <dt>Category</dt><dd>${esc(CATEGORIES[s.category])}</dd>
        <dt>Type of item</dt><dd>${val(ITEM_TYPES[s.item_type])}${s.item_type_other ? ` — ${esc(s.item_type_other)}` : ""}</dd>
        <dt>User department</dt><dd>${val(s.user_department)}</dd>
        <dt>Used by inspections</dt><dd>${s.times_used}</dd></dl></div>

      <div class="card"><h3>Material handling conditions</h3>
        <table class="grid"><thead><tr><th></th><th>Storage (@LNH)</th><th>Shipping (in transit)</th></tr></thead>
        <tbody>${HANDLING_ROWS.map(([k, label]) =>
          `<tr><td>${label}</td><td>${val(s[`storage_${k}`])}</td><td>${val(s[`shipping_${k}`])}</td></tr>`).join("")}
        </tbody></table></div>

      <div class="card"><h3>Material certification requirements</h3><dl>
        <dt>Certificate</dt><dd>${certs.length ? esc(certs.join(", ")) : '<span class="muted">None required</span>'}</dd>
        <dt>Info required</dt><dd class="pre">${val(s.cert_required_info)}</dd>
        <dt>App searches cert for</dt><dd>${s.cert_required_phrases.length
          ? s.cert_required_phrases.map((p) => `<code>${esc(p)}</code>`).join(" ") : '<span class="muted">—</span>'}</dd>
        <dt>Other docs needed</dt><dd>${val(s.other_docs_needed)}</dd></dl></div>

      <div class="card"><h3>Material label &amp; labeling requirements</h3>
        <ul class="checks">${LABEL_ITEMS.map(([k, label]) => `<li>${tick(s[k])} ${esc(label)}</li>`).join("")}</ul>
        ${s.label_other ? `<p><b>Other:</b> ${esc(s.label_other)}</p>` : ""}</div>

      <div class="card"><h3>Graphics, dimensions, sampling, packaging</h3><dl>
        <dt>Graphics</dt><dd>${val(GRAPHICS[s.graphics_req])}</dd>
        <dt>Dimensional</dt><dd>${val(DIMENSIONAL[s.dimensional_req])}</dd>
        <dt>AQL (C=0)</dt><dd>${val(s.aql)}</dd>
        <dt>Special packaging</dt><dd>${val(s.special_packaging)}</dd></dl></div>

      <div class="card"><h3>Technical / special inspection</h3>
        <table class="grid"><thead><tr><th>By</th><th>Required</th><th>Party name</th><th>Instructions</th></tr></thead>
        <tbody>${PARTIES.map(([n, label]) => `<tr><td>${label}</td><td>${tick(s[`party${n}_required`])}</td>
          <td>${val(s[`party${n}_name`])}</td><td>${val(s[`party${n}_instructions`])}</td></tr>`).join("")}</tbody></table></div>

      <div class="card full"><h3>Approved manufacturer info</h3>
        <table class="grid"><thead><tr><th>Manufacturer</th><th>Package size</th><th>Manufacturer's part no.</th>
          <th>Part # may have extra code after it</th><th>Revision level</th></tr></thead>
        <tbody>${s.approved_parts.length ? s.approved_parts.map((p) => `<tr><td>${esc(p.manufacturer)}</td>
          <td>${val(p.package_size)}</td><td><b>${esc(p.mfr_part_number)}</b></td>
          <td>${p.match_prefix ? `Yes (e.g. ${esc(p.mfr_part_number)}07)` : "No, exact match"}</td>
          <td>${val(p.revision_level)}</td></tr>`).join("")
          : `<tr><td colspan="5" class="muted">No approved parts yet — inspections can't find this spec</td></tr>`}
        </tbody></table></div>

      <div class="card full"><h3>Revision log</h3>
        <table class="grid clickable"><thead><tr><th>Rev</th><th>Status</th><th>Effective date</th><th>CCO No.</th>
          <th>Revised by</th><th>Summary of changes</th></tr></thead>
        <tbody>${s.revisions.map((r) => `<tr data-id="${r.id}" class="${r.id === s.id ? "selected" : ""}">
          <td>${esc(r.revision)}</td><td>${STATUS_BADGE[r.status]}</td><td>${val(r.effective_date)}</td>
          <td>${val(r.cco_number)}</td><td>${val(r.revised_by)}</td><td>${val(r.change_summary)}</td></tr>`).join("")}
        </tbody></table></div>
    </div></section>`);

  const msg = el.querySelector(".msg");
  el.querySelector(".sheet").addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (row) location.hash = `#/specifications/${row.dataset.id}`;
  });
  el.querySelector("[data-act=retire]")?.addEventListener("click", async () => {
    if (!confirm(`Retire ${s.item_number}? It will no longer be used for inspections (history is kept).`)) return;
    try { await apiPost(`/specs/${s.id}/retire`); location.reload(); } catch (err) { msg.textContent = err.message; }
  });
  el.querySelector("[data-act=delete]")?.addEventListener("click", async () => {
    if (!confirm(`Delete ${s.item_number} revision ${s.revision}? This cannot be undone.`)) return;
    try { await apiDelete(`/specs/${s.id}`); location.hash = "#/specifications"; } catch (err) { msg.textContent = err.message; }
  });
  return el;
}
