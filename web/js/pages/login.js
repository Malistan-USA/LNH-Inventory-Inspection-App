import { apiGet, esc, html } from "../api.js";
import { signIn } from "../auth.js";

export async function login(onDone) {
  const users = await apiGet("/auth/users-list");
  const el = html(`<section class="login">
    <div class="card">
      <h1>Sign in</h1>
      <p class="muted small" style="margin-bottom:16px">Inspectors choose their name. Admins also enter their PIN.</p>
      <form>
        <label>Name
          <select name="user_id" required>
            <option value="">Choose your name…</option>
            ${users.map((u) => `<option value="${u.id}" data-role="${u.role}">${esc(u.name)}${u.role === "admin" ? " (admin)" : ""}</option>`).join("")}
          </select>
        </label>
        <label class="pin hidden">Admin PIN <input name="pin" type="password" inputmode="numeric" autocomplete="off"></label>
        <button>Sign in</button>
        <p class="msg err"></p>
      </form>
    </div></section>`);

  const form = el.querySelector("form");
  const select = form.elements.user_id;
  const pinRow = el.querySelector(".pin");
  select.addEventListener("change", () => {
    const isAdmin = select.selectedOptions[0]?.dataset.role === "admin";
    pinRow.classList.toggle("hidden", !isAdmin);
    form.elements.pin.required = isAdmin;
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await signIn(Number(select.value), form.elements.pin.value);
      onDone();
    } catch (err) {
      el.querySelector(".msg").textContent = err.message;
    }
  });
  return el;
}
