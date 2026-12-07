import { el } from "../dom.js";
import { sendChat } from "../api.js";

const MAX_HISTORY = 6;

export function createChat({ movieId = null, title = "" } = {}) {
  const section = el("section", "chat-panel");

  section.append(el(
    "h2",
    "section-heading",
    movieId ? "Asistente cinéfilo" : "Asistente cinéfilo",
  ));

  section.append(el(
    "p",
    "chat-hint",
    movieId
      ? `Preguntá sobre ${title || "esta película"}. Respondo usando la información disponible.`
      : "Preguntame por películas del catálogo y te respondo con la información disponible.",
  ));

  const messages = el("div", "chat-messages");
  messages.setAttribute("aria-live", "polite");

  const form = el("form", "chat-form");
  const input = el("input", "chat-input");
  input.type = "text";
  input.maxLength = 500;
  input.placeholder = movieId
    ? "Ej: ¿De qué trata esta película?"
    : "Ej: Recomendame una película de ciencia ficción de los 90";

  const submit = el("button", "button", "Enviar");
  submit.type = "submit";

  const status = el("p", "chat-status");
  status.setAttribute("aria-live", "polite");

  form.append(input, submit);
  section.append(messages, form, status);

  const history = [];
  let controller = null;

  function appendMessage(role, text) {
    const bubble = el("div", `chat-message ${role}`, text);
    messages.append(bubble);
    messages.scrollTop = messages.scrollHeight;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const message = input.value.trim();
    if (!message) return;

    const priorHistory = history.slice(-MAX_HISTORY);
    input.value = "";
    appendMessage("user", message);
    history.push({ role: "user", content: message });

    submit.disabled = true;
    input.disabled = true;
    status.textContent = "Pensando…";

    if (controller) controller.abort();
    controller = new AbortController();

    try {
      const data = await sendChat({
        message,
        history: priorHistory,
        movieId,
        signal: controller.signal,
      });
      const reply = typeof data.reply === "string" ? data.reply : "No pude generar una respuesta.";
      appendMessage("assistant", reply);
      history.push({ role: "assistant", content: reply });
      status.textContent = "";
    } catch (error) {
      if (error.name === "AbortError") return;
      status.textContent = error.status === 503
        ? "El asistente no está disponible; probá de nuevo en unos segundos."
        : (error.message || "No se pudo obtener respuesta.");
    } finally {
      submit.disabled = false;
      input.disabled = false;
      input.focus();
    }
  });

  const observer = new MutationObserver(() => {
    if (!section.isConnected) {
      if (controller) controller.abort();
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  return section;
}
