// Admin: who can sign in. Inspectors need no PIN; admins sign in with a PIN.
import { apiDelete, apiGet, apiPost, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";
import { emptyRow } from "../ui.js";

export async function users() {
  if (!isAdmin()) return html(`<section><h1>Admins only</h1></section>`);
  const el = html(`<section>
    <div class="page-head"><div><h1>Users</h1><p class="muted">Inspectors and admins who can sign in.</p></div></div>
    <div class="card">
      <form class="inline-form">
        <label class="grow">Name <input name="name" required></label>
        <label>Role <select name="role"><option value="inspector">Inspector</option><option value="admin">Admin</option></select></label>
        <label>PIN <small class="muted">(admins)</small><input name="pin" type="password" inputmode="numeric" disabled></label>
        <button>Add user</button>
      </form>
      <p class="msg err"></p>
      <table class="grid"><thead><tr><th>Name</th><th>Role</th><th>Inspections</th><th></th></tr></thead><tbody></tbody></table>
    </div></section>`);

  const form = el.querySelector("form");
  const msg = el.querySelector(".msg");
  form.role.addEventListener("change", () => { form.pin.disabled = form.role.value !== "admin"; });

  async function refresh() {
    const list = await apiGet("/auth/users");
    el.querySelector("tbody").innerHTML = list.length ? list.map((u) => `<tr><td><b>${esc(u.name)}</b></td>
      <td>${u.role === "admin" ? '<span class="badge info">Admin</span>' : "Inspector"}</td><td>${u.inspections}</td>
      <td class="right">${u.inspections ? "" : `<button class="link danger-link" data-del="${u.id}">Remove</button>`}</td></tr>`).join("")
      : emptyRow(4, "No users");
  }
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiPost("/auth/users", { name: form.name.value, role: form.role.value, pin: form.pin.value });
      form.reset(); form.pin.disabled = true; msg.textContent = "";
      refresh();
    } catch (err) { msg.textContent = err.message; }
  });
  el.querySelector("tbody").addEventListener("click", async (e) => {
    const id = e.target.dataset.del;
    if (!id || !confirm("Remove this user?")) return;
    try { await apiDelete(`/auth/users/${id}`); refresh(); } catch (err) { msg.textContent = err.message; }
  });
  await refresh();
  return el;
}
