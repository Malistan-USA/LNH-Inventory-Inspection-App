// Admin: add and remove users, give admin rights, create password reset links.
import { apiDelete, apiGet, apiPost, esc, html } from "../api.js";
import { currentUser, isAdmin } from "../auth.js";
import { emptyRow, when } from "../ui.js";

export async function users() {
  if (!isAdmin()) return html(`<section><h1>Admins only</h1></section>`);
  const el = html(`<section>
    <div class="page-head"><div><h1>Users</h1>
      <p class="muted">People can create their own account. Here admins add and remove users and give admin rights.</p></div></div>
    <div class="card">
      <h3>Add a user</h3>
      <form class="inline-form add">
        <label class="grow">Name <input name="name" required></label>
        <label class="grow">Email <input name="email" type="email" required></label>
        <label>Role <select name="role"><option value="inspector">Inspector</option><option value="admin">Admin</option></select></label>
        <button>Add user</button>
      </form>
      <div class="link-box hidden"></div>
      <p class="msg err"></p>
    </div>
    <div class="card">
      <table class="grid"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Inspections</th><th>Since</th><th></th></tr></thead>
      <tbody></tbody></table>
    </div></section>`);

  const msg = el.querySelector(".msg");
  const linkBox = el.querySelector(".link-box");
  const me = currentUser().id;

  function showLink(res, who) {
    linkBox.classList.remove("hidden");
    linkBox.innerHTML = `<p class="note ok-note">${res.emailed ? `A link was emailed to ${esc(who)}. ` : ""}
      Give this one-time link to <b>${esc(who)}</b> so they can choose their password:</p>
      <div class="copy-row"><input readonly value="${esc(res.link)}"><button type="button" class="secondary">Copy link</button></div>`;
    const input = linkBox.querySelector("input");
    linkBox.querySelector("button").onclick = async () => {
      input.select();
      try { await navigator.clipboard.writeText(input.value); } catch { document.execCommand("copy"); }
    };
  }

  async function refresh() {
    const list = await apiGet("/auth/users");
    el.querySelector("tbody").innerHTML = list.length ? list.map((u) => `<tr class="${u.active ? "" : "inactive"}">
      <td><b>${esc(u.name)}</b>${u.id === me ? ' <span class="badge muted">you</span>' : ""}</td>
      <td>${esc(u.email)}${u.active && !u.has_password ? ' <span class="badge warn">no password yet</span>' : ""}</td>
      <td>${!u.active ? '<span class="badge muted">Removed</span>' : u.role === "admin" ? '<span class="badge info">Admin</span>' : "Inspector"}</td>
      <td>${u.inspections}</td><td class="small muted">${esc(when(u.created_at))}</td>
      <td class="right">${!u.active ? `<button class="link" data-act="restore" data-id="${u.id}" data-name="${esc(u.name)}" data-email="${esc(u.email)}">Restore</button>` : `
        <button class="link" data-act="link" data-id="${u.id}" data-name="${esc(u.name)}">Reset link</button>
        ${u.id !== me ? `<button class="link" data-act="role" data-id="${u.id}" data-role="${u.role === "admin" ? "inspector" : "admin"}">
          ${u.role === "admin" ? "Make inspector" : "Make admin"}</button>
        <button class="link danger-link" data-act="remove" data-id="${u.id}" data-name="${esc(u.name)}">Remove</button>` : ""}`}
      </td></tr>`).join("") : emptyRow(6, "No users");
  }

  el.querySelector(".add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const res = await apiPost("/auth/users", { name: f.name.value, email: f.email.value, role: f.role.value });
      showLink(res, f.name.value);
      f.reset(); msg.textContent = "";
      refresh();
    } catch (err) { msg.textContent = err.message; }
  });

  el.querySelector("tbody").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const id = b.dataset.id;
    try {
      if (b.dataset.act === "link") {
        showLink(await apiPost(`/auth/users/${id}/reset-link`), b.dataset.name);
        window.scrollTo(0, 0);
      } else if (b.dataset.act === "role") {
        await apiPost(`/auth/users/${id}/role`, { role: b.dataset.role });
      } else if (b.dataset.act === "remove") {
        if (!confirm(`Remove ${b.dataset.name}? They can no longer sign in. Their name stays on past inspections.`)) return;
        await apiDelete(`/auth/users/${id}`);
      } else if (b.dataset.act === "restore") {
        showLink(await apiPost("/auth/users", { name: b.dataset.name, email: b.dataset.email }), b.dataset.name);
      }
      msg.textContent = "";
      refresh();
    } catch (err) { msg.textContent = err.message; }
  });

  await refresh();
  return el;
}
