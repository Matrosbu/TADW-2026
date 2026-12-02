import { translateText } from "../api.js";
import { el } from "../dom.js";

const MAX_TRANSLATION_LENGTH = 800;

function splitText(text) {
  const remainingText = text.replace(/\s+/g, " ").trim();
  const chunks = [];
  let remaining = remainingText;

  while (remaining.length > MAX_TRANSLATION_LENGTH) {
    let splitAt = remaining.lastIndexOf(" ", MAX_TRANSLATION_LENGTH);
    if (splitAt < 1) splitAt = MAX_TRANSLATION_LENGTH;
    chunks.push(remaining.slice(0, splitAt));
    remaining = remaining.slice(splitAt).trimStart();
  }
  if (remaining) chunks.push(remaining);
  return chunks;
}

async function translateLongText(text) {
  const chunks = splitText(text);
  const translations = [];
  for (const chunk of chunks) {
    const result = await translateText(chunk, "es");
    if (!result || typeof result.translation !== "string" || !result.translation.trim()) {
      throw new Error("El servicio devolvió una traducción vacía o inválida");
    }
    translations.push(result.translation.trim());
  }
  return translations.join(" ");
}

export function createTranslationControl(target, originalText) {
  const control = el("div", "translation-control");
  const button = el("button", "translation-button", "Traducir al español");
  const status = el("span", "translation-status");
  button.type = "button";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  control.append(button, status);

  let translatedText = null;
  let showingTranslation = false;

  button.addEventListener("click", async () => {
    if (showingTranslation) {
      target.textContent = originalText;
      showingTranslation = false;
      button.textContent = "Traducir al español";
      status.textContent = "";
      return;
    }

    button.disabled = true;
    status.textContent = "Traduciendo…";
    try {
      if (translatedText === null) translatedText = await translateLongText(originalText);
      target.textContent = translatedText;
      showingTranslation = true;
      button.textContent = "Ver original";
      status.textContent = "";
    } catch (error) {
      status.textContent = error.message || "No se pudo traducir el texto. Probá de nuevo.";
    } finally {
      button.disabled = false;
    }
  });

  return control;
}
