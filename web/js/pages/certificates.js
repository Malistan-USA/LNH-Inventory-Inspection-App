// Certificate library: one certificate per part # + lot, reused when the lot comes back.
// Anyone can upload a certificate the vendor emailed; inspections waiting for that lot are re-checked.
import { apiDelete, apiGet, apiSendForm, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import { emptyRow, when } from "../ui.js";

export async function certificates() {
  const el = html(`<section>
    <div class="page-head"><div><h1>Certificate Library</h1>
      <p class="muted">Certificates by part number and lot. A lot that comes back uses the certificate on file.</p></div></div>

    <div class="card">
      <h3>Upload a certificate from the vendor</h3>
      <form class="inline-form upload">
        <label>Part # <input name="part_number" required class="upper"></label>
        <label>Lot # <input name="lot_number" required class="upper"></label>
        <label>Type <select name="cert_type"><option>CoA</option><option>CoC</option><option value="">Other</option></select></label>
        <label class="grow">PDF <input type="file" name="pdf" accept="application/pdf" required></label>
        <button>Upload</button>
      </form>
      <p class="muted small">Any inspection waiting for this lot's certificate is checked again automatically.</p>
      <p class="msg"></p>
    </div>

    <div class="card">
      <div class="toolbar"><input type="search" name="q" placeholder="Search part #, lot # or LNH item #"></div>
      <table class="grid">
        <thead><tr><th>Part #</th><th>Lot #</th><th>Type</th><th>Spec</th><th>Added</th><th>From</th>
          <th>Used by</th><th>Searchable</th><th></th></tr></thead>
        <tbody></tbody>
      </table>
    </div></section>`);

  const tbody = el.querySelector("tbody");
  const q = el.querySelector("[name=q]");
  const msg = el.querySelector(".msg");

  async function refresh() {
    const rows = await apiGet(`/certificates?q=${encodeURIComponent(q.value.trim())}`);
    tbody.innerHTML = rows.length ? rows.map((c) => `<tr>
        <td><b>${esc(c.part_number)}</b></td><td>${esc(c.lot_number)}</td><td>${esc(c.cert_type || "-")}</td>
        <td>${esc(c.item_number ? `${c.item_number} Rev ${c.revision}` : "-")}</td>
        <td>${esc(when(c.uploaded_at))}<br><small class="muted">${esc(c.uploaded_by || "")}</small></td>
        <td>${c.source?.startsWith("inspection") ? `<a href="#/receipts/${c.source.split("#")[1]}">${esc(c.source)}</a>` : esc(c.source || "")}</td>
        <td>${c.times_used} inspection${c.times_used === 1 ? "" : "s"}</td>
        <td>${c.has_text ? "Yes" : `<span class="badge warn">Scan</span>`}</td>
        <td class="right"><a href="/api/certificates/${c.id}/pdf" target="_blank">Open PDF</a>
          ${isAdmin() ? `<button class="link danger-link" data-del="${c.id}">Delete</button>` : ""}</td></tr>`).join("")
      : emptyRow(9, "No certificates yet");
  }

  el.querySelector(".upload").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const data = { part_number: form.part_number.value, lot_number: form.lot_number.value, cert_type: form.cert_type.value };
    try {
      const res = await apiSendForm("POST", "/certificates", data, { pdf: form.pdf.files[0] });
      msg.className = "msg ok";
      msg.textContent = `Saved. ${res.rechecked ? `${res.rechecked} waiting inspection(s) were checked again — see the Dashboard.` : ""}`;
      form.reset();
      refresh();
    } catch (err) {
      msg.className = "msg err";
      msg.textContent = err.message;
    }
  });
  tbody.addEventListener("click", async (e) => {
    const id = e.target.dataset.del;
    if (!id || !confirm("Delete this certificate? Inspections that used it keep their results.")) return;
    await apiDelete(`/certificates/${id}`);
    refresh();
  });
  let timer;
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(refresh, 250); });
  await refresh();
  return el;
}
