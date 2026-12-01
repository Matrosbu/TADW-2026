import { getRecommendations, getSimilarMovies } from "../api.js";
import { el, clear, movieGrid, errorView } from "../dom.js";
import { getSystemStatus } from "../status.js";
import { getUser } from "../user.js";

function createSection(title, loadItems, currentKey) {
  const section = el("section", "recommendations-section");
  section.append(el("h2", "section-heading", title));
  const content = el("div", "recommendations-content");
  section.append(content);
  section.hidden = true;

  let controller;
  let sequence = 0;
  let lastKey = null;

  function cancel() {
    if (controller) controller.abort();
    controller = undefined;
  }

  async function load() {
    const status = getSystemStatus();
    if (status?.phase !== "ready" || !section.isConnected) {
      cancel();
      clear(content);
      section.hidden = true;
      lastKey = null;
      return;
    }

    const key = currentKey();
    if (lastKey === key && content.childNodes.length) return;
    lastKey = key;

    cancel();
    controller = new AbortController();
    const current = ++sequence;
    section.hidden = false;
    clear(content);
    content.append(el("p", "loading-state", "Cargando películas…"));

    try {
      const data = await loadItems(controller.signal);
      if (current !== sequence || !section.isConnected) return;
      clear(content);
      const items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) content.append(el("p", "empty-state", "No hay recomendaciones disponibles"));
      else content.append(movieGrid(items));
    } catch (error) {
      if (current !== sequence || !section.isConnected || error.name === "AbortError") return;
      clear(content);
      content.append(errorView(error.message || "No se pudieron cargar las recomendaciones", load));
      if (error.status === 503) document.dispatchEvent(new CustomEvent("refreshstatus"));
    }
  }

  function updateStatus(event) {
    const status = event?.detail?.status || getSystemStatus();
    if (status?.phase === "ready") load();
    else {
      cancel();
      clear(content);
      section.hidden = true;
      lastKey = null;
    }
  }

  function updateUser() {
    if (getSystemStatus()?.phase === "ready") load();
  }

  updateStatus();
  document.addEventListener("systemstatus", updateStatus);
  document.addEventListener("userchange", updateUser);

  const observer = new MutationObserver(() => {
    if (!section.isConnected) {
      cancel();
      document.removeEventListener("systemstatus", updateStatus);
      document.removeEventListener("userchange", updateUser);
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return section;
}

export function createRecommendations() {
  return createSection(
    "Recomendadas para vos",
    (signal) => getRecommendations(getUser(), 12, signal),
    () => getUser(),
  );
}

export function createSimilarMovies(movieId) {
  return createSection(
    "Películas similares",
    (signal) => getSimilarMovies(movieId, 12, signal),
    () => movieId,
  );
}
