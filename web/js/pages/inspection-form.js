// New Inspection: the inspector types what they SEE on the item and uploads the packing slip + photo.
// While they type, the right-hand panel shows what the app already knows (spec, certificate, slip, last photo).
import { apiGet, apiSendForm, esc, html } from "../api.js";
import { CATEGORIES, LABEL_ITEMS } from "../spec-fields.js";
import { statusBadge, when } from "../ui.js";

export async function inspectionForm() {
  const [vendors, buyers] = await Promise.all([apiGet("/vendors"), apiGet("/buyers")]);
  const opts = (list) => `<option value="">—</option>` +
    list.map((x) => `<option value="${x.id}">${esc(x.name)}${x.email ? ` (${esc(x.email)})` : ""}</option>`).join("");

  const el = html(`<section>
    <div class="page-head"><div><h1>New Inspection</h1>
      <p class="muted">Enter what you see on the item. The app finds the specification, certificate and packing slip and runs every check.</p></div></div>
    <div class="inspect-layout">
      <form class="inspect-form" autocomplete="off">
        <div class="card">
          <h3><span class="step-no">1</span> Item details</h3>
          <div class="fields">
            <label>PO number * <input name="po_number" required placeholder="4500…"></label>
            <label>Part number * <input name="part_number" required placeholder="as on the label" class="upper"></label>
            <label>Lot number <input name="lot_number" class="upper"></label>
            <label>Physical quantity * <input name="physical_qty" type="number" min="0" required></label>
            <label>Expiration date <input name="expiration_date" type="date"></label>
            <label>Date of manufacture <small class="muted">(optional)</small><input name="manufacture_date" type="date"></label>
            <fieldset class="span2"><legend>Sterile</legend>
              <label class="check"><input type="radio" name="sterile" value="yes"> Yes, "Sterile" on label</label>
              <label class="check"><input type="radio" name="sterile" value="no"> No</label>
              <label class="check"><input type="radio" name="sterile" value="na" checked> N/A</label>
            </fieldset>
          </div>
        </div>

        <div class="card">
          <h3><span class="step-no">2</span> Packing slip</h3>
          <div class="slip-status muted small">Enter the PO number to see whether its packing slip is already on file.</div>
          <div class="fields">
            <label class="span2">Packing slip PDF <input type="file" name="packing_slip" accept="application/pdf"></label>
            <label>Qty ordered (slip) <input name="slip_qty_ordered" type="number" min="0"></label>
            <label>Qty shipped (slip) <input name="slip_qty_shipped" type="number" min="0"></label>
          </div>
          <p class="muted small">Quantities are read from the slip when possible. Check them: your count is compared with <b>shipped</b>.</p>
        </div>

        <div class="card">
          <h3><span class="step-no">3</span> Photo &amp; certificate</h3>
          <div class="fields">
            <label class="span2">Item photo <input type="file" name="photo" accept="image/*"></label>
            <div class="span2 photo-preview hidden"><img alt="photo preview"></div>
            <label class="span2 cert-row">Certificate PDF <small class="muted cert-hint">(only if the spec needs one and it's not on file)</small>
              <input type="file" name="certificate" accept="application/pdf"></label>
          </div>
        </div>

        <div class="card">
          <h3><span class="step-no">4</span> What you see</h3>
          <div class="physical">
            <label class="check danger-check"><input type="checkbox" name="damaged"> Item or packaging is <b>damaged</b></label>
            <label class="check handling-row hidden"><input type="checkbox" name="handling_ok">
              <span>Received in the required handling condition: <b class="handling-text"></b></span></label>
            <label class="check desc-row hidden"><input type="checkbox" name="label_desc_ok">
              <span>Label description matches: <b class="desc-text"></b></span></label>
            <label class="check other-row hidden"><input type="checkbox" name="label_other_ok">
              <span>Label shows: <b class="other-text"></b></span></label>
            <p class="muted small physical-hint">More checkboxes appear here once the app finds the specification.</p>
          </div>
        </div>

        <div class="card">
          <h3><span class="step-no">5</span> Contacts &amp; notes</h3>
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
          <div class="found-body muted small">Type the part number to look up its specification and history.</div>
        </div>
      </aside>
    </div>
  </section>`);

  const form = el.querySelector("form");
  const f = form.elements;
  const found = el.querySelector(".found-body");
  let lastPrefill = null;

  // Photo preview
  f.photo.addEventListener("change", () => {
    const file = f.photo.files[0];
    el.querySelector(".photo-preview").classList.toggle("hidden", !file);
    if (file) el.querySelector(".photo-preview img").src = URL.createObjectURL(file);
  });

  // ---------------------------------------------------------------- live lookup
  let timer;
  const schedule = () => { clearTimeout(timer); timer = setTimeout(lookup, 350); };
  for (const name of ["part_number", "lot_number", "po_number"]) f[name].addEventListener("input", schedule);

  async function lookup() {
    const params = new URLSearchParams({
      part: f.part_number.value.trim(), lot: f.lot_number.value.trim(), po: f.po_number.value.trim(),
    });
    const p = await apiGet(`/receipts/prefill?${params}`);
    lastPrefill = p;
    showSlip(p);
    showSpec(p);
    // Pre-fill vendor and buyer from the last receipt of this part (only if still empty)
    if (p.last_receipt) {
      if (!f.vendor_id.value && p.last_receipt.vendor_id) f.vendor_id.value = p.last_receipt.vendor_id;
      if (!f.buyer_id.value && p.last_receipt.buyer_id) f.buyer_id.value = p.last_receipt.buyer_id;
    }
  }

  function showSlip(p) {
    const box = el.querySelector(".slip-status");
    const po = f.po_number.value.trim();
    if (!po) {
      box.className = "slip-status muted small";
      box.textContent = "Enter the PO number to see whether its packing slip is already on file.";
    } else if (p.slip) {
      box.className = "slip-status note ok-note";
      box.innerHTML = `✔ Packing slip for PO ${esc(po)} is on file (uploaded ${esc(when(p.slip.uploaded_at))})
        ${p.slip.has_text ? "" : " — it's a scan, you'll confirm by eye"}. Upload again only if this is a new slip.`;
      if (p.slip.qty_shipped != null && !f.slip_qty_shipped.value) f.slip_qty_shipped.value = p.slip.qty_shipped;
      if (p.slip.qty_ordered != null && !f.slip_qty_ordered.value) f.slip_qty_ordered.value = p.slip.qty_ordered;
    } else {
      box.className = "slip-status note";
      box.textContent = `No packing slip on file for PO ${po} — please upload it.`;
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
      found.innerHTML = "Type the part number to look up its specification and history.";
      return;
    }
    if (!s) {
      found.innerHTML = `<div class="note bad-note">No current specification approves <b>${esc(part.toUpperCase())}</b>.
        You can still run the checks; the inspection will wait until an admin adds the spec.</div>` + lastReceipt(p);
      return;
    }

    const handling = ["temperature", "humidity", "light", "duration", "misc"]
      .flatMap((k) => [["Storage", s[`storage_${k}`], k], ["Shipping", s[`shipping_${k}`], k]])
      .filter(([, v]) => v).map(([w, v, k]) => `${w} ${k}: ${v}`);
    if (handling.length && s.category !== "non_inspection") {
      toggleRow("handling-row", true);
      el.querySelector(".handling-text").textContent = handling.join("; ");
    }
    if ((s.label_desc_exact || s.label_desc_general) && s.category !== "non_inspection") {
      toggleRow("desc-row", true);
      el.querySelector(".desc-text").textContent =
        `${s.item_description || "(see spec)"}${s.label_desc_exact ? " (exactly)" : ""}`;
    }
    if (s.label_other && s.category !== "non_inspection") {
      toggleRow("other-row", true);
      el.querySelector(".other-text").textContent = s.label_other;
    }

    const labels = LABEL_ITEMS.filter(([k]) => s[k]).map(([, l]) => l);
    const needsCert = s.category === "spec_cert";
    const certTypes = [s.cert_coa && "CoA", s.cert_coc && "CoC", s.cert_other].filter(Boolean).join(", ");
    let cert = "";
    if (needsCert) {
      cert = p.certificate
        ? `<div class="note ok-note">✔ ${esc(p.certificate.cert_type || "Certificate")} for lot ${esc(p.certificate.lot_number)} is on file — no upload needed.</div>`
        : f.lot_number.value.trim()
          ? `<div class="note">No certificate on file for lot ${esc(f.lot_number.value.trim().toUpperCase())}. Upload it if you have it; otherwise the item will wait for it.</div>`
          : `<div class="note">Enter the lot number to check for a certificate on file.</div>`;
    }
    el.querySelector(".cert-row").classList.toggle("hidden", !needsCert || !!p.certificate);

    found.innerHTML = `
      <div class="spec-chip"><a href="#/specifications/${s.id}" target="_blank"><b>${esc(s.item_number)}</b> Rev ${esc(s.revision)}</a>
        <span class="badge ok">Current</span></div>
      <p class="spec-desc">${esc(s.item_description || "")}</p>
      <dl class="tight">
        <dt>Category</dt><dd>${esc(CATEGORIES[s.category])}</dd>
        <dt>Matched</dt><dd>${esc(p.match.manufacturer)} · ${esc(p.match.mfr_part_number)}${p.match.exact ? "" : " + production code"}</dd>
        ${s.aql ? `<dt>AQL</dt><dd>${esc(s.aql)} (C=0)</dd>` : ""}
        ${labels.length ? `<dt>Label must show</dt><dd>${esc(labels.join(", "))}</dd>` : ""}
        ${needsCert ? `<dt>Certificate</dt><dd>${esc(certTypes)}${s.cert_required_phrases.length ? ` with ${s.cert_required_phrases.map((x) => `<code>${esc(x)}</code>`).join(" ")}` : ""}</dd>` : ""}
        ${[1, 2, 3].filter((n) => s[`party${n}_required`]).map((n) => `<dt>${["1st", "2nd", "3rd"][n - 1]} party</dt><dd>${esc(s[`party${n}_name`] || "required")}</dd>`).join("")}
        ${s.special_packaging ? `<dt>Packaging</dt><dd>${esc(s.special_packaging)}</dd>` : ""}
      </dl>
      ${cert}
      ${lastReceipt(p)}`;
  }

  function lastReceipt(p) {
    const r = p.last_receipt;
    if (!r) return `<p class="muted small">First time this part is received.</p>`;
    return `<div class="last">
      <div class="small"><b>Last passed receipt</b> ${esc(when(r.created_at))} · lot ${esc(r.lot_number || "-")} ${statusBadge(r.status)}</div>
      ${r.has_photo ? `<img class="thumb-lg" src="/api/receipts/${r.id}/file/photo" alt="previous photo">` : ""}
      <a href="#/receipts/${r.id}" target="_blank" class="small">Open previous inspection →</a></div>`;
  }

  function toggleRow(cls, show) {
    const row = el.querySelector(`.${cls}`);
    row.classList.toggle("hidden", !show);
    if (!show) row.querySelector("input").checked = false;
  }

  // ---------------------------------------------------------------- submit
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = el.querySelector(".msg");
    if (!f.packing_slip.files[0] && !lastPrefill?.slip) {
      msg.textContent = "Upload the packing slip (none on file for this PO).";
      return;
    }
    const data = {};
    for (const input of form.querySelectorAll("[name]")) {
      if (input.type === "file") continue;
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
