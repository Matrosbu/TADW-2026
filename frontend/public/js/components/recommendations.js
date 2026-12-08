import { getRecommendations, getSimilarMovies } from "../api.js";
import { el, clear, movieGrid, errorView } from "../dom.js";
import { getSystemStatus } from "../status.js";
import { getUser } from "../user.js";

function visibleCarouselItems() {
  if (window.matchMedia("(max-width: 480px)").matches) return 1;
  if (window.matchMedia("(max-width: 700px)").matches) return 2;
  if (window.matchMedia("(max-width: 960px)").matches) return 3;
  return 4;
}

function createRecommendationsCarousel(items) {
  const carousel = el("div", "recommendations-carousel");
  carousel.setAttribute("role", "group");
  carousel.setAttribute("aria-label", "Carrusel de películas recomendadas");
  const previous = el("button", "carousel-button", "‹");
  previous.type = "button";
  previous.setAttribute("aria-label", "Películas recomendadas anteriores");
  const next = el("button", "carousel-button", "›");
  next.type = "button";
  next.setAttribute("aria-label", "Películas recomendadas siguientes");

  const gridHost = el("div", "carousel-grid-host");
  const status = el("p", "carousel-status");
  status.setAttribute("aria-live", "polite");
  status.setAttribute("aria-atomic", "true");
  carousel.append(previous, gridHost, next, status);

  let startIndex = 0;
  let previousVisibleCount = visibleCarouselItems();

  function render(direction = "next") {
    const count = Math.min(visibleCarouselItems(), items.length);
    const visibleItems = Array.from(
      { length: count },
      (_, offset) => items[(startIndex + offset) % items.length],
    );
    const grid = movieGrid(visibleItems);
    grid.classList.add("recommendations-carousel-grid", `carousel-slide-${direction}`);
    gridHost.replaceChildren(grid);

    const positions = visibleItems.map((_, offset) => (startIndex + offset) % items.length + 1);
    const range = positions.every((position, offset) => position === positions[0] + offset)
      ? `${positions[0]}–${positions[positions.length - 1]}`
      : positions.join(", ");
    status.textContent = `Películas ${range} de ${items.length}`;
    previous.hidden = items.length <= 1;
    next.hidden = items.length <= 1;
  }

  previous.addEventListener("click", () => {
    startIndex = (startIndex - 1 + items.length) % items.length;
    render("previous");
  });
  next.addEventListener("click", () => {
    startIndex = (startIndex + 1) % items.length;
    render("next");
  });

  function updateVisibleCount() {
    const visibleCount = visibleCarouselItems();
    if (visibleCount !== previousVisibleCount) {
      previousVisibleCount = visibleCount;
      render();
    }
  }

  window.addEventListener("resize", updateVisibleCount);
  const observer = new MutationObserver(() => {
    if (!carousel.isConnected) {
      window.removeEventListener("resize", updateVisibleCount);
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  render();
  return carousel;
}

function createSection(title, loadItems, currentKey, useCarousel = false) {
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
      else if (useCarousel) content.append(createRecommendationsCarousel(items));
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

  let wasConnected = section.isConnected;
  const observer = new MutationObserver(() => {
    if (!section.isConnected) {
      cancel();
      document.removeEventListener("systemstatus", updateStatus);
      document.removeEventListener("userchange", updateUser);
      observer.disconnect();
    } else if (!wasConnected) {
      wasConnected = true;
      updateStatus();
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
    true,
  );
}

export function createSimilarMovies(movieId) {
  return createSection(
    "Películas similares",
    (signal) => getSimilarMovies(movieId, 12, signal),
    () => movieId,
  );
}
