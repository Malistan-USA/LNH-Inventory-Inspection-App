// Small helpers so every page talks to the Python backend the same way.
async function handle(res) {
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

export async function apiGet(path) {
  return handle(await fetch(`/api${path}`));
}

export async function apiPost(path, data) {
  return handle(await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  }));
}

// Escape text before putting it into innerHTML (stops names like "<b>" breaking the page)
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
