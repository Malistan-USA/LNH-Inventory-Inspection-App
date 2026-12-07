// New Inspection.
// 1. The inspector chooses the packing slip, the item photo (and the certificate if there is one).
//    Each file is read as soon as it is chosen (OCR for scans) and fills in the item details:
//      packing slip -> PO, the item's line (part #, lot, expiry, qty ordered / shipped)
//      photo        -> part #, lot, expiry, date of manufacture, "Sterile", description
//      certificate  -> part #, lot, test results (checked against the spec when the checks run)
//    A value the inspector typed is never overwritten; filled values are marked with where they came from.
// 2. The inspector checks the details, counts the quantity and ticks what they see.
// 3. "Run checks" - the app finds the spec and certificate by part # + lot # and runs every check.
import { apiGet, apiSendForm, esc, html } from "../api.js";
import { LABEL_ITEMS } from "../spec-fields.js";
import { statusBadge, when } from "../ui.js";

const SOURCE = { slip: "from packing slip", photo: "from photo", cert: "from certificate" };

export async function inspectionForm() {
  const [vendors, buyers, engine] = await Promise.all([apiGet("/vendors"), apiGet("/buyers"), apiGet("/read/engine")]);
  const opts = (list) => `<option value="">—</option>` +
    list.map((x) => `<option value="${x.id}">${esc(x.name)}${x.email ? ` (${esc(x.email)})` : ""}</option>`).join("");
  const field = (label, name, attrs = "") => `<label>${label} <input name="${name}" ${attrs}><small class="hint" data-for="${name}"></small></label>`;

  const el = html(`<section>
    <div class="page-head"><div><h1>New Inspection</h1>
      <p class="muted">Choose the packing slip and the item photo — the app reads them and fills in the details.
        Check what it filled, count the items, and run the checks.</p></div>
      <span class="badge ${engine.engine === "claude" ? "info" : "muted"}" title="Where documents are read">
        ${engine.engine === "claude" ? "Documents read by Claude" : "Documents read on this computer"}</span></div>
    <div class="inspect-layout">
      <form class="inspect-form" autocomplete="off">
        <div class="card">
          <h3><span class="step-no">1</span> Documents</h3>
          <div class="doc-grid">
            <div class="doc">
              <b>Packing slip</b>
              <input type="file" name="packing_slip" accept="application/pdf">
              <div class="doc-status slip-status muted small">PDF, scanned is fine.</div>
            </div>
            <div class="doc">
              <b>Item photo</b> <small class="muted">(the label)</small>
              <input type="file" name="photo" accept="image/*">
              <div class="photo-preview hidden"><img alt="photo preview"></div>
              <div class="doc-status photo-status muted small">The label is read: part #, lot, dates, description.</div>
            </div>
            <div class="doc cert-row">
              <b>Certificate</b> <small class="muted cert-hint">(if the spec needs one and it's not on file)</small>
              <input type="file" name="certificate" accept="application/pdf">
              <div class="doc-status cert-status muted small"></div>
            </div>
          </div>
          <div class="slip-lines hidden">
            <p class="small"><b>Items on the packing slip</b> — pick the one you are inspecting:</p>
            <table class="grid compact"><thead><tr><th></th><th>Part #</th><th>Description</th><th>Lot</th>
              <th>Expiry</th><th class="num">Ordered</th><th class="num">Shipped</th></tr></thead><tbody></tbody></table>
          </div>
        </div>

        <div class="card">
          <h3><span class="step-no">2</span> Item details</h3>
          <div class="fields">
            ${field("PO number *", "po_number", 'required placeholder="4500…"')}
            ${field("Part number *", "part_number", 'required placeholder="mfr part # or LNH item #" class="upper"')}
            ${field("Lot number", "lot_number", 'class="upper"')}
            ${field("Physical quantity * <small class=\"muted\">(your count)</small>", "physical_qty", 'type="number" min="0" required')}
            ${field("Expiration date", "expiration_date", 'type="date"')}
            ${field("Date of manufacture <small class=\"muted\">(optional)</small>", "manufacture_date", 'type="date"')}
            ${field("Qty ordered (slip)", "slip_qty_ordered", 'type="number" min="0"')}
            ${field("Qty shipped (slip)", "slip_qty_shipped", 'type="number" min="0"')}
            <fieldset class="span2"><legend>Sterile</legend>
              <label class="check"><input type="radio" name="sterile" value="yes"> Yes, "Sterile" on label</label>
              <label class="check"><input type="radio" name="sterile" value="no"> No</label>
              <label class="check"><input type="radio" name="sterile" value="na" checked> N/A</label>
              <small class="hint" data-for="sterile"></small>
            </fieldset>
            <input type="hidden" name="chosen_item_number">
          </div>
          <p class="muted small">Highlighted fields were filled from the documents — check them. Your count is compared with <b>shipped</b>.</p>
        </div>

        <div class="card">
          <h3><span class="step-no">3</span> What you see</h3>
          <div class="physical">
            <label class="check danger-check"><input type="checkbox" name="damaged"> Item or packaging is <b>damaged</b></label>
            <label class="check handling-row hidden"><input type="checkbox" name="handling_ok">
              <span>Received in the required handling condition: <b class="handling-text"></b></span></label>
            <label class="check desc-row hidden"><input type="checkbox" name="label_desc_ok">
              <span>Label description matches: <b class="desc-text"></b> <small class="evidence desc-evidence"></small></span></label>
            <label class="check other-row hidden"><input type="checkbox" name="label_other_ok">
              <span>Label shows: <b class="other-text"></b> <small class="evidence other-evidence"></small></span></label>
            <p class="muted small physical-hint">More checkboxes appear here once the app finds the specification.</p>
          </div>
        </div>

        <div class="card">
          <h3><span class="step-no">4</span> Contacts &amp; notes</h3>
          <div class="fields">
            <label class="span2">Vendor <select name="vendor_id">${opts(vendors)}</select></label>
            <label class="span2">Buyer <select name="buyer_id">${opts(buyers)}</select></label>
            <label class="span4">Notes <textarea name="notes" rows="2"></textarea></label>
          </div>
        </div>

        <div class="form-actions sticky">
          <button class="big">Run checks</button>
          <span class="msg err"></span>
        </div>
      </form>

      <aside class="found">
        <div class="card found-card"><h3>What the app found</h3>
          <div class="found-body muted small">Choose the documents or type the part number.</div>
        </div>
      </aside>
    </div>
  </section>`);

  const form = el.querySelector("form");
  const f = form.elements;
  const found = el.querySelector(".found-body");
  let lastPrefill = null;
  let slipLines = [];
  let photoRead = null;
  let reading = 0;                      // documents still being read

  // ---------------------------------------------------------------- filling fields from documents
  const suggestions = {};               // field -> {slip: value, photo: value, cert: value}

  function suggest(name, value, src) {
    if (value === null || value === undefined || value === "") return;
    suggestions[name] = { ...suggestions[name], [src]: String(value) };
    if (name === "sterile") {
      const radio = form.querySelector(`[name=sterile][value="${value}"]`);
      if (radio && !form.dataset.sterileTyped) radio.checked = true;
    } else {
      const input = f[name];
      // fill only an empty field or one the app filled before (never what the inspector typed)
      if (!input.value || input.dataset.src) {
        // the photo of the item beats the packing slip for what is printed on the item
        const rank = { photo: 3, cert: 2, slip: 1 };
        if (!input.dataset.src || rank[src] >= rank[input.dataset.src] || name.startsWith("slip_")) {
          input.value = value;
          input.dataset.src = src;
          input.classList.add("auto");
        }
      }
    }
    showHint(name);
  }

  function showHint(name) {
    const hint = el.querySelector(`.hint[data-for="${name}"]`);
    const s = suggestions[name] || {};
    const values = Object.entries(s);
    const differ = new Set(values.map(([, v]) => v.replace(/[\s-]/g, "").toUpperCase())).size > 1;
    const input = f[name];
    if (differ) {
      hint.className = "hint warn-text";
      hint.textContent = "⚠ " + values.map(([src, v]) => `${src}: ${v}`).join(" · ");
    } else if (input?.dataset?.src) {
      hint.className = "hint";
      hint.textContent = SOURCE[input.dataset.src];
    } else {
      hint.textContent = "";
    }
  }

  // Typing in a field makes it the inspector's own value
  form.addEventListener("input", (e) => {
    if (e.target.dataset?.src) {
      delete e.target.dataset.src;
      e.target.classList.remove("auto");
      showHint(e.target.name);
    }
  });
  form.addEventListener("change", (e) => { if (e.target.name === "sterile") form.dataset.sterileTyped = "1"; });

  async function readDoc(kind, file, statusEl, label) {
    reading += 1;
    updateButton();
    statusEl.className = "doc-status note small";
    statusEl.innerHTML = `<span class="spinner"></span> Reading the ${label}…`;
    try {
      return await apiSendForm("POST", `/read/${kind}`, {}, {
        file, part: f.part_number.value.trim(), lot: f.lot_number.value.trim() });
    } catch (err) {
      statusEl.className = "doc-status note bad-note small";
      statusEl.textContent = `Could not read it: ${err.message}. Fill the details by hand.`;
      return null;
    } finally {
      reading -= 1;
      updateButton();
    }
  }
  const warnList = (d) => (d.warnings || []).map((w) => `<br>⚠ ${esc(w)}`).join("");

  // ---------------------------------------------------------------- packing slip
  f.packing_slip.addEventListener("change", async () => {
    const file = f.packing_slip.files[0];
    const status = el.querySelector(".slip-status");
    if (!file) return;
    const d = await readDoc("slip", file, status, "packing slip (about 10–15 s per scanned page)");
    if (!d) return;
    suggest("po_number", d.po_number, "slip");
    status.className = "doc-status note ok-note small";
    status.innerHTML = `✔ Read ${d.lines.length} item line${d.lines.length === 1 ? "" : "s"}${d.po_number ? `, PO ${esc(d.po_number)}` : " (PO not found — type it)"}.${warnList(d)}`;
    showSlipLines(d.lines, d.matched_line);
    lookup();
  });

  function showSlipLines(lines, matched) {
    slipLines = lines || [];
    const box = el.querySelector(".slip-lines");
    box.classList.toggle("hidden", !slipLines.length);
    box.querySelector("tbody").innerHTML = slipLines.map((l, i) => `<tr>
      <td><input type="radio" name="slip_line" value="${i}"></td>
      <td><b>${esc(l.part_number)}</b>${l.other_numbers?.length ? `<br><small class="muted">${esc(l.other_numbers.join(", "))}</small>` : ""}</td>
      <td>${esc(l.description || "")}</td>
      <td>${esc((l.lots || []).map((x) => x.lot_number).join(", ") || "")}</td>
      <td>${esc(l.expiration_date || "")}</td>
      <td class="num">${esc(l.qty_ordered ?? "")}</td><td class="num">${esc(l.qty_shipped ?? "")}</td></tr>`).join("");
    const pick = matched ? slipLines.findIndex((l) => l.part_number === matched.part_number)
      : slipLines.length === 1 ? 0 : matchLineIndex();
    if (pick >= 0) selectLine(pick);
  }

  function matchLineIndex() {
    const keys = [f.part_number.value, photoRead?.part_number, photoRead?.lnh_item_number,
                  lastPrefill?.spec?.item_number, lastPrefill?.match?.mfr_part_number]
      .filter(Boolean).map((k) => k.replace(/[\s-]/g, "").toUpperCase());
    return slipLines.findIndex((l) => [l.part_number, ...(l.other_numbers || [])]
      .some((n) => n && keys.includes(n.replace(/[\s-]/g, "").toUpperCase())));
  }

  function selectLine(i) {
    const l = slipLines[i];
    if (!l) return;
    const radio = el.querySelector(`[name=slip_line][value="${i}"]`);
    if (radio) radio.checked = true;
    suggest("part_number", l.part_number, "slip");
    suggest("lot_number", l.lot_number, "slip");
    suggest("expiration_date", l.expiration_date, "slip");
    suggest("slip_qty_ordered", l.qty_ordered, "slip");
    suggest("slip_qty_shipped", l.qty_shipped, "slip");
    lookup();
  }
  el.querySelector(".slip-lines").addEventListener("change", (e) => {
    if (e.target.name === "slip_line") selectLine(Number(e.target.value));
  });

  // ---------------------------------------------------------------- photo
  f.photo.addEventListener("change", async () => {
    const file = f.photo.files[0];
    el.querySelector(".photo-preview").classList.toggle("hidden", !file);
    if (!file) return;
    el.querySelector(".photo-preview img").src = URL.createObjectURL(file);
    const status = el.querySelector(".photo-status");
    const d = await readDoc("label", file, status, "label on the photo");
    if (!d) return;
    photoRead = d;
    suggest("part_number", d.part_number || d.lnh_item_number, "photo");
    suggest("lot_number", d.lot_number, "photo");
    suggest("expiration_date", d.expiration_date, "photo");
    suggest("manufacture_date", d.manufacture_date, "photo");
    if (d.sterile) suggest("sterile", "yes", "photo");
    const got = [d.part_number && `part ${d.part_number}`, d.lot_number && `lot ${d.lot_number}`,
                 d.expiration_date && `exp ${d.expiration_date}`, d.sterile && "Sterile",
                 d.description && `“${d.description}”`].filter(Boolean);
    status.className = "doc-status note ok-note small";
    status.innerHTML = got.length ? `✔ Read ${esc(got.join(", "))}.${warnList(d)}`
      : `Nothing readable on the label — type the details.${warnList(d)}`;
    if (slipLines.length && !el.querySelector("[name=slip_line]:checked")) {
      const i = matchLineIndex();
      if (i >= 0) selectLine(i);
    }
    lookup();
  });

  // ---------------------------------------------------------------- certificate
  f.certificate.addEventListener("change", async () => {
    const file = f.certificate.files[0];
    const status = el.querySelector(".cert-status");
    if (!file) { status.textContent = ""; return; }
    const d = await readDoc("cert", file, status, "certificate");
    if (!d) return;
    const tests = (d.tests || []).filter((t) => t.parameter).map((t) => `${t.parameter} ${t.result || "?"}`);
    status.className = `doc-status note ${d.warnings?.length ? "" : "ok-note"} small`;
    status.innerHTML = `✔ ${esc(d.cert_type || "Certificate")}: part ${esc(d.part_number || "?")}, lot ${esc(d.lot_number || "?")}` +
      `${tests.length ? `<br>Tests: ${esc(tests.join(" · "))}` : ""}` +
      `${d.on_file ? "<br>A certificate for this lot is already on file — this upload isn't needed." : ""}${warnList(d)}`;
    suggest("lot_number", d.lot_number, "cert");
  });

  // ---------------------------------------------------------------- live lookup (spec, cert on file, slip on file)
  let timer;
  const schedule = () => { clearTimeout(timer); timer = setTimeout(lookup, 350); };
  for (const name of ["part_number", "lot_number", "po_number"]) f[name].addEventListener("input", schedule);

  async function lookup() {
    const params = new URLSearchParams({
      part: f.part_number.value.trim(), lot: f.lot_number.value.trim(), po: f.po_number.value.trim(),
      spec: f.chosen_item_number.value,
    });
    const p = await apiGet(`/receipts/prefill?${params}`);
    lastPrefill = p;
    showSlipOnFile(p);
    showSpec(p);
    if (p.last_receipt) {
      if (!f.vendor_id.value && p.last_receipt.vendor_id) f.vendor_id.value = p.last_receipt.vendor_id;
      if (!f.buyer_id.value && p.last_receipt.buyer_id) f.buyer_id.value = p.last_receipt.buyer_id;
    }
  }

  function showSlipOnFile(p) {
    if (f.packing_slip.files[0]) return;            // a new slip was chosen: its own status is shown
    const box = el.querySelector(".slip-status");
    const po = f.po_number.value.trim();
    if (!po) {
      box.className = "doc-status slip-status muted small";
      box.textContent = "PDF, scanned is fine.";
    } else if (p.slip) {
      box.className = "doc-status slip-status note ok-note small";
      box.innerHTML = `✔ The packing slip for PO ${esc(po)} is on file (uploaded ${esc(when(p.slip.uploaded_at))}). Choose a file only if this is a new slip.`;
      if (!slipLines.length && p.slip.lines.length) showSlipLines(p.slip.lines, p.slip.line);
    } else {
      box.className = "doc-status slip-status note small";
      box.textContent = `No packing slip on file for PO ${po} — please choose it.`;
    }
  }

  function showSpec(p) {
    const part = f.part_number.value.trim();
    const s = p.spec;
    toggleRow("handling-row", false);
    toggleRow("desc-row", false);
    toggleRow("other-row", false);
    el.querySelector(".physical-hint").classList.toggle("hidden", !!s);

    if (!part) {
      found.innerHTML = "Choose the documents or type the part number.";
      return;
    }
    if (!s) {
      found.innerHTML = `<div class="note bad-note">No current specification for <b>${esc(part.toUpperCase())}</b>
        (searched approved part numbers and LNH item numbers).
        You can still run the checks; the inspection will wait until an admin adds the spec.</div>` + lastReceipt(p);
      return;
    }

    const handling = ["temperature", "humidity", "light", "duration", "misc"]
      .flatMap((k) => [["Storage", s[`storage_${k}`], k], ["Shipping", s[`shipping_${k}`], k]])
      .filter(([, v]) => v).map(([w, v, k]) => `${w} ${k}: ${v}`);
    if (handling.length && !s.handling_none) {
      toggleRow("handling-row", true);
      el.querySelector(".handling-text").textContent = handling.join("; ");
    }
    const checks = photoRead?.spec?.id === s.id ? photoRead.label_checks || {} : {};
    if (s.label_desc_general && !s.label_na) {
      toggleRow("desc-row", true);
      el.querySelector(".desc-text").textContent = s.item_description || "(see spec)";
      evidence("desc", "label_desc_ok", checks.description);
    }
    if (s.label_other && s.label_other_text && !s.label_na) {
      toggleRow("other-row", true);
      el.querySelector(".other-text").textContent = s.label_other_text;
      evidence("other", "label_other_ok", checks.other);
    }

    const labels = LABEL_ITEMS.filter(([k]) => s[k]).map(([, l]) => l);
    const needsCert = s.cert_required === 1;
    let cert = "";
    if (needsCert) {
      cert = p.certificate
        ? `<div class="note ok-note">✔ ${esc(p.certificate.cert_type || "Certificate")} for lot ${esc(p.certificate.lot_number)} is on file — no upload needed.</div>`
        : f.lot_number.value.trim()
          ? `<div class="note">No certificate on file for ${esc(part.toUpperCase())} lot ${esc(f.lot_number.value.trim().toUpperCase())}. Choose it if you have it; otherwise the item will wait for it.</div>`
          : `<div class="note">Enter the lot number to look for a certificate on file.</div>`;
      if (p.other_part_same_lot?.length) {
        cert += `<div class="note bad-note small">A certificate with this lot number is on file for a different part
          (${esc(p.other_part_same_lot.map((c) => c.part_number).join(", "))}) — it is not used.</div>`;
      }
    }
    el.querySelector(".cert-row").classList.toggle("hidden", !needsCert || !!p.certificate);

    const how = { exact: "approved part #", item: "LNH item #", prefix: "approved part # + extra code (you'll confirm)" }[p.match.by];
    const choose = p.candidates.length > 1 ? `<label class="small">This part # matches more than one spec — which one?
        <select class="spec-choice">${p.candidates.map((c) => `<option value="${esc(c.item_number)}" ${c.item_number === s.item_number ? "selected" : ""}>
          ${esc(c.item_number)} Rev ${esc(c.revision)} — ${esc(c.item_description || "")}</option>`).join("")}</select></label>` : "";

    found.innerHTML = `
      <div class="spec-chip"><a href="#/specifications/${s.id}" target="_blank"><b>${esc(s.item_number)}</b> Rev ${esc(s.revision)}</a>
        <span class="badge ok">Current</span></div>
      <p class="spec-desc">${esc(s.item_description || "")}</p>
      ${choose}
      <dl class="tight">
        <dt>Found by</dt><dd>${esc(how)}${p.match.mfr_part_number ? ` · ${esc(p.match.manufacturer)} ${esc(p.match.mfr_part_number)}` : ""}</dd>
        <dt>Approved</dt><dd>${esc(s.approved_parts.map((a) => `${a.manufacturer} ${a.mfr_part_number}`).join(", ") || "—")}</dd>
        ${s.aql ? `<dt>Index value</dt><dd>${esc(s.aql)}</dd>` : ""}
        ${labels.length ? `<dt>Label must show</dt><dd>${esc(labels.join(", "))}</dd>` : ""}
        <dt>Certificate</dt><dd>${needsCert ? "Required" : "Not required"}${needsCert && s.cert_additional_info
          ? `<br><small>${esc(s.cert_additional_info).replace(/\n/g, " · ")}</small>` : ""}</dd>
        ${[1, 2, 3].filter((n) => s[`party${n}_required`]).map((n) => `<dt>${["1st", "2nd", "3rd"][n - 1]} party</dt><dd>${esc(s[`party${n}_name`] || "required")}</dd>`).join("")}
        ${s.special_packaging ? `<dt>Packaging</dt><dd>${esc(s.special_packaging)}</dd>` : ""}
      </dl>
      ${photoRead?.description ? `<p class="small">Photo label reads: <b>${esc(photoRead.description)}</b></p>` : ""}
      ${cert}
      ${lastReceipt(p)}`;
    found.querySelector(".spec-choice")?.addEventListener("change", (e) => {
      f.chosen_item_number.value = e.target.value;
      lookup();
    });
  }

  // Tick a label box from the photo, and say why (the inspector can untick it)
  function evidence(cls, name, finding) {
    const ev = el.querySelector(`.${cls}-evidence`);
    ev.textContent = finding ? `(${finding.detail})` : "";
    ev.className = `evidence ${cls}-evidence ${finding?.ok === false ? "warn-text" : "muted"}`;
    if (finding?.ok && !f[name].dataset.touched) f[name].checked = true;
  }
  for (const name of ["label_desc_ok", "label_other_ok"]) {
    f[name].addEventListener("change", () => { f[name].dataset.touched = "1"; });
  }

  function lastReceipt(p) {
    const r = p.last_receipt;
    if (!r) return `<p class="muted small">First time this part is received.</p>`;
    return `<div class="last">
      <div class="small"><b>Last receipt</b> ${esc(when(r.created_at))} · lot ${esc(r.lot_number || "-")} ${statusBadge(r.status)}</div>
      ${r.has_photo ? `<img class="thumb-lg" src="/api/receipts/${r.id}/file/photo" alt="previous photo">` : ""}
      <a href="#/receipts/${r.id}" target="_blank" class="small">Open previous inspection →</a></div>`;
  }

  function toggleRow(cls, show) {
    const row = el.querySelector(`.${cls}`);
    row.classList.toggle("hidden", !show);
    if (!show) row.querySelector("input").checked = false;
  }

  function updateButton() {
    const button = form.querySelector("button.big");
    button.disabled = reading > 0;
    button.textContent = reading > 0 ? "Reading documents…" : "Run checks";
  }

  // ---------------------------------------------------------------- submit
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = el.querySelector(".msg");
    if (!f.packing_slip.files[0] && !lastPrefill?.slip) {
      msg.textContent = "Choose the packing slip (none on file for this PO).";
      return;
    }
    const data = {};
    for (const input of form.querySelectorAll("[name]")) {
      if (input.type === "file" || input.name === "slip_line") continue;
      if (input.type === "radio") { if (input.checked) data[input.name] = input.value; continue; }
      data[input.name] = input.type === "checkbox" ? input.checked : input.value;
    }
    const button = form.querySelector("button.big");
    button.disabled = true;
    button.textContent = "Checking…";
    try {
      const saved = await apiSendForm("POST", "/receipts", data, {
        packing_slip: f.packing_slip.files[0], photo: f.photo.files[0], certificate: f.certificate.files[0],
      });
      location.hash = `#/receipts/${saved.id}`;
    } catch (err) {
      msg.textContent = err.message;
      button.disabled = false;
      button.textContent = "Run checks";
    }
  });

  return el;
}
