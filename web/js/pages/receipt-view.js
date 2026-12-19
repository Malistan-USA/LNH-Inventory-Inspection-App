// Result of one inspection: every check, what to do next, and the report.
import { apiGet, apiPost, apiSendForm, esc, html } from "../api.js";
import { currentUser } from "../auth.js";
import { DISPOSITION, resultIcon, statusBadge, when } from "../ui.js";

const NEXT = {
  passed: ["All checks passed", "Copy the Final Report into SAP."],
  discrepancy: ["Discrepancy found", "Hold the item, follow the steps below and tell Purchasing (email draft). Then record what they decided."],
  hold_capa: ["On hold: CAPA", "Open the CAPA in the QA system, enter its number here, and notify the buyer and vendor."],
  hold_certificate: ["Waiting for the certificate", "Ask the vendor for the certificate (email draft below). When it arrives, upload it here — the app checks it right away."],
  hold_second_party: ["On hold: second-party inspection", "Enter the result when QC / the lab reports back."],
  needs_confirmation: ["Your confirmation is needed", "Look at the flagged items and Accept or Reject each one."],
  in_progress: ["Waiting on setup", "Something is missing in the library (see the checks). Fix it, then press Re-run checks."],
};

export async function receiptView(id) {
  const r = await apiGet(`/receipts/${id}`);
  const decided = r.status !== "passed" && ["accept", "accept_changes", "return"].includes(r.disposition);
  const [title, next] = decided ? [DISPOSITION[r.disposition][0], `Approved by ${r.disposition_approved_by}. The discrepancy is closed.`]
    : NEXT[r.status] || [r.status, ""];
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
      <div class="status-big">${statusBadge(r.status, r.disposition)}</div>
    </div>

    ${r.cold && r.status !== "passed" && !decided ? `<div class="note cold"><b>❄ ${r.cold === "frozen" ? "Frozen" : "Refrigerated"} item.</b>
      Keep it in the ${r.cold === "frozen" ? "frozen" : "refrigerated"} holding area while this is open.</div>` : ""}
    <div class="banner banner-${decided ? "passed" : r.status}">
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

        ${r.guide.length ? `<div class="card"><h3>What to do</h3>
          ${r.guide.map((g) => `<div class="steps"><h4>${esc(g.title)} <small class="muted">${esc(g.reference || "")}
              ${g.hold ? "" : "· nothing is held, but it must be reported"}</small></h4>
            ${g.steps.map((s) => `<label class="check"><input type="checkbox" data-step="${esc(s.text)}" data-type="${g.type}" ${s.done ? "checked" : ""}>
              <span>${esc(s.text)}${s.done ? ` <small class="muted">${esc(s.by || "")}, ${esc(when(s.at))}</small>` : ""}</span></label>`).join("")}</div>`).join("")}
          <p class="msg err step-msg"></p></div>` : ""}

        ${dispositionCard(r, decided)}

        ${aiCard(r.ai_review)}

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
          ${["item", "packaging"].map((kind) => {
            const list = r.extra_photos.filter((p) => p.kind === kind);
            return list.length ? `<p class="small"><b>${kind === "item" ? "More item photos" : "Packaging"}</b></p>
              <div class="thumbs">${list.map((p) => `<a href="/api/receipts/${r.id}/photos/${p.id}" target="_blank"><img
                src="/api/receipts/${r.id}/photos/${p.id}" alt="${kind} photo"></a>`).join("")}</div>` : "";
          }).join("")}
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
            ${r.leaking ? `<dt>Leaking</dt><dd><b class="err">Yes</b></dd>` : ""}
            ${r.damaged_qty ? `<dt>Damaged qty</dt><dd>${esc(r.damaged_qty)}</dd>` : ""}
            ${r.damage_notes ? `<dt>Damage</dt><dd>${esc(r.damage_notes)}</dd>` : ""}
            ${r.no_slip ? `<dt>Packing slip</dt><dd>None in the shipment</dd>` : ""}
            ${r.notes ? `<dt>Notes</dt><dd>${esc(r.notes)}</dd>` : ""}
          </dl>
        </div>
        ${r.events.length ? `<div class="card"><h3>History</h3><ul class="events">${r.events.map((e) =>
          `<li>${esc(e.detail)}<br><small class="muted">${esc(e.name || "")}, ${esc(when(e.at))}</small></li>`).join("")}</ul></div>` : ""}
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
  el.addEventListener("change", async (e) => {
    const t = e.target;
    if (!t.dataset.step) return;
    t.disabled = true;
    try {
      await apiPost(`/receipts/${id}/step`, { type: t.dataset.type, step: t.dataset.step, done: t.checked });
      await reload();
    } catch (err) {
      t.checked = !t.checked;
      t.disabled = false;
      el.querySelector(".step-msg").textContent = err.message;
    }
  });
  el.querySelector(".disp-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    try {
      await apiPost(`/receipts/${id}/disposition`, { disposition: f.disposition.value, approved_by: f.approved_by.value,
        reference: f.reference.value, notes: f.notes.value });
      await reload();
    } catch (err) { el.querySelector(".disp-msg").textContent = err.message; }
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

// How the discrepancy ended. Purchasing or Quality decides; the inspector writes it down.
function dispositionCard(r, decided) {
  if (r.status === "passed") return "";
  const recorded = r.disposition ? `<dl class="tight"><dt>Decision</dt><dd><b>${DISPOSITION[r.disposition][0]}</b></dd>
      ${r.disposition_approved_by ? `<dt>Approved by</dt><dd>${esc(r.disposition_approved_by)}</dd>` : ""}
      ${r.disposition_reference ? `<dt>Reference</dt><dd>${esc(r.disposition_reference)}</dd>` : ""}
      ${r.disposition_notes ? `<dt>Notes</dt><dd>${esc(r.disposition_notes)}</dd>` : ""}
      <dt>Recorded</dt><dd>${esc(when(r.disposition_at))}</dd></dl>` : "";
  if (decided && currentUser()?.role !== "admin") return `<div class="card"><h3>Disposition</h3>${recorded}</div>`;
  if (["needs_confirmation", "in_progress"].includes(r.status) && !r.disposition) return "";
  const options = [["pending", "Pending investigation"], ["accept", "Accept"], ["accept_changes", "Accept with changes"], ["return", "Return to vendor"]];
  return `<div class="card"><h3>Disposition</h3>${recorded}
    <p class="muted small">Don't decide this yourself: enter what Purchasing or Quality approved.</p>
    <form class="disp-form fields">
      <label>Decision <select name="disposition">${options.map(([v, t]) => `<option value="${v}" ${r.disposition === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label>Approved by <input name="approved_by" value="${esc(r.disposition_approved_by || "")}" placeholder="Purchasing / Quality"></label>
      <label class="span2">Reference <input name="reference" value="${esc(r.disposition_reference || "")}" placeholder="email, change or return number"></label>
      <label class="span4">Notes <input name="notes" value="${esc(r.disposition_notes || "")}"></label>
      <div class="span4"><button>Save disposition</button></div>
    </form><p class="msg err disp-msg"></p></div>`;
}

// What the AI answered for each requirement of the spec sheet, with the words it saw
function aiCard(ai) {
  if (!ai) return "";
  if (ai.error) {
    return `<div class="card"><h3>AI review</h3><p class="note">${esc(ai.error)}. The normal checks above were still done.
      Press Re-run checks to try again.</p></div>`;
  }
  const badge = { met: ["ok", "Met"], not_met: ["bad", "Not met"], unclear: ["warn", "Unclear"] };
  return `<div class="card"><h3>AI review against the specification sheet</h3>
    <p class="muted small">Read by ${esc(ai.model)}. The AI can be wrong: compare its evidence with the document or photo.</p>
    <table class="grid"><thead><tr><th>Spec requires</th><th>Answer</th><th>What the AI saw</th></tr></thead><tbody>
    ${Object.values(ai.answers).map((a) => `<tr><td>${esc(a.text)}</td>
      <td><span class="badge ${badge[a.verdict][0]}">${badge[a.verdict][1]}</span></td>
      <td>${a.evidence ? `“${esc(a.evidence)}” <small class="muted">${esc(a.source)}</small><br>` : ""}
        <small>${esc(a.explanation)}</small></td></tr>`).join("")}</tbody></table></div>`;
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

