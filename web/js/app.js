// Tiny router: the part after "#" in the URL decides which page to show.
//   #/specifications        -> list
//   #/specifications/12     -> one spec
//   #/specifications/new    -> add form (admin)
import { esc } from "./api.js";
import { currentUser, loadUser, signOut } from "./auth.js";
import { contacts } from "./pages/contacts.js";
import { dashboard } from "./pages/dashboard.js";
import { login } from "./pages/login.js";
import { placeholder } from "./pages/placeholder.js";
import { specForm } from "./pages/spec-form.js";
import { specView } from "./pages/spec-view.js";
import { specList } from "./pages/specs.js";

// Each route: [pattern, page function]. ":id" captures a number from the URL.
const routes = [
  ["/dashboard", dashboard],
  ["/new-inspection", () => placeholder("New Inspection", "Step 5")],
  ["/specifications", specList],
  ["/specifications/new", () => specForm({ mode: "new" })],
  ["/specifications/:id", ({ id }) => specView(id)],
  ["/specifications/:id/edit", ({ id }) => specForm({ mode: "edit", id })],
  ["/specifications/:id/revise", ({ id }) => specForm({ mode: "revise", id })],
  ["/certificates", () => placeholder("Certificate Library", "Step 10")],
  ["/history", () => placeholder("Item History", "Step 10")],
  ["/contacts", contacts],
];

function match(path) {
  const parts = path.split("/").filter(Boolean);
  for (const [pattern, page] of routes) {
    const p = pattern.split("/").filter(Boolean);
    if (p.length !== parts.length) continue;
    const params = {};
    if (p.every((seg, i) => (seg.startsWith(":") ? (params[seg.slice(1)] = parts[i]) && /^\d+$/.test(parts[i]) : seg === parts[i]))) {
      return () => page(params);
    }
  }
  return null;
}

async function render() {
  const main = document.getElementById("page");
  const sidebar = document.querySelector(".sidebar");

  if (!currentUser()) {
    sidebar.classList.add("hidden");
    main.replaceChildren(await login(() => { location.hash = "#/dashboard"; render(); }));
    return;
  }
  sidebar.classList.remove("hidden");
  document.getElementById("who").innerHTML =
    `${esc(currentUser().name)}<br><small>${currentUser().role}</small>`;

  const path = location.hash.slice(1) || "/dashboard";
  const page = match(path) || match("/dashboard");

  // Highlight the menu item whose link is the start of the current path
  document.querySelectorAll("#menu a").forEach((a) => {
    const href = a.getAttribute("href").slice(1);
    a.classList.toggle("active", path === href || path.startsWith(href + "/"));
  });

  try {
    main.replaceChildren(await page());
  } catch (err) {
    main.innerHTML = `<h1>Something went wrong</h1><p class="err">${esc(err.message)}</p>`;
  }
  window.scrollTo(0, 0);
}

document.getElementById("signout").addEventListener("click", async () => {
  await signOut();
  render();
});
window.addEventListener("hashchange", render);

await loadUser();
render();
