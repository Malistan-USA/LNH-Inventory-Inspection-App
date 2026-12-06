// Sign in, create an account, or ask for a password reset - three small forms on one card.
import { apiGet, apiPost, esc, html } from "../api.js";
import { signIn, signUp } from "../auth.js";

export async function login(onDone) {
  const opt = await apiGet("/auth/options");
  const domains = opt.allowed_domains.map((d) => "@" + d).join(", ");

  const el = html(`<section class="login">
    <div class="card">
      <div class="tabs">
        <button type="button" data-tab="signin" class="tab active">Sign in</button>
        <button type="button" data-tab="signup" class="tab">Create account</button>
      </div>

      <form data-form="signin">
        <label>Email <input name="email" type="email" autocomplete="username" required></label>
        <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
        <button>Sign in</button>
        <button type="button" class="link" data-tab="forgot">Forgot password?</button>
      </form>

      <form data-form="signup" class="hidden">
        <label>Full name <input name="name" autocomplete="name" required></label>
        <label>Work email ${domains ? `<small class="muted">(${esc(domains)})</small>` : ""}
          <input name="email" type="email" autocomplete="username" required></label>
        <label>Password <small class="muted">(at least ${opt.password_min} characters, letters and numbers)</small>
          <input name="password" type="password" autocomplete="new-password" required minlength="${opt.password_min}"></label>
        <label>Repeat password <input name="password2" type="password" autocomplete="new-password" required></label>
        <button>Create account</button>
        <p class="muted small">New accounts are inspectors. An admin can give admin rights.</p>
      </form>

      <form data-form="forgot" class="hidden">
        <h3>Reset your password</h3>
        ${opt.email_reset
          ? `<p class="muted small">Enter your email. We'll send you a link to choose a new password.</p>
             <label>Email <input name="email" type="email" required></label>
             <button>Send reset link</button>`
          : `<p class="note">Email isn't set up on this server yet. Ask an admin: on the <b>Users</b> page they
             can create a reset link for you. Open it to choose a new password.</p>`}
        <button type="button" class="link" data-tab="signin">← Back to sign in</button>
      </form>
      <p class="msg"></p>
    </div></section>`);

  const msg = el.querySelector(".msg");
  const say = (text, ok = false) => { msg.className = `msg ${ok ? "ok" : "err"}`; msg.textContent = text; };

  function show(tab) {
    el.querySelectorAll("form").forEach((f) => f.classList.toggle("hidden", f.dataset.form !== tab));
    el.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
    el.querySelector(".tabs").classList.toggle("hidden", tab === "forgot");
    say("");
    el.querySelector(`[data-form=${tab}] input`)?.focus();
  }
  el.addEventListener("click", (e) => { if (e.target.dataset.tab) show(e.target.dataset.tab); });

  const submit = (name, fn) => el.querySelector(`[data-form=${name}]`)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button:not([type])");
    if (btn) btn.disabled = true;
    try { await fn(e.target); } catch (err) { say(err.message); }
    if (btn) btn.disabled = false;
  });

  submit("signin", async (f) => { await signIn(f.email.value.trim(), f.password.value); onDone(); });
  submit("signup", async (f) => {
    if (f.password.value !== f.password2.value) throw new Error("The two passwords are not the same");
    await signUp(f.name.value.trim(), f.email.value.trim(), f.password.value);
    onDone();
  });
  submit("forgot", async (f) => {
    const res = await apiPost("/auth/forgot", { email: f.email.value.trim() });
    say(res.message, true);
  });
  return el;
}
