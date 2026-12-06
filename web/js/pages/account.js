// My account: change name and password.
import { apiPost, esc, html } from "../api.js";
import { currentUser, loadUser } from "../auth.js";

export async function account() {
  const u = currentUser();
  const el = html(`<section>
    <div class="page-head"><div><h1>My account</h1>
      <p class="muted">${esc(u.email)} · ${u.role === "admin" ? "Admin" : "Inspector"}</p></div></div>
    <div class="two-col">
      <div class="card"><h3>Name</h3>
        <form class="stack" data-f="name">
          <label>Full name (shown on reports) <input name="name" value="${esc(u.name)}" required></label>
          <button>Save name</button><p class="msg"></p>
        </form></div>
      <div class="card"><h3>Change password</h3>
        <form class="stack" data-f="pw">
          <label>Current password <input name="current" type="password" autocomplete="current-password" required></label>
          <label>New password <input name="new1" type="password" autocomplete="new-password" required></label>
          <label>Repeat new password <input name="new2" type="password" autocomplete="new-password" required></label>
          <button>Change password</button><p class="msg"></p>
        </form></div>
    </div></section>`);

  const handle = (sel, fn) => el.querySelector(sel).addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = e.target.querySelector(".msg");
    try { msg.className = "msg ok"; msg.textContent = await fn(e.target); }
    catch (err) { msg.className = "msg err"; msg.textContent = err.message; }
  });
  handle("[data-f=name]", async (f) => {
    await apiPost("/auth/profile", { name: f.name.value });
    await loadUser();
    document.getElementById("who").textContent = f.name.value;
    return "Saved";
  });
  handle("[data-f=pw]", async (f) => {
    if (f.new1.value !== f.new2.value) throw new Error("The two new passwords are not the same");
    await apiPost("/auth/password", { current_password: f.current.value, new_password: f.new1.value });
    f.reset();
    return "Password changed";
  });
  return el;
}
