export function placeholder(title, step) {
  const el = document.createElement("section");
  el.innerHTML = `<h1>${title}</h1><div class="card muted">Coming in build ${step}.</div>`;
  return el;
}
