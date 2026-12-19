// What to do for each kind of discrepancy. Everyone reads; admins edit, or import the company's SOP as a file.
import { apiDelete, apiGet, apiPost, apiPut, esc, html } from "../api.js";
import { isAdmin } from "../auth.js";

export async function procedures() {
  const list = await apiGet("/procedures");
  const el = html(`<section>
    <div class="page-head"><div><h1>Procedures</h1>
      <p class="muted">The steps shown on an inspection when something is wrong. The assistant uses them too.</p></div></div>
    ${isAdmin() ? `<div class="card"><h3>Import the company procedure</h3>
      <p class="muted small">A JSON file with your SOP steps. They are stored only in this app's database.</p>
      <input type="file" accept="application/json,.json" aria-label="Procedure file"><p class="msg"></p></div>` : ""}
    ${list.map((p) => `<details class="card proc" data-key="${p.key}"><summary><b>${esc(p.title)}</b>
        <small class="muted">${esc(p.example)}</small>
        <span class="badge ${p.custom ? "ok" : "muted"}">${p.custom ? esc(p.reference || "Company procedure") : "Generic steps"}</span></summary>
      <div class="read"><ol>${p.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
        ${isAdmin() ? `<button class="secondary" data-act="edit">Edit</button>
          ${p.custom ? `<button class="link danger-link" data-act="reset">Back to the generic steps</button>` : ""}` : ""}</div>
      ${isAdmin() ? `<form class="stack hidden">
        <label>Title <input name="title" value="${esc(p.title)}" required></label>
        <label>Example <input name="example" value="${esc(p.example)}"></label>
        <label>Reference <input name="reference" value="${esc(p.reference || "")}" placeholder="SOP number and revision"></label>
        <label>Steps, one per line <textarea name="steps" rows="${p.steps.length + 2}" required>${esc(p.steps.join("\n"))}</textarea></label>
        <div><button>Save</button> <button type="button" class="secondary" data-act="cancel">Cancel</button></div><p class="msg err"></p></form>` : ""}
    </details>`).join("")}
  </section>`);

  const reload = async (key) => {
    const fresh = await procedures();
    if (key) fresh.querySelector(`[data-key="${key}"]`).open = true;
    el.replaceWith(fresh);
    return fresh;
  };
  el.querySelector("input[type=file]")?.addEventListener("change", async (e) => {
    const msg = el.querySelector(".msg");
    try {
      const r = await apiPost("/procedures/import", JSON.parse(await e.target.files[0].text()));
      const m = (await reload()).querySelector(".msg");
      m.className = "msg ok";
      m.textContent = `Imported ${r.imported} procedures.`;
    } catch (err) {
      msg.className = "msg err";
      msg.textContent = err instanceof SyntaxError ? "This is not a JSON file." : err.message;
      e.target.value = "";
    }
  });
  el.addEventListener("click", async (e) => {
    const act = e.target.dataset.act;
    if (!act) return;
    const card = e.target.closest(".proc");
    if (act === "reset") {
      if (!confirm("Remove the company steps of this procedure and use the generic ones?")) return;
      await apiDelete(`/procedures/${card.dataset.key}`);
      reload(card.dataset.key);
      return;
    }
    if (act === "cancel") card.querySelector("form").reset();
    card.querySelector("form").classList.toggle("hidden", act === "cancel");
    card.querySelector(".read").classList.toggle("hidden", act === "edit");
  });
  el.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    const key = e.target.closest(".proc").dataset.key;
    try {
      await apiPut(`/procedures/${key}`, { title: f.title.value, example: f.example.value, reference: f.reference.value,
        steps: f.steps.value.split("\n") });
      reload(key);
    } catch (err) { e.target.querySelector(".msg").textContent = err.message; }
  });
  return el;
}
