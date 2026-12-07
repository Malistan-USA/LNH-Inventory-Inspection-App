// One specification revision, shown like the paper Specification Sheet (☑ = ticked on the sheet).
import { apiDelete, apiGet, apiPost, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import {
  ATTACHMENTS, DIMENSIONAL, GRAPHICS, HANDLING_ROWS, ITEM_TYPES, LABEL_ITEMS, PARTIES, STATUS_BADGE,
} from "../spec-fields.js";
import { when } from "../ui.js";

const tick = (v) => (v ? "☑" : "☐");
const val = (v) => (v === null || v === undefined || v === "" ? '<span class="muted">—</span>' : esc(v));
const box = (checked, label) => `<li>${tick(checked)} ${esc(label)}</li>`;

export async function specView(id) {
  const s = await apiGet(`/specs/${id}`);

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
      <div class="card"><h3>Specification sheet</h3><dl>
        <dt>Item No.</dt><dd><b>${esc(s.item_number)}</b></dd>
        <dt>Rev. No.</dt><dd>${esc(s.revision)}</dd>
        <dt>Total pages</dt><dd>${val(s.total_pages)}</dd>
        <dt>User Department</dt><dd>${val(s.user_department)}</dd>
        <dt>UOM</dt><dd>${val(s.uom)}</dd>
        <dt>Used by inspections</dt><dd>${s.times_used}</dd></dl></div>

      <div class="card"><h3>Material/Chemical Composition</h3>
        <ul class="checks">${box(s.confidential, "CONFIDENTIAL PROPERTY OF LNH")}</ul>
        <p class="pre">${val(s.composition)}</p>
        ${s.composition_note ? `<p><b>Note:</b> ${esc(s.composition_note)}</p>` : ""}</div>

      <div class="card"><h3>Material Handling Conditions</h3>
        <table class="grid"><thead><tr><th></th><th>Storage (@LNH)</th><th>Shipping (while in transit)</th></tr></thead>
        <tbody>${HANDLING_ROWS.map(([k, label]) =>
          `<tr><td>${label}</td><td>${val(s[`storage_${k}`])}</td><td>${val(s[`shipping_${k}`])}</td></tr>`).join("")}
        </tbody></table>
        <ul class="checks">${box(s.handling_none, "NO Material Handling Conditions Required")}</ul></div>

      <div class="card"><h3>Type of Item</h3>
        <ul class="checks">${ITEM_TYPES.map(([k, l]) => box(s.item_types.includes(k), l)).join("")}</ul>
        ${s.item_type_other ? `<p>${esc(s.item_type_other)}</p>` : ""}</div>

      <div class="card"><h3>Material Certification Requirements</h3>
        <ul class="checks">${box(s.cert_required === 1, "Certification/Documentation Required")}
          ${box(s.cert_required === 0, "NO Certification/Documentation Required")}</ul>
        <dl><dt>Must include</dt><dd class="pre">${val(s.cert_must_include)}</dd>
          <dt>Additional info</dt><dd class="pre">${val(s.cert_additional_info)}</dd></dl></div>

      <div class="card"><h3>Material Label &amp; Labeling Requirements</h3>
        <ul class="checks two">${LABEL_ITEMS.map(([k, label]) => box(s[k], label)).join("")}
          ${box(s.label_other, "Other Information, list below")}</ul>
        ${s.label_other_text ? `<p>${esc(s.label_other_text)}</p>` : ""}
        <ul class="checks">${box(s.label_na, "N/A")}</ul></div>

      <div class="card"><h3>List Attachments</h3>
        <ul class="checks">${ATTACHMENTS.map(([k, l]) => box(s[k], l)).join("")}
          ${box(s.att_other, `Other${s.att_other_text ? `: ${s.att_other_text}` : ""}`)}
          ${box(s.att_none, "NO Attachments")}</ul>
        ${s.att_total_pages ? `<p>Total pages attached: ${esc(s.att_total_pages)}</p>` : ""}</div>

      <div class="card"><h3>Graphics · Dimensional · Index value</h3>
        <div class="three-col">
          <ul class="checks">${GRAPHICS.map(([v, l]) => box(s.graphics_req === v, l)).join("")}</ul>
          <ul class="checks">${DIMENSIONAL.map(([v, l]) => box(s.dimensional_req === v, l)).join("")}</ul>
          <div><small class="muted">Index Value (AQLs)</small><div class="big-num">${val(s.aql)}</div></div>
        </div></div>

      <div class="card"><h3>Special Packaging Requirements</h3>
        <p>${val(s.special_packaging)}</p>
        <ul class="checks">${box(s.special_packaging_na, "N/A")}</ul></div>

      <div class="card"><h3>Technical/Special Inspection Requirements</h3>
        <table class="grid"><thead><tr><th>By</th><th>Party Name</th><th>Inspection Instructions</th></tr></thead>
        <tbody>${PARTIES.map(([n, label]) => `<tr><td>${tick(s[`party${n}_required`])} ${label}</td>
          <td>${val(s[`party${n}_name`])}</td><td>${val(s[`party${n}_instructions`])}</td></tr>`).join("")}</tbody></table>
        <ul class="checks">${box(s.parties_na, "N/A")}</ul></div>

      <div class="card full"><h3>Approved Manufacturer Info</h3>
        <table class="grid"><thead><tr><th>Manufacturer</th><th>Package Size</th><th>Manufacturer's Part No.</th>
          <th>Revision Level</th></tr></thead>
        <tbody>${s.approved_parts.length ? s.approved_parts.map((p) => `<tr><td>${esc(p.manufacturer)}</td>
          <td>${val(p.package_size)}</td><td><b>${esc(p.mfr_part_number)}</b></td><td>${val(p.revision_level)}</td></tr>`).join("")
          : `<tr><td colspan="4" class="muted">No approved parts yet — inspections can find this spec only by its item number</td></tr>`}
        </tbody></table></div>

      <div class="card full"><h3>Revision Log</h3>
        <table class="grid"><thead><tr><th>Revised By</th><th>Effective Date</th><th>CCO No.</th><th>Rev. No.</th>
          <th>Summary of Changes</th></tr></thead>
        <tbody>${s.revision_log.length ? s.revision_log.map((r) => `<tr><td>${val(r.revised_by)}</td>
          <td>${val(r.effective_date)}</td><td>${val(r.cco_number)}</td><td>${val(r.rev)}</td>
          <td>${val(r.summary)}</td></tr>`).join("") : `<tr><td colspan="5" class="muted">No entries</td></tr>`}
        </tbody></table></div>

      <div class="card full"><h3>Revisions in this app</h3>
        <table class="grid clickable"><thead><tr><th>Rev</th><th>Status</th><th>Added</th></tr></thead>
        <tbody>${s.revisions.map((r) => `<tr data-id="${r.id}" class="${r.id === s.id ? "selected" : ""}">
          <td>${esc(r.revision)}</td><td>${STATUS_BADGE[r.status]}</td><td>${esc(when(r.created_at))}</td></tr>`).join("")}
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
