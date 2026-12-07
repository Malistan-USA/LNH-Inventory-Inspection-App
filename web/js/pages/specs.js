import { apiGet, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import { STATUS_BADGE } from "../spec-fields.js";

export async function specList() {
  const el = html(`<section>
    <div class="page-head">
      <h1>Specification Library</h1>
      ${isAdmin() ? `<a class="button" href="#/specifications/new">+ Add specification</a>` : ""}
    </div>
    <div class="card wide">
      <div class="toolbar">
        <input type="search" name="q" placeholder="Search item #, description, manufacturer or part #">
        <select name="status">
          <option value="current">Current</option>
          <option value="superseded">Superseded</option>
          <option value="retired">Retired</option>
          <option value="all">All</option>
        </select>
      </div>
      <table class="grid clickable">
        <thead><tr><th>Item #</th><th>Rev</th><th>Description</th><th>Certificate</th>
          <th>Approved parts</th><th>Status</th><th>PDF</th></tr></thead>
        <tbody></tbody>
      </table>
    </div></section>`);

  const q = el.querySelector("[name=q]");
  const status = el.querySelector("[name=status]");
  const tbody = el.querySelector("tbody");

  async function refresh() {
    const params = new URLSearchParams({ q: q.value, status: status.value });
    const rows = await apiGet(`/specs?${params}`);
    tbody.innerHTML = rows.length
      ? rows.map((s) => `<tr data-id="${s.id}">
          <td><b>${esc(s.item_number)}</b></td><td>${esc(s.revision)}</td>
          <td>${esc(s.item_description)}</td><td>${s.cert_required === 1 ? "Required" : s.cert_required === 0 ? "No" : "—"}</td>
          <td>${esc(s.parts)}</td><td>${STATUS_BADGE[s.status]}</td>
          <td>${s.has_pdf ? '<span class="badge muted">PDF</span>' : ""}</td></tr>`).join("")
      : `<tr><td colspan="7" class="muted">No specifications found</td></tr>`;
  }

  let timer;
  q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(refresh, 250); });
  status.addEventListener("change", refresh);
  tbody.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-id]");
    if (row) location.hash = `#/specifications/${row.dataset.id}`;
  });

  await refresh();
  return el;
}
