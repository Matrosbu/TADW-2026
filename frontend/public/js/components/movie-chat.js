import { chatWithMovie } from "../api.js";
import { el } from "../dom.js";

const MAX_MESSAGE_LENGTH = 500;
const MAX_HISTORY_ITEMS = 6;

function addMessage(container, role, content) {
  const message = el("article", `chat-message chat-message-${role}`);
  message.append(
    el("strong", "chat-message-role", role === "user" ? "Vos" : "Asistente"),
    el("p", "chat-message-content", content),
  );
  container.append(message);
}

export function createMovieChat(movieId) {
  const section = el("section", "movie-chat");
  section.append(
    el("h2", "section-heading", "Asistente cinéfilo"),
    el("p", "chat-intro", "Preguntame sobre esta película. El asistente responde usando los datos de su ficha."),
  );

  const messages = el("div", "chat-messages");
  messages.setAttribute("role", "log");
  messages.setAttribute("aria-live", "polite");
  messages.setAttribute("aria-label", "Conversación sobre la película");

  const form = el("form", "chat-form");
  const input = el("textarea", "chat-input");
  input.maxLength = MAX_MESSAGE_LENGTH;
  input.minLength = 1;
  input.rows = 3;
  input.required = true;
  input.placeholder = "Escribí tu pregunta (hasta 500 caracteres)";
  const submit = el("button", "button", "Preguntar");
  submit.type = "submit";
  form.append(input, submit);

  const status = el("p", "chat-status");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  section.append(messages, form, status);

  let history = [];
  let activeController;
  const observer = new MutationObserver(() => {
    if (!section.isConnected) {
      activeController?.abort();
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message) {
      status.textContent = "Escribí una pregunta antes de enviarla.";
      return;
    }

    activeController = new AbortController();
    const controller = activeController;
    addMessage(messages, "user", message);
    const pending = el("p", "chat-pending", "El asistente está preparando una respuesta…");
    messages.append(pending);
    status.textContent = "";
    input.disabled = true;
    submit.disabled = true;
    submit.textContent = "Consultando…";

    try {
      const result = await chatWithMovie(movieId, message, history.slice(-MAX_HISTORY_ITEMS), controller.signal);
      if (!result || typeof result.reply !== "string" || !result.reply.trim()) {
        throw new Error("El asistente devolvió una respuesta inválida.");
      }

      pending.remove();
      addMessage(messages, "assistant", result.reply);
      history = [
        ...history,
        { role: "user", content: message },
        { role: "assistant", content: result.reply.slice(0, MAX_MESSAGE_LENGTH) },
      ].slice(-MAX_HISTORY_ITEMS);
      input.value = "";
      messages.lastElementChild?.scrollIntoView({ block: "nearest" });
    } catch (error) {
      pending.remove();
      if (error.name !== "AbortError") {
        status.textContent = error.message || "No se pudo contactar al asistente. Probá de nuevo.";
      }
    } finally {
      if (activeController === controller) activeController = undefined;
      input.disabled = false;
      submit.disabled = false;
      submit.textContent = "Preguntar";
      if (section.isConnected) input.focus();
    }
  });

  return section;
}
