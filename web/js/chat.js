// The chat assistant: a button in the corner of every page. It answers questions; it can't change anything.
// The conversation is kept in this browser tab only, and is cleared on sign-out.
import { apiPost, esc, html } from "./api.js";

const KEY = "chat-messages";
const HELLO = "Hello! Ask me about an inspection, a part or lot number, a specification, or what to do with a discrepancy.";
const IDEAS = ["What is open?", "What do I do with a damaged item?", "What do I do without a packing slip?"];
let box = null;
let messages = [];

// Escape first, then allow only **bold**, line breaks and links to inspections
function format(text) {
  return esc(text)
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/\b(inspection\s*#?\s*)(\d+)/gi, '<a href="#/receipts/$2">$1$2</a>')
    .replace(/^#{1,4} (.+)$/gm, "<b>$1</b>")
    .replace(/\n/g, "<br>");
}

function store() {
  try { sessionStorage.setItem(KEY, JSON.stringify(messages)); } catch { /* private window: just don't keep it */ }
}

export function closeChat() {
  box?.remove();
  box = null;
  messages = [];
  try { sessionStorage.removeItem(KEY); } catch { /* nothing to clear */ }
}

export function openChat() {
  if (box) return;
  try { messages = JSON.parse(sessionStorage.getItem(KEY)) || []; } catch { messages = []; }

  box = html(`<div class="chat">
    <section class="chat-panel hidden" aria-label="Assistant">
      <header><b>Assistant</b><button type="button" class="chat-clear">New chat</button>
        <button type="button" class="chat-close" aria-label="Close">✕</button></header>
      <div class="chat-log" role="log" aria-live="polite"></div>
      <form><textarea rows="1" maxlength="2000" placeholder="Ask a question…" aria-label="Your question"></textarea><button>Send</button></form>
      <p class="chat-foot">It can be wrong. It never approves an item: Purchasing or Quality does.</p>
    </section>
    <button type="button" class="chat-open" aria-expanded="false">Ask</button>
  </div>`);
  const panel = box.querySelector(".chat-panel");
  const log = box.querySelector(".chat-log");
  const input = box.querySelector("textarea");
  const send = box.querySelector("form button");
  const opener = box.querySelector(".chat-open");

  function draw(waiting = false) {
    log.innerHTML = `<div class="bubble">${HELLO}</div>` +
      (messages.length ? "" : `<div class="chat-ideas">${IDEAS.map((i) => `<button type="button">${i}</button>`).join("")}</div>`) +
      messages.map((m) => `<div class="bubble ${m.role === "user" ? "mine" : ""}">${format(m.content)}
        ${m.note ? `<small>${esc(m.note)}</small>` : ""}</div>`).join("") +
      (waiting ? `<div class="bubble"><span class="spinner"></span> Looking…</div>` : "");
    log.scrollTop = log.scrollHeight;
  }

  async function ask(text) {
    if (!text || send.disabled) return;
    messages.push({ role: "user", content: text });
    input.value = "";
    send.disabled = true;
    draw(true);
    const current = messages;                    // "New chat" while waiting starts another list
    const page = location.hash.match(/^#\/receipts\/(\d+)/);
    try {
      const r = await apiPost("/chat", { messages: current.map(({ role, content }) => ({ role, content })),
        receipt_id: page ? Number(page[1]) : null });
      current.push({ role: "assistant", content: r.reply, note: r.note });
    } catch (err) {
      current.pop();                             // not answered: give the question back
      if (current === messages) input.value = text;
      current.error = err.message;
    }
    send.disabled = false;
    if (current !== messages) return;
    store();
    draw();
    if (current.error) {
      log.append(html(`<div class="bubble err">${esc(current.error)}</div>`));
      delete current.error;
      log.scrollTop = log.scrollHeight;
    }
  }

  const show = (on) => {
    panel.classList.toggle("hidden", !on);
    opener.classList.toggle("hidden", on);
    opener.setAttribute("aria-expanded", on);
    (on ? input : opener).focus();
    if (on) log.scrollTop = log.scrollHeight;
  };
  opener.addEventListener("click", () => show(true));
  box.querySelector(".chat-close").addEventListener("click", () => show(false));
  panel.addEventListener("keydown", (e) => { if (e.key === "Escape") show(false); });
  box.querySelector(".chat-clear").addEventListener("click", () => { messages = []; store(); draw(); input.focus(); });
  log.addEventListener("click", (e) => { if (e.target.closest(".chat-ideas button")) ask(e.target.textContent); });
  box.querySelector("form").addEventListener("submit", (e) => { e.preventDefault(); ask(input.value.trim()); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(input.value.trim()); }
  });
  draw();
  document.body.append(box);
}
