// Small helpers so every page talks to the Python backend the same way.
async function handle(res) {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

export async function apiGet(path) {
  return handle(await fetch(`/api${path}`));
}

export async function apiPost(path, data = {}) {
  return handle(await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  }));
}

export async function apiPut(path, data = {}) {
  return handle(await fetch(`/api${path}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }));
}

export async function apiDelete(path) {
  return handle(await fetch(`/api${path}`, { method: "DELETE" }));
}

// For forms with files: JSON goes in the "data" field, files in their own fields.
export async function apiSendForm(method, path, data, files = {}) {
  const form = new FormData();
  form.append("data", JSON.stringify(data));
  for (const [name, value] of Object.entries(files)) {
    // one file, or several under the same name (a FileList from <input multiple>)
    for (const file of value instanceof FileList ? value : [value]) if (file) form.append(name, file);
  }
  return handle(await fetch(`/api${path}`, { method, body: form }));
}

// Escape text before putting it into innerHTML (stops names like "<b>" breaking the page)
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Build a DOM element from an HTML string
export function html(markup) {
  const t = document.createElement("template");
  t.innerHTML = markup.trim();
  return t.content.firstElementChild;
}
