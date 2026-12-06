// Tiny router: the part after "#" in the URL decides which page to show.
// e.g. http://127.0.0.1:5000/#/dashboard  ->  pages/dashboard.js
import { dashboard } from "./pages/dashboard.js";
import { contacts } from "./pages/contacts.js";
import { placeholder } from "./pages/placeholder.js";

const routes = {
  "/dashboard": dashboard,
  "/new-inspection": () => placeholder("New Inspection", "Step 5"),
  "/specifications": () => placeholder("Specification Library", "Step 4"),
  "/certificates": () => placeholder("Certificate Library", "Step 10"),
  "/history": () => placeholder("Item History", "Step 10"),
  "/contacts": contacts,
};

async function render() {
  const path = location.hash.slice(1) || "/dashboard";
  const page = routes[path] || routes["/dashboard"];

  document.querySelectorAll("#menu a").forEach((a) =>
    a.classList.toggle("active", a.getAttribute("href") === `#${path}`)
  );

  const main = document.getElementById("page");
  main.innerHTML = "";
  main.append(await page());
}

window.addEventListener("hashchange", render);
render();
