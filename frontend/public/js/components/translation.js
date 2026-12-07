import { el } from "../dom.js";
import { translateText } from "../api.js";

const MAX_CHARS = 800;
const cache = new Map();

function truncate(text) {
  if (text.length <= MAX_CHARS) return { text, truncated: false };

  const slice = text.slice(0, MAX_CHARS);
  const cut = Math.max(
    slice.lastIndexOf(". "),
    slice.lastIndexOf("! "),
    slice.lastIndexOf("? "),
  );
  const end = cut > MAX_CHARS * 0.6 ? cut + 1 : MAX_CHARS;
  return { text: text.slice(0, end).trim(), truncated: true };
}

export function createTranslatableText(source, { className = "" } = {}) {
  const text = typeof source === "string" ? source : "";
  const wrapper = el("div", `translatable ${className}`.trim());
  const original = el("p", "translatable-original", text);
  wrapper.append(original);

  if (!text.trim()) return wrapper;

  const output = el("p", "translation-output");
  output.hidden = true;

  const actions = el("div", "llm-actions");
  const button = el("button", "button button-small", "Traducir");
  button.type = "button";
  const status = el("span", "llm-status");
  status.setAttribute("aria-live", "polite");
  actions.append(button, status);
  wrapper.append(output, actions);

  let translated = null;
  let showing = false;
  let controller = null;

  function apply() {
    original.hidden = showing;
    output.hidden = !showing;
    button.textContent = showing ? "Ver original" : "Traducir";
  }

  async function toggleTranslation() {
    if (translated) {
      showing = !showing;
      status.textContent = "";
      apply();
      return;
    }

    const { text: clipped, truncated } = truncate(text);
    const key = `es:${clipped}`;

    if (controller) controller.abort();
    controller = new AbortController();
    button.disabled = true;
    status.textContent = truncated
      ? "Traduciendo el comienzo del texto…"
      : "Traduciendo…";

    try {
      let value = cache.get(key);
      if (!value) {
        const data = await translateText(clipped, "es", controller.signal);
        value = typeof data.translation === "string" ? data.translation : "";
        cache.set(key, value);
      }

      translated = truncated ? `${value} […]` : value;
      output.textContent = translated;
      showing = true;
      status.textContent = truncated ? "Traducción parcial (texto recortado)." : "";
      apply();
    } catch (error) {
      if (error.name === "AbortError") return;
      status.textContent = error.status === 503
        ? "El traductor no está disponible; probá de nuevo."
        : (error.message || "No se pudo traducir.");
    } finally {
      button.disabled = false;
    }
  }

  button.addEventListener("click", toggleTranslation);

  const observer = new MutationObserver(() => {
    if (!wrapper.isConnected) {
      if (controller) controller.abort();
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return wrapper;
}
