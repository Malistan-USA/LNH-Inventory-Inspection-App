import { apiGet, apiPost, esc } from "../api.js";

// Vendors and buyers (their emails fill in the discrepancy email draft later).
export async function contacts() {
  const el = document.createElement("section");
  el.innerHTML = `<h1>Contacts</h1>
    <div class="two-col">
      ${panel("vendors", "Vendors")}
      ${panel("buyers", "Buyers")}
    </div>`;

  for (const table of ["vendors", "buyers"]) {
    const box = el.querySelector(`[data-table="${table}"]`);
    const form = box.querySelector("form");
    const msg = box.querySelector(".msg");

    const refresh = async () => {
      const list = await apiGet(`/${table}`);
      box.querySelector("tbody").innerHTML = list.length
        ? list.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.email)}</td></tr>`).join("")
        : `<tr><td colspan="2" class="muted">None yet</td></tr>`;
    };

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      try {
        await apiPost(`/${table}`, data);
        form.reset();
        msg.className = "msg ok";
        msg.textContent = `Saved ${data.name}`;
        await refresh();
      } catch (err) {
        msg.className = "msg err";
        msg.textContent = err.message;
      }
    });

    await refresh();
  }
  return el;
}

function panel(table, title) {
  return `<div class="card" data-table="${table}">
    <h3>${title}</h3>
    <table class="grid"><thead><tr><th>Name</th><th>Email</th></tr></thead><tbody></tbody></table>
    <form class="inline-form">
      <input name="name" placeholder="Name" required>
      <input name="email" type="email" placeholder="Email">
      <button>Add</button>
    </form>
    <p class="msg"></p>
  </div>`;
}
