import { apiGet, esc } from "../api.js";

// Step 3 version: backend status + how many rows each table holds.
export async function dashboard() {
  const el = document.createElement("section");
  el.innerHTML = `<h1>Dashboard</h1><div class="card">Checking backend…</div>`;
  const card = el.querySelector(".card");

  try {
    const [health, counts] = await Promise.all([apiGet("/health"), apiGet("/db-status")]);
    const rows = Object.entries(counts)
      .map(([table, n]) => `<tr><td>${esc(table)}</td><td class="num">${n}</td></tr>`)
      .join("");
    card.innerHTML = `
      <p class="ok">✔ ${esc(health.message)}</p>
      <p class="muted">Python ${esc(health.python)} · server time ${esc(health.time)}</p>
      <h3>Database</h3>
      <table class="grid"><thead><tr><th>Table</th><th class="num">Rows</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  } catch (err) {
    card.innerHTML = `<p class="err">✘ Cannot reach backend: ${esc(err.message)}</p>`;
  }
  return el;
}
