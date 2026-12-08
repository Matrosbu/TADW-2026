import { getUsers } from "../api.js";
import { el, clear } from "../dom.js";
import { createUserAvatar, getUser, setUser } from "../user.js";

const PAGE_SIZE = 24;

export function createProfilePicker() {
  const page = el("section", "profile-picker profile-picker-page");
  page.setAttribute("aria-labelledby", "profile-picker-title");

  const header = el("div", "profile-picker-header");
  const heading = el("h1", "profile-picker-title", "¿Quién está viendo?");
  heading.id = "profile-picker-title";
  const back = el("a", "profile-picker-close", "Volver al catálogo");
  back.href = "/";
  back.dataset.link = "";
  header.append(heading, back);

  const description = el("p", "profile-picker-description", "Elegí tu perfil para entrar a DCIC-Flix26.");
  const search = el("input", "profile-search");
  search.type = "search";
  search.placeholder = "Buscar por nombre o usuario";
  search.setAttribute("aria-label", "Buscar perfiles por nombre o usuario");

  const status = el("p", "profile-picker-status");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  const grid = el("div", "profile-grid");
  const more = el("button", "profile-more", "Mostrar más perfiles");
  more.type = "button";
  more.hidden = true;
  page.append(header, description, search, status, grid, more);

  let profiles = [];
  let profilesPromise;
  let visibleCount = PAGE_SIZE;
  let onSelected = () => {};

  function filteredProfiles() {
    const query = search.value.trim().toLocaleLowerCase("es");
    if (!query) return profiles;
    return profiles.filter((profile) => (
      profile.user_id.toLocaleLowerCase("es").includes(query)
      || profile.name.toLocaleLowerCase("es").includes(query)
    ));
  }

  function renderProfiles() {
    clear(grid);
    const matches = filteredProfiles();
    const visibleProfiles = matches.slice(0, visibleCount);

    visibleProfiles.forEach((profile) => {
      const card = el("button", "profile-card");
      card.type = "button";
      card.setAttribute("aria-label", `Entrar como ${profile.name}, ${profile.user_id}`);
      card.append(createUserAvatar(profile.user_id, "profile-card-avatar"));
      card.append(
        el("strong", "profile-card-name", profile.name),
        el("span", "profile-card-id", profile.user_id),
      );
      if (profile.user_id === getUser()) {
        card.classList.add("profile-card-current");
        card.append(el("span", "profile-card-current-label", "Perfil actual"));
      }
      card.addEventListener("click", () => {
        if (!setUser(profile.user_id, profile.name)) {
          status.textContent = "No se pudo seleccionar ese perfil.";
          return;
        }
        onSelected();
      });
      grid.append(card);
    });

    if (profiles.length > 0 && matches.length === 0) {
      status.textContent = "No encontramos perfiles con esa búsqueda.";
    } else if (profiles.length > 0) {
      status.textContent = `${matches.length} perfiles disponibles`;
    }
    more.hidden = matches.length <= visibleProfiles.length;
  }

  async function loadProfiles() {
    if (!profilesPromise) {
      status.textContent = "Cargando perfiles…";
      profilesPromise = getUsers()
        .then((response) => {
          if (!Array.isArray(response.items)) {
            throw new Error("La respuesta de perfiles no tiene el formato esperado.");
          }
          profiles = response.items.filter((profile) => (
            profile
            && typeof profile.user_id === "string"
            && typeof profile.name === "string"
            && profile.name.trim()
          ));
          if (profiles.length === 0) {
            throw new Error("No hay perfiles disponibles para seleccionar.");
          }
          profiles.sort((left, right) => left.user_id.localeCompare(right.user_id));
          renderProfiles();
        })
        .catch((error) => {
          profilesPromise = undefined;
          status.textContent = error.message || "No se pudieron cargar los perfiles.";
          const retry = el("button", "button", "Reintentar");
          retry.type = "button";
          retry.addEventListener("click", loadProfiles);
          grid.replaceChildren(retry);
        });
    }
    return profilesPromise;
  }

  search.addEventListener("input", () => {
    visibleCount = PAGE_SIZE;
    if (profiles.length) renderProfiles();
  });
  more.addEventListener("click", () => {
    visibleCount += PAGE_SIZE;
    renderProfiles();
  });

  function render(container, selectProfile) {
    onSelected = selectProfile;
    search.value = "";
    visibleCount = PAGE_SIZE;
    container.append(page);
    if (profiles.length) renderProfiles();
    loadProfiles();
  }

  return { render };
}
