// Result of one inspection: every check, what to do next, and the report.
import { apiGet, apiPost, apiSendForm, esc, html } from "../api.js";
import { resultIcon, statusBadge, when } from "../ui.js";

const NEXT = {
  passed: ["All checks passed", "Copy the Final Report into SAP."],
  discrepancy: ["Discrepancy found", "Open the email draft, review it in Outlook and send it to the buyer and vendor."],
  hold_capa: ["On hold: CAPA", "Open the CAPA in the QA system, enter its number here, and notify the buyer and vendor."],
  hold_certificate: ["Waiting for the certificate", "Ask the vendor for the certificate (email draft below). When it arrives, upload it here — the app checks it right away."],
  hold_second_party: ["On hold: second-party inspection", "Enter the result when QC / the lab reports back."],
  needs_confirmation: ["Your confirmation is needed", "Look at the flagged items and Accept or Reject each one."],
  in_progress: ["Waiting on setup", "Something is missing in the library (see the checks). Fix it, then press Re-run checks."],
};

export async function receiptView(id) {
  const r = await apiGet(`/receipts/${id}`);
  const [title, next] = NEXT[r.status] || [r.status, ""];
  const step = (n) => r.check_results.filter((c) => c.step === n);
  const certCheck = r.check_results.find((c) => c.key === "certificate");
  const canUploadCert = r.lot_number && certCheck && ["hold", "fail", "confirm"].includes(certCheck.result);

  const rows = (list) => list.map((c) => `<tr class="res-${c.result}">
      <td>${resultIcon(c.result)}</td><td><b>${esc(c.name)}</b></td><td>${esc(c.detail)}</td>
      <td class="right">${c.result === "confirm" ? `
        <button class="small ok-btn" data-confirm="${c.key}" data-accept="1">Accept</button>
        <button class="small danger" data-confirm="${c.key}" data-accept="0">Reject</button>` : ""}</td></tr>`).join("");

  const el = html(`<section>
    <div class="page-head">
      <div>
        <a href="#/history" class="back">← Inspections</a>
        <h1>${esc(r.part_number)} <small>Lot ${esc(r.lot_number || "-")} · PO ${esc(r.po_number)}</small></h1>
        <p class="muted">Inspection #${r.id} · ${esc(r.inspector || "")} · ${esc(when(r.created_at))}
          ${r.spec ? ` · Spec <a href="#/specifications/${r.spec.id}">${esc(r.spec.item_number)} Rev ${esc(r.spec.revision)}</a>` : ""}</p>
      </div>
      <div class="status-big">${statusBadge(r.status)}</div>
    </div>

    <div class="banner banner-${r.status}">
      <b>${esc(title)}</b><span>${esc(next)}</span>
    </div>

    <div class="result-layout">
      <div>
        <div class="card actions-card ${["passed"].includes(r.status) ? "hidden" : ""}">
          ${canUploadCert ? `
            <form class="inline-form cert-form">
              <label class="grow">Certificate from the vendor (PDF)
                <input type="file" name="pdf" accept="application/pdf" required></label>
              <button>Upload &amp; check certificate</button>
            </form>` : ""}
          ${r.status === "hold_capa" ? `
            <form class="inline-form capa-form">
              <label class="grow">CAPA number from the QA system
                <input name="capa_number" value="${esc(r.capa_number || "")}" placeholder="CAPA-…" required></label>
              <button>${r.capa_number ? "Update" : "Save"} CAPA #</button>
            </form>` : ""}
          ${r.status === "hold_second_party" ? `
            <form class="inline-form sp-form">
              <label class="grow">Notes from QC / the lab <input name="notes"></label>
              <button type="button" class="ok-btn" data-sp="pass">Second party: Pass</button>
              <button type="button" class="danger" data-sp="fail">Fail</button>
            </form>` : ""}
          <div class="row-actions">
            ${r.report_kind === "discrepancy" || r.report_kind === "cert_request" ? `
              <a class="button" href="/api/receipts/${r.id}/email.eml" download>Open email draft</a>
              <span class="muted small">To: ${esc([r.vendor_email, r.buyer_email].filter(Boolean).join(", ") || "add vendor/buyer emails under Contacts")}</span>` : ""}
            <button class="secondary" data-act="rerun">↻ Re-run checks</button>
          </div>
          <p class="msg err"></p>
        </div>

        <div class="card">
          <h3>Step 1 · Receiving check</h3>
          <table class="grid checks-table"><tbody>${rows(step(1))}</tbody></table>
          <h3>Step 2 · Specification checks</h3>
          <table class="grid checks-table"><tbody>${rows(step(2))}</tbody></table>
        </div>

        ${r.report ? `
        <div class="card">
          <div class="card-head"><h3>${{ final: "Final Report", discrepancy: "Discrepancy Report", cert_request: "Certificate request" }[r.report_kind]}</h3>
            <button class="${r.report_kind === "final" ? "" : "secondary"}" data-act="copy">${r.report_kind === "final" ? "Copy for SAP" : "Copy text"}</button></div>
          <pre class="report">${esc(r.report)}</pre>
        </div>` : ""}
      </div>

      <aside>
        <div class="card">
          <h3>Photos</h3>
          <div class="photos">
            <figure>${r.photo_path ? `<a href="/api/receipts/${r.id}/file/photo" target="_blank"><img src="/api/receipts/${r.id}/file/photo" alt="this receipt"></a>` : `<div class="no-photo">No photo</div>`}
              <figcaption>This receipt</figcaption></figure>
            <figure>${r.previous_receipt ? `<a href="#/receipts/${r.previous_receipt.id}"><img src="/api/receipts/${r.id}/file/previous-photo" alt="previous receipt"></a>` : `<div class="no-photo">No earlier photo</div>`}
              <figcaption>${r.previous_receipt ? `Last passed · ${esc(when(r.previous_receipt.created_at))}` : "Previous receipt"}</figcaption></figure>
          </div>
          ${photoRead(r.photo_fields)}
        </div>
        <div class="card">
          <h3>Documents</h3>
          <ul class="docs">
            <li>${r.has_slip ? `<a href="/api/receipts/${r.id}/file/slip" target="_blank">Packing slip</a>` : "No packing slip"}</li>
            <li>${r.certificate || r.cert_upload_path ? `<a href="/api/receipts/${r.id}/file/cert" target="_blank">Certificate</a>
                ${r.certificate ? `<small class="muted">(${esc(r.certificate.source)})</small>` : ""}` : `<span class="muted">No certificate</span>`}</li>
            ${r.spec?.pdf_path ? `<li><a href="/api/specs/${r.spec.id}/pdf" target="_blank">Specification ${esc(r.spec.item_number)}</a></li>` : ""}
          </ul>
        </div>
        <div class="card">
          <h3>Entered by the inspector</h3>
          <dl class="tight">
            <dt>PO</dt><dd>${esc(r.po_number)}</dd>
            <dt>Part #</dt><dd>${esc(r.part_number)}</dd>
            <dt>Lot #</dt><dd>${esc(r.lot_number || "-")}</dd>
            <dt>Quantity</dt><dd>${esc(r.physical_qty)} counted · slip ${esc(r.slip_qty_shipped ?? "?")} shipped${r.slip_qty_ordered != null ? ` / ${esc(r.slip_qty_ordered)} ordered` : ""}</dd>
            <dt>Expiration</dt><dd>${esc(r.expiration_date || "-")}</dd>
            <dt>Manufactured</dt><dd>${esc(r.manufacture_date || "-")}</dd>
            <dt>Sterile</dt><dd>${esc({ yes: "Yes", no: "No", na: "N/A" }[r.sterile] || "-")}</dd>
            <dt>Damaged</dt><dd>${r.damaged ? "<b class='err'>Yes</b>" : "No"}</dd>
            <dt>Vendor</dt><dd>${esc(r.vendor_name || "-")}</dd>
            <dt>Buyer</dt><dd>${esc(r.buyer_name || "-")}</dd>
            ${r.capa_number ? `<dt>CAPA</dt><dd><code>${esc(r.capa_number)}</code></dd>` : ""}
            ${r.second_party_result ? `<dt>2nd party</dt><dd>${esc(r.second_party_result)} ${esc(r.second_party_notes || "")}</dd>` : ""}
            ${r.notes ? `<dt>Notes</dt><dd>${esc(r.notes)}</dd>` : ""}
          </dl>
        </div>
      </aside>
    </div>
  </section>`);

  const msg = el.querySelector(".msg");
  const reload = () => receiptView(id).then((fresh) => el.replaceWith(fresh));
  const run = async (fn) => {
    try { await fn(); await reload(); } catch (err) { msg.textContent = err.message; }
  };

  el.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.confirm) {
      run(() => apiPost(`/receipts/${id}/confirm`, { key: b.dataset.confirm, accept: b.dataset.accept === "1" }));
    } else if (b.dataset.sp) {
      run(() => apiPost(`/receipts/${id}/second-party`, { result: b.dataset.sp, notes: el.querySelector(".sp-form [name=notes]").value }));
    } else if (b.dataset.act === "rerun") {
      run(() => apiPost(`/receipts/${id}/rerun`));
    } else if (b.dataset.act === "copy") {
      copy(r.report, b);
    }
  });
  el.querySelector(".capa-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    run(() => apiPost(`/receipts/${id}/capa`, { capa_number: e.target.capa_number.value }));
  });
  el.querySelector(".cert-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    run(() => apiSendForm("POST", `/receipts/${id}/certificate`, {}, { pdf: e.target.pdf.files[0] }));
  });
  return el;
}

async function copy(text, button) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Older browsers / non-secure pages: fall back to a hidden textarea
    const t = Object.assign(document.createElement("textarea"), { value: text });
    document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
  }
  const old = button.textContent;
  button.textContent = "✔ Copied";
  setTimeout(() => (button.textContent = old), 1500);
}

// What was read from the label on the photo
function photoRead(p) {
  const rows = [["Description", p?.description], ["Part #", p?.part_number], ["LNH item #", p?.lnh_item_number],
    ["Lot", p?.lot_number], ["Manufactured", p?.manufacture_date], ["Expires", p?.expiration_date],
    ["Sterile", p?.sterile ? "Yes" : null], ["Storage", p?.temperatures?.join(", ")]].filter(([, v]) => v);
  if (!rows.length) return "";
  return `<p class="small"><b>Read from the label</b></p><dl class="tight small">
    ${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`;
}

