import { apiGet } from "../api.js";

// Step 2 version: just proves JavaScript can reach Python.
export async function dashboard() {
  const el = document.createElement("section");
  el.innerHTML = `<h1>Dashboard</h1><div class="card">Checking backend…</div>`;
  const card = el.querySelector(".card");

  try {
    const data = await apiGet("/health");
    card.innerHTML = `
      <p class="ok">✔ ${data.message}</p>
      <p class="muted">Python ${data.python} · server time ${data.time}</p>`;
  } catch (err) {
    card.innerHTML = `<p class="err">✘ Cannot reach backend: ${err.message}</p>`;
  }
  return el;
}
