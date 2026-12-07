// Add / edit / revise a specification (admin only). The form has exactly the fields of the paper
// Specification Sheet (FQS-0024), in the same order. Choose the PDF and the app reads it and fills
// the form in (ticked boxes on the sheet are ticked here) - the admin checks it and saves.
//   mode "new"    -> empty form, POST /api/specs
//   mode "edit"   -> fix this revision in place, PUT /api/specs/:id
//   mode "revise" -> copy this revision into a NEW revision, POST /api/specs
import { apiGet, apiSendForm, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import {
  ATTACHMENTS, DIMENSIONAL, GRAPHICS, HANDLING_ROWS, ITEM_TYPES, LABEL_LEFT, LABEL_RIGHT, PARTIES,
} from "../spec-fields.js";

const text = (name, s, attrs = "") => `<input name="${name}" value="${esc(s[name])}" ${attrs}>`;
const area = (name, s, rows = 2, attrs = "") => `<textarea name="${name}" rows="${rows}" ${attrs}>${esc(s[name])}</textarea>`;
const check = (name, checked, label, attrs = "") =>
  `<label class="check"><input type="checkbox" name="${name}" ${checked ? "checked" : ""} ${attrs}> ${esc(label)}</label>`;
// A group of boxes where only one may be ticked (like the sheet's Graphics / Dimensional columns)
const oneOf = (name, options, value) => options.map(([v, label]) =>
  check(name, value === v, label, `value="${v}" data-one="${name}"`)).join("");

export async function specForm({ mode, id }) {
  if (!isAdmin()) return html(`<section><h1>Admins only</h1><p>Only an admin can change specifications.</p></section>`);

  let s = { approved_parts: [], revision_log: [], item_types: [], cert_required: null };
  if (id) s = await apiGet(`/specs/${id}`);
  if (mode === "revise") {
    // Same content, a new revision number; the revision log gets a new row for this revision
    s = { ...s, revision: "", pdf_path: null, revision_log: [...s.revision_log, {}] };
  }
  const title = { new: "Add specification", edit: `Edit ${s.item_number} Rev ${s.revision}`,
                  revise: `New revision of ${s.item_number}` }[mode];

  const el = html(`<section>
    <a href="${id ? `#/specifications/${id}` : "#/specifications"}" class="back">← Back</a>
    <h1>${esc(title)}</h1>
    ${mode === "revise" ? `<p class="note">The current revision will become <b>Superseded</b> when you save. Choose the new sheet's PDF to fill the form from it.</p>` : ""}
    <form class="spec-form">
      <div class="card full read-card">
        <h3>Specification sheet PDF</h3>
        <p class="muted small">Choose the PDF (scanned is fine). The app reads it and fills in the form below —
          about 10–15 seconds per scanned page. Then check every field against the sheet and save.
          ${s.pdf_path ? "A PDF is already on file; choose a file only to replace it." : ""}</p>
        <input type="file" name="pdf" accept="application/pdf">
        <div class="read-status"></div>
      </div>

      <div class="card full"><h3>Specification sheet</h3>
        <div class="fields">
          <label>LifeNet Health Item No. * ${text("item_number", s, `required placeholder="90-0001-01" ${mode === "revise" ? "readonly" : ""}`)}</label>
          <label>Rev. No. * ${text("revision", s, 'required placeholder="10"')}</label>
          <label>Total no. of pages <small class="muted">(excl. Receiving Inspection Log)</small> ${text("total_pages", s)}</label>
          <label>User Department ${text("user_department", s)}</label>
          <label class="span2">Item Description ${text("item_description", s)}</label>
          <label>UOM <small class="muted">(Receiving Inspection Log)</small> ${text("uom", s, 'placeholder="EA"')}</label>
        </div></div>

      <div class="card full"><h3>Material/Chemical Composition</h3>
        ${check("confidential", s.confidential, "Item is considered CONFIDENTIAL PROPERTY OF LNH")}
        <div class="fields">
          <label class="span4">Composition ${area("composition", s, 3)}</label>
          <label class="span4">Note ${area("composition_note", s, 1)}</label>
        </div></div>

      <div class="card"><h3>Material Handling Conditions</h3>
        <table class="grid form-grid"><thead><tr><th></th><th>Storage (@LNH)</th><th>Shipping (while in transit)</th></tr></thead>
        <tbody>${HANDLING_ROWS.map(([k, label]) =>
          `<tr><td>${label}</td><td>${text(`storage_${k}`, s)}</td><td>${text(`shipping_${k}`, s)}</td></tr>`).join("")}
        </tbody></table>
        ${check("handling_none", s.handling_none, "NO Material Handling Conditions Required")}</div>

      <div class="card"><h3>Type of Item</h3>
        <div class="check-grid">${ITEM_TYPES.map(([k, label]) =>
          check("item_types", s.item_types.includes(k), label, `value="${k}"`)).join("")}</div>
        <label>Other (mention) ${text("item_type_other", s)}</label></div>

      <div class="card full"><h3>Material Certification Requirements</h3>
        <div class="row">${oneOf("cert_required", [["yes", "Certification/Documentation Required"],
                                                  ["no", "NO Certification/Documentation Required"]],
                                  s.cert_required === 1 || s.cert_required === true ? "yes"
                                    : s.cert_required === 0 || s.cert_required === false ? "no" : null)}</div>
        <div class="fields">
          <label class="span2">If certificate is required, it must include <small class="muted">(one per line)</small>
            ${area("cert_must_include", s, 3)}</label>
          <label class="span2">Additional Information Required <small class="muted">(one per line, e.g. <code>pH: 8.0 +/- 0.2</code> —
            the app checks each result on the certificate)</small> ${area("cert_additional_info", s, 3)}</label>
        </div></div>

      <div class="card"><h3>Material Label &amp; Labeling Requirements</h3>
        <div class="check-grid">${LABEL_LEFT.map(([k, l]) => check(k, s[k], l)).join("")}
          ${LABEL_RIGHT.map(([k, l]) => check(k, s[k], l)).join("")}</div>
        ${check("label_other", s.label_other, "Other Information (on labels or in labeling like prod. inserts), list below:")}
        ${area("label_other_text", s, 2)}
        ${check("label_na", s.label_na, "N/A")}</div>

      <div class="card"><h3>List Attachments</h3>
        <div class="check-grid">${ATTACHMENTS.map(([k, l]) => check(k, s[k], l)).join("")}
          ${check("att_other", s.att_other, "Other (list below)")}</div>
        ${area("att_other_text", s, 1)}
        <div class="fields"><label>Total pages attached ${text("att_total_pages", s)}</label></div>
        ${check("att_none", s.att_none, "NO Attachments")}</div>

      <div class="card full"><div class="three-col">
        <div><h3>Graphics Requirements</h3>${oneOf("graphics_req", GRAPHICS, s.graphics_req)}</div>
        <div><h3>Dimensional Requirements</h3>${oneOf("dimensional_req", DIMENSIONAL, s.dimensional_req)}</div>
        <div><h3>Index Value (associated AQLs)</h3>${text("aql", s, 'inputmode="decimal" placeholder="2.5"')}</div>
      </div></div>

      <div class="card full"><h3>Special Packaging Requirements</h3>
        ${area("special_packaging", s, 2)}
        ${check("special_packaging_na", s.special_packaging_na, "N/A")}</div>

      <div class="card full"><h3>Technical/Special Inspection Requirements</h3>
        <table class="grid form-grid"><thead><tr><th>By</th><th>Party Name</th><th>Inspection Instructions</th></tr></thead>
        <tbody>${PARTIES.map(([n, label]) => `<tr>
          <td>${check(`party${n}_required`, s[`party${n}_required`], label)}</td>
          <td>${text(`party${n}_name`, s)}</td><td>${text(`party${n}_instructions`, s)}</td></tr>`).join("")}</tbody></table>
        ${check("parties_na", s.parties_na, "N/A")}</div>

      <div class="card full"><h3>Approved Manufacturer Info</h3>
        <p class="muted small">The app finds this spec by these part numbers (and by the LNH item number).</p>
        <table class="grid form-grid parts"><thead><tr><th>Manufacturer</th><th>Package Size</th>
          <th>Manufacturer's Part No.</th><th>Revision Level</th><th></th></tr></thead><tbody></tbody></table>
        <button type="button" class="secondary" data-act="add-part">+ Add manufacturer</button></div>

      <div class="card full"><h3>Revision Log</h3>
        <table class="grid form-grid revlog"><thead><tr><th>Revised By</th><th>Effective Date</th><th>CCO No.</th>
          <th>Rev. No.</th><th>Summary of Changes</th><th></th></tr></thead><tbody></tbody></table>
        <button type="button" class="secondary" data-act="add-rev">+ Add row</button></div>

      <div class="form-actions">
        <button>${mode === "edit" ? "Save changes" : "Save specification"}</button>
        <p class="msg err"></p>
      </div>
    </form></section>`);

  const form = el.querySelector("form");
  const partsBody = el.querySelector(".parts tbody");
  const revBody = el.querySelector(".revlog tbody");

  function addPart(p = {}) {
    partsBody.append(html(`<table><tr>
      <td><input data-k="manufacturer" value="${esc(p.manufacturer)}"></td>
      <td><input data-k="package_size" value="${esc(p.package_size)}"></td>
      <td><input data-k="mfr_part_number" value="${esc(p.mfr_part_number)}"></td>
      <td><input data-k="revision_level" value="${esc(p.revision_level)}"></td>
      <td><button type="button" class="link" data-act="remove">Remove</button></td></tr></table>`).querySelector("tr"));
  }
  function addRev(r = {}) {
    revBody.append(html(`<table><tr>
      <td><input data-k="revised_by" value="${esc(r.revised_by)}"></td>
      <td><input type="date" data-k="effective_date" value="${esc(r.effective_date)}"></td>
      <td><input data-k="cco_number" value="${esc(r.cco_number)}"></td>
      <td><input data-k="rev" value="${esc(r.rev)}" size="4"></td>
      <td><input data-k="summary" value="${esc(r.summary)}"></td>
      <td><button type="button" class="link" data-act="remove">Remove</button></td></tr></table>`).querySelector("tr"));
  }
  const fillTable = (body, rows, add) => { body.innerHTML = ""; (rows.length ? rows : [{}]).forEach(add); };
  fillTable(partsBody, s.approved_parts, addPart);
  fillTable(revBody, s.revision_log, addRev);

  el.querySelector("[data-act=add-part]").addEventListener("click", () => addPart());
  el.querySelector("[data-act=add-rev]").addEventListener("click", () => addRev());
  form.addEventListener("click", (e) => {
    if (e.target.dataset.act === "remove") e.target.closest("tr").remove();
  });
  // "Only one of" groups behave like the sheet: ticking one unticks the others
  form.addEventListener("change", (e) => {
    const group = e.target.dataset.one;
    if (group && e.target.checked) {
      form.querySelectorAll(`[data-one="${group}"]`).forEach((b) => { if (b !== e.target) b.checked = false; });
    }
    e.target.classList?.remove("auto");
  });

  // ---------------------------------------------------------------- read the PDF and fill the form
  const status = el.querySelector(".read-status");
  form.elements.pdf.addEventListener("change", async () => {
    const file = form.elements.pdf.files[0];
    if (!file) return;
    status.className = "read-status note";
    status.innerHTML = `<span class="spinner"></span> Reading <b>${esc(file.name)}</b>… (scans take about 10–15 s per page)`;
    try {
      const data = await apiSendForm("POST", "/read/spec", {}, { file });
      const filled = fill(data);
      const warnings = (data.warnings || []).map((w) => `<br>⚠ ${esc(w)}`).join("");
      if (!filled) {
        status.className = "read-status note bad-note";
        status.innerHTML = `Nothing could be filled from this PDF — please fill the form by hand.${warnings}`;
        return;
      }
      status.className = "read-status note ok-note";
      status.innerHTML = `✔ Filled ${filled} fields from the PDF (${data.engine === "claude" ? "read by Claude" : "read on the server"}).
        <b>Check every field against the sheet</b> — fields filled from the PDF are highlighted.${warnings}`;
    } catch (err) {
      status.className = "read-status note bad-note";
      status.textContent = `Could not read the PDF: ${err.message}. You can still fill the form by hand.`;
    }
  });

  function fill(d) {
    let n = 0;
    const mark = (input) => { input.classList.add("auto"); n += 1; };
    for (const input of form.querySelectorAll("[name]")) {
      const name = input.name;
      if (input.type === "file" || !(name in d)) continue;
      if (name === "item_number" && mode === "revise") continue;
      const v = d[name];
      if (input.dataset.one) {
        const want = name === "cert_required" ? (v === true ? "yes" : v === false ? "no" : null) : v;
        input.checked = input.value === want;
        if (input.checked) mark(input.closest("label"));
      } else if (name === "item_types") {
        input.checked = (v || []).includes(input.value);
        if (input.checked) mark(input.closest("label"));
      } else if (input.type === "checkbox") {
        input.checked = !!v;
        if (v) mark(input.closest("label"));
      } else if (v !== null && v !== undefined && v !== "") {
        input.value = v;
        mark(input);
      }
    }
    if (d.approved_parts?.length) { fillTable(partsBody, d.approved_parts, addPart); n += d.approved_parts.length; }
    if (d.revision_log?.length) { fillTable(revBody, d.revision_log, addRev); n += d.revision_log.length; }
    form.querySelectorAll(".parts input, .revlog input").forEach((i) => { if (i.value) i.classList.add("auto"); });
    return n;
  }

  // ---------------------------------------------------------------- save
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = { item_types: [], cert_required: null, graphics_req: null, dimensional_req: null };
    for (const input of form.querySelectorAll("[name]")) {
      if (input.type === "file") continue;
      if (input.dataset.one) {
        if (input.checked) data[input.name] = input.name === "cert_required" ? input.value === "yes" : input.value;
      } else if (input.name === "item_types") {
        if (input.checked) data.item_types.push(input.value);
      } else {
        data[input.name] = input.type === "checkbox" ? input.checked : input.value;
      }
    }
    const rows = (body) => [...body.rows].map((tr) => Object.fromEntries(
      [...tr.querySelectorAll("[data-k]")].map((i) => [i.dataset.k, i.value])));
    data.approved_parts = rows(partsBody);
    data.revision_log = rows(revBody);

    const button = form.querySelector(".form-actions button");
    button.disabled = true;
    try {
      const pdf = form.elements.pdf.files[0];
      const saved = mode === "edit"
        ? await apiSendForm("PUT", `/specs/${id}`, data, { pdf })
        : await apiSendForm("POST", "/specs", data, { pdf });
      location.hash = `#/specifications/${saved.id}`;
    } catch (err) {
      el.querySelector(".msg").textContent = err.message;
      button.disabled = false;
    }
  });
  return el;
}
