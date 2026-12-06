// Add / edit / revise a specification (admin only).
//   mode "new"    -> empty form, POST /api/specs
//   mode "edit"   -> fix this revision in place, PUT /api/specs/:id
//   mode "revise" -> copy this revision into a NEW revision, POST /api/specs
import { apiGet, apiSendForm, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import {
  CATEGORIES, DIMENSIONAL, GRAPHICS, HANDLING_ROWS, ITEM_TYPES, LABEL_ITEMS, PARTIES,
} from "../spec-fields.js";

const options = (map, selected) =>
  `<option value=""></option>` + Object.entries(map)
    .map(([v, label]) => `<option value="${v}" ${v === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
const text = (name, s, attrs = "") => `<input name="${name}" value="${esc(s[name])}" ${attrs}>`;
const area = (name, s, rows = 2) => `<textarea name="${name}" rows="${rows}">${esc(s[name])}</textarea>`;
const check = (name, s, label) =>
  `<label class="check"><input type="checkbox" name="${name}" ${s[name] ? "checked" : ""}> ${esc(label)}</label>`;

export async function specForm({ mode, id }) {
  if (!isAdmin()) return html(`<section><h1>Admins only</h1><p>Only an admin can change specifications.</p></section>`);

  let s = { cert_required_phrases: [], approved_parts: [], category: "spec_only" };
  if (id) s = await apiGet(`/specs/${id}`);
  if (mode === "revise") {
    // Same content, new revision number and a new revision-log entry
    s = { ...s, revision: "", effective_date: "", cco_number: "", revised_by: "", change_summary: "", pdf_path: null };
  }

  const title = { new: "Add specification", edit: `Edit ${s.item_number} Rev ${s.revision}`,
                  revise: `New revision of ${s.item_number}` }[mode];

  const el = html(`<section>
    <a href="${id ? `#/specifications/${id}` : "#/specifications"}" class="back">← Back</a>
    <h1>${esc(title)}</h1>
    ${mode === "revise" ? `<p class="note">The current revision will become <b>Superseded</b> when you save. Change what's different in the new sheet.</p>` : ""}
    <form class="spec-form">
      <div class="card full"><h3>Specification sheet</h3>
        <div class="fields">
          <label>LNH Item No. * ${text("item_number", s, `required placeholder="55-0037" ${mode === "revise" ? "readonly" : ""}`)}</label>
          <label>Rev. No. * ${text("revision", s, 'required placeholder="01"')}</label>
          <label class="span2">Item description ${text("item_description", s)}</label>
          <label>User department ${text("user_department", s)}</label>
          <label>Category <select name="category">${options(CATEGORIES, s.category)}</select></label>
          <label>Type of item <select name="item_type">${options(ITEM_TYPES, s.item_type)}</select></label>
          <label>Other (mention) ${text("item_type_other", s)}</label>
          <label class="span2">Specification PDF ${s.pdf_path ? '<small class="muted">(a PDF is on file; choose a file only to replace it)</small>' : ""}
            <input type="file" name="pdf" accept="application/pdf"></label>
        </div></div>

      <div class="card full"><h3>Material handling conditions</h3>
        <table class="grid form-grid"><thead><tr><th></th><th>Storage (@LNH)</th><th>Shipping (while in transit)</th></tr></thead>
        <tbody>${HANDLING_ROWS.map(([k, label]) =>
          `<tr><td>${label}</td><td>${text(`storage_${k}`, s)}</td><td>${text(`shipping_${k}`, s)}</td></tr>`).join("")}
        </tbody></table></div>

      <div class="card full"><h3>Material certification requirements</h3>
        <div class="row">${check("cert_coc", s, "Certificate of Compliance (CoC)")}
          ${check("cert_coa", s, "Certificate of Analysis (CoA)")}</div>
        <div class="fields">
          <label class="span2">Other cert / doc needed ${text("cert_other", s)}</label>
          <label class="span2">Info required on certificate (as written on the sheet) ${area("cert_required_info", s, 3)}</label>
          <label class="span2">Words the app must find in the certificate — one per line
            <small class="muted">e.g. Tests=Pass, Accepted. The part # and lot # are always checked.</small>
            <textarea name="cert_required_phrases" rows="3">${esc(s.cert_required_phrases.join("\n"))}</textarea></label>
          <label class="span2">Other docs needed ${text("other_docs_needed", s)}</label>
        </div></div>

      <div class="card full"><h3>Material label &amp; labeling requirements</h3>
        <div class="check-grid">${LABEL_ITEMS.map(([k, label]) => check(k, s, label)).join("")}</div>
        <label>Other information on labels / labeling ${area("label_other", s)}</label></div>

      <div class="card full"><h3>Graphics, dimensions, sampling, packaging</h3>
        <div class="fields">
          <label>Graphics requirements <select name="graphics_req">${options(GRAPHICS, s.graphics_req)}</select></label>
          <label>Dimensional requirements <select name="dimensional_req">${options(DIMENSIONAL, s.dimensional_req)}</select></label>
          <label>AQL (C=0 sampling plan) ${text("aql", s, 'inputmode="decimal" placeholder="10.0"')}</label>
          <label class="span2">Special packaging requirements ${area("special_packaging", s)}</label>
        </div></div>

      <div class="card full"><h3>Technical / special inspection requirements</h3>
        <table class="grid form-grid"><thead><tr><th>By</th><th>Required</th><th>Party name</th><th>Inspection instructions</th></tr></thead>
        <tbody>${PARTIES.map(([n, label, hint]) => `<tr><td>${label}<br><small class="muted">${hint}</small></td>
          <td><input type="checkbox" name="party${n}_required" ${s[`party${n}_required`] ? "checked" : ""}></td>
          <td>${text(`party${n}_name`, s)}</td><td>${text(`party${n}_instructions`, s)}</td></tr>`).join("")}</tbody></table></div>

      <div class="card full"><h3>Approved manufacturer info</h3>
        <p class="muted">The app finds this spec by these part numbers. Tick "extra code" when the sheet says the
          number may be followed by a production code (e.g. VCP214 → VCP21407).</p>
        <table class="grid form-grid parts"><thead><tr><th>Manufacturer</th><th>Package size</th>
          <th>Manufacturer's part no.</th><th>Extra code allowed</th><th>Revision level</th><th></th></tr></thead>
          <tbody></tbody></table>
        <button type="button" class="secondary" data-act="add-part">+ Add manufacturer / part</button></div>

      <div class="card full"><h3>Revision log entry for this revision</h3>
        <div class="fields">
          <label>Effective date <input type="date" name="effective_date" value="${esc(s.effective_date)}"></label>
          <label>CCO No. ${text("cco_number", s)}</label>
          <label>Revised by ${text("revised_by", s)}</label>
          <label class="span2">Summary of changes ${area("change_summary", s)}</label>
        </div></div>

      <div class="form-actions">
        <button>${mode === "edit" ? "Save changes" : "Save specification"}</button>
        <p class="msg err"></p>
      </div>
    </form></section>`);

  const form = el.querySelector("form");
  const partsBody = el.querySelector(".parts tbody");

  function addPart(p = {}) {
    partsBody.append(html(`<table><tr>
      <td><input data-k="manufacturer" value="${esc(p.manufacturer)}"></td>
      <td><input data-k="package_size" value="${esc(p.package_size)}"></td>
      <td><input data-k="mfr_part_number" value="${esc(p.mfr_part_number)}"></td>
      <td><input type="checkbox" data-k="match_prefix" ${p.match_prefix ? "checked" : ""}></td>
      <td><input data-k="revision_level" value="${esc(p.revision_level)}"></td>
      <td><button type="button" class="link" data-act="remove-part">Remove</button></td></tr></table>`)
      .querySelector("tr"));
  }
  (s.approved_parts.length ? s.approved_parts : [{}]).forEach(addPart);

  el.querySelector("[data-act=add-part]").addEventListener("click", () => addPart());
  partsBody.addEventListener("click", (e) => {
    if (e.target.dataset.act === "remove-part") e.target.closest("tr").remove();
  });

  // Ticking a certificate box suggests the "spec + certificate" category
  for (const name of ["cert_coc", "cert_coa"]) {
    form.elements[name].addEventListener("change", (e) => {
      if (e.target.checked) form.elements.category.value = "spec_cert";
    });
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = {};
    for (const input of form.querySelectorAll("[name]")) {
      if (input.type === "file") continue;
      data[input.name] = input.type === "checkbox" ? input.checked : input.value;
    }
    data.cert_required_phrases = data.cert_required_phrases.split("\n");
    data.approved_parts = [...partsBody.rows].map((tr) => Object.fromEntries(
      [...tr.querySelectorAll("[data-k]")].map((i) => [i.dataset.k, i.type === "checkbox" ? i.checked : i.value])));

    const button = form.querySelector("button:not([type])");
    button.disabled = true;
    try {
      const saved = mode === "edit"
        ? await apiSendForm("PUT", `/specs/${id}`, data, { pdf: form.elements.pdf.files[0] })
        : await apiSendForm("POST", "/specs", data, { pdf: form.elements.pdf.files[0] });
      location.hash = `#/specifications/${saved.id}`;
    } catch (err) {
      el.querySelector(".msg").textContent = err.message;
      button.disabled = false;
    }
  });
  return el;
}
