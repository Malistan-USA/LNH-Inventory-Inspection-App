// Tiny router: the part after "#" in the URL decides which page to show.
//   #/specifications        -> list
//   #/specifications/12     -> one spec      (":id" in a pattern captures a number)
import { esc } from "./api.js";
import { currentUser, isAdmin, loadUser, signOut } from "./auth.js";
import { account } from "./pages/account.js";
import { certificates } from "./pages/certificates.js";
import { closeChat, openChat } from "./chat.js";
import { contacts } from "./pages/contacts.js";
import { dashboard } from "./pages/dashboard.js";
import { history } from "./pages/history.js";
import { inspectionForm } from "./pages/inspection-form.js";
import { login } from "./pages/login.js";
import { procedures } from "./pages/procedures.js";
import { quarantine } from "./pages/quarantine.js";
import { receiptView } from "./pages/receipt-view.js";
import { resetPage } from "./pages/reset.js";
import { specForm } from "./pages/spec-form.js";
import { specView } from "./pages/spec-view.js";
import { specList } from "./pages/specs.js";
import { users } from "./pages/users.js";

const routes = [
  ["/dashboard", dashboard],
  ["/new-inspection", inspectionForm],
  ["/receipts/:id", ({ id }) => receiptView(id)],
  ["/history", history],
  ["/quarantine", quarantine],
  ["/procedures", procedures],
  ["/specifications", specList],
  ["/specifications/new", () => specForm({ mode: "new" })],
  ["/specifications/:id", ({ id }) => specView(id)],
  ["/specifications/:id/edit", ({ id }) => specForm({ mode: "edit", id })],
  ["/specifications/:id/revise", ({ id }) => specForm({ mode: "revise", id })],
  ["/certificates", certificates],
  ["/contacts", contacts],
  ["/users", users],
  ["/account", account],
];

function match(path) {
  const parts = path.split("?")[0].split("/").filter(Boolean);
  for (const [pattern, page] of routes) {
    const p = pattern.split("/").filter(Boolean);
    if (p.length !== parts.length) continue;
    const params = {};
    const ok = p.every((seg, i) => {
      if (!seg.startsWith(":")) return seg === parts[i];
      params[seg.slice(1)] = parts[i];
      return /^\d+$/.test(parts[i]);
    });
    if (ok) return () => page(params);
  }
  return null;
}

async function render() {
  const main = document.getElementById("page");
  const signedIn = !!currentUser();
  document.getElementById("menu").classList.toggle("hidden", !signedIn);
  document.getElementById("user-chip").classList.toggle("hidden", !signedIn);

  if (signedIn) openChat(); else closeChat();

  const goHome = () => { location.hash = "#/dashboard"; render(); };
  if (location.hash.startsWith("#/reset")) {          // reset / invitation link works signed in or out
    main.replaceChildren(await resetPage(goHome));
    return;
  }
  if (!signedIn) {
    main.replaceChildren(await login(goHome));
    return;
  }
  const u = currentUser();
  document.getElementById("who").textContent = u.name;
  document.querySelector("#user-chip .me").title = `${u.name} (${u.role}) - my account`;
  document.getElementById("role").textContent = u.role === "admin" ? "Admin" : "Inspector";
  document.getElementById("avatar").textContent = u.name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  document.querySelectorAll(".admin-only").forEach((el) => el.classList.toggle("hidden", !isAdmin()));

  const path = location.hash.slice(1).split("?")[0] || "/dashboard";
  const page = match(path) || match("/dashboard");

  // Highlight the menu item for this page (receipts belong to "Inspections")
  const section = path.startsWith("/receipts") ? "/history" : path;
  document.querySelectorAll("#menu a").forEach((a) => {
    const href = a.getAttribute("href").slice(1);
    a.classList.toggle("active", section === href || section.startsWith(href + "/"));
  });

  main.classList.add("loading");
  try {
    main.replaceChildren(await page());
  } catch (err) {
    main.innerHTML = `<section><h1>Something went wrong</h1><p class="err">${esc(err.message)}</p></section>`;
  }
  main.classList.remove("loading");
  window.scrollTo(0, 0);
}

document.getElementById("signout").addEventListener("click", async () => {
  closeChat();
  await signOut();
  location.hash = "";
  render();
});
document.getElementById("year").textContent = new Date().getFullYear();
window.addEventListener("hashchange", render);

await loadUser();
render();
