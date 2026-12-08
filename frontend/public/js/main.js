import { installRouter, currentRoute } from "./router.js";
import { renderCatalog } from "./views/catalog.js";
import { renderMovie } from "./views/movie.js";
import { renderAudit } from "./views/audit.js";
import { el, clear } from "./dom.js";
import { createUserSelector } from "./components/user-selector.js";
import { createProfilePicker } from "./components/profile-picker.js";
import { hasSavedUser } from "./user.js";
import { startStatusPoll } from "./status.js";

const app = document.querySelector("#app");
const statusBanner = document.querySelector("#status-banner");
const userSelector = document.querySelector("#user-selector");
const profilePicker = createProfilePicker();
userSelector.append(createUserSelector());

const statusPoll = startStatusPoll(statusBanner);
document.addEventListener("refreshstatus", () => statusPoll.refresh());

let navigateTo;

function render() {
  const route = currentRoute();
  if (!hasSavedUser() && route.name !== "users") {
    window.history.replaceState({}, "", "/users");
    render();
    return;
  }

  if (route.name === "catalog") {
    renderCatalog(app);
  } else if (route.name === "movie") {
    renderMovie(app, route.id);
  } else if (route.name === "users") {
    document.title = "Elegir perfil · DCIC-Flix26";
    clear(app);
    profilePicker.render(app, () => navigateTo("/"));
  } else if (route.name === "audit") {
    renderAudit(app);
  } else {
    document.title = "Página no encontrada · DCIC-Flix26";
    clear(app);
    const view = el("section", "state");
    view.append(el("h1", "page-heading", "Página no encontrada"));
    const link = el("a", "back-link", "Volver al inicio");
    link.href = "/";
    link.dataset.link = "";
    view.append(link);
    app.append(view);
  }
}

document.addEventListener("systemready", () => {
  if (currentRoute().name === "catalog") renderCatalog(app);
});

navigateTo = installRouter(render);
