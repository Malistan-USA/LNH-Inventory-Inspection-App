// Opened from a reset / invitation link: choose a new password.
import { apiGet, apiPost, esc, html } from "../api.js";
import { loadUser } from "../auth.js";
import { hashParams } from "../ui.js";

export async function resetPage(onDone) {
  const token = hashParams().token || "";
  let who = null, problem = null;
  try { who = await apiGet(`/auth/reset?token=${encodeURIComponent(token)}`); } catch (e) { problem = e.message; }

  const el = html(`<section class="login"><div class="card">
    <h1>Choose your password</h1>
    ${problem ? `<p class="note bad-note">${esc(problem)}</p><a href="#/">Go to sign in</a>` : `
      <p class="muted">For <b>${esc(who.name)}</b> (${esc(who.email)})</p>
      <form>
        <label>New password <input name="password" type="password" autocomplete="new-password" required></label>
        <label>Repeat password <input name="password2" type="password" autocomplete="new-password" required></label>
        <button>Save password and sign in</button>
      </form>
      <p class="msg err"></p>`}
  </div></section>`);

  el.querySelector("form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const msg = el.querySelector(".msg");
    if (f.password.value !== f.password2.value) { msg.textContent = "The two passwords are not the same"; return; }
    try {
      await apiPost("/auth/reset", { token, password: f.password.value });
      await loadUser();
      onDone();
    } catch (err) { msg.textContent = err.message; }
  });
  return el;
}
