import { getAuditSummary, getAuditRuns, getAuditEvents } from "../api.js";
import { el, clear, errorView } from "../dom.js";

const EVENT_PAGE_SIZE = 10;
const RUN_PAGE_SIZE = 10;

const MACRO_METRICS = [
  ["Películas deduplicadas", "movies_deduped"],
  ["Años normalizados", "years_normalized"],
  ["Géneros normalizados", "genres_normalized"],
  ["Ratings IMDb ajustados", "imdb_ratings_normalized"],
  ["Reseñas eliminadas", "reviews_deleted"],
  ["Basura descartada", "junk_reviews_deleted"],
  ["Anónimas eliminadas", "anonymous_reviews_deleted"],
  ["Huérfanas eliminadas", "orphan_reviews_deleted"],
  ["Votos duplicados", "duplicate_votes_removed"],
  ["Fechas normalizadas", "dates_normalized"],
  ["Ratings convertidos", "ratings_cast"],
  ["Notas imputadas por LLM", "ratings_llm_imputed"],
  ["Notas no imputadas", "ratings_llm_failed"],
];

function formatValue(value) {
  if (value === null || value === undefined) return "—";
  const text = typeof value === "object" ? JSON.stringify(value) : String(value);
  return text.length > 240 ? `${text.slice(0, 240)}…` : text;
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function metricCard(label, value) {
  const card = el("div", "metric-card");
  card.append(el("span", "metric-label", label), el("strong", "metric-value", formatValue(value)));
  return card;
}

function renderSummary(host, summary) {
  clear(host);
  const run = summary.run || {};
  const stats = run.stats || {};
  const llm = run.llm || {};

  const meta = el("div", "audit-meta");
  meta.append(
    el("span", "audit-badge", `estado: ${run.status || "desconocido"}`),
    el("span", "", `run_id: ${run.run_id || run.id || "—"}`),
    el("span", "", `inicio: ${formatDate(run.started_at)}`),
    el("span", "", `fin: ${formatDate(run.finished_at)}`),
  );
  host.append(meta);

  const metrics = el("div", "metric-grid");
  for (const [label, key] of MACRO_METRICS) metrics.append(metricCard(label, stats[key]));
  metrics.append(metricCard("Eventos registrados", summary.events?.total));
  metrics.append(metricCard("Duración (s)", stats.duration_seconds));
  metrics.append(metricCard("Llamadas al LLM", llm.calls));
  metrics.append(metricCard("Aciertos de caché", llm.cache_hits));
  metrics.append(metricCard("Fallos del LLM", llm.failed));
  host.append(metrics);

  if (Array.isArray(run.warnings) && run.warnings.length) {
    const warnings = el("div", "audit-warnings");
    warnings.append(el("h2", "audit-subheading", "Advertencias"));
    for (const warning of run.warnings) warnings.append(el("p", "", warning));
    host.append(warnings);
  }
  if (run.error) host.append(el("p", "error-state", `Error: ${run.error}`));
}

function renderRuns(host, runs, onSelect) {
  clear(host);
  host.append(el("h2", "audit-subheading", "Ejecuciones"));
  if (!runs.items || !runs.items.length) {
    host.append(el("p", "", "No hay ejecuciones registradas."));
    return;
  }
  const table = el("table", "audit-table");
  const head = el("tr");
  for (const name of ["Run ID", "Estado", "Inicio", "Fin"]) head.append(el("th", "", name));
  const thead = el("thead");
  thead.append(head);
  table.append(thead);
  const body = el("tbody");
  for (const run of runs.items) {
    const row = el("tr");
    const button = el("button", "link-button", run.run_id || run.id || "—");
    button.type = "button";
    button.addEventListener("click", () => onSelect(run.run_id || run.id));
    const idCell = el("td");
    idCell.append(button);
    row.append(idCell);
    row.append(
      el("td", "", run.status || "—"),
      el("td", "", formatDate(run.started_at)),
      el("td", "", formatDate(run.finished_at)),
    );
    body.append(row);
  }
  table.append(body);
  host.append(table);
}

function eventRows(event) {
  const row = el("tr");
  row.append(
    el("td", "", event.type || "—"),
    el("td", "", `${event.collection || "—"}:${event.record_id || "—"}`),
    el("td", "", event.field || "—"),
    el("td", "", formatValue(event.before)),
    el("td", "", formatValue(event.after)),
    el("td", "", event.method || "—"),
    el("td", "", formatValue(event.reason)),
  );

  const detailsRow = el("tr", "audit-details-row");
  const cell = el("td");
  cell.colSpan = 7;
  const details = el("details");
  details.append(el("summary", "", "Detalle completo"));
  details.append(el("pre", "audit-json", JSON.stringify(event, null, 2)));
  cell.append(details);
  detailsRow.append(cell);
  return [row, detailsRow];
}

export function renderAudit(app) {
  document.title = "Auditoría · DCIC-Flix26";
  clear(app);

  const view = el("section", "audit-view");
  view.append(el("h1", "page-heading", "Auditoría de la curación"));
  view.append(el("p", "audit-note", "Acceso directo por URL: esta vista no figura en la navegación pública."));
  const summaryHost = el("div", "audit-summary");
  const runsHost = el("section", "audit-block");
  const eventsHost = el("section", "audit-block");
  view.append(summaryHost, runsHost, eventsHost);
  app.append(view);

  const state = {
    runId: null,
    type: "",
    page: 1,
    totalPages: 1,
    sequence: 0,
    summarySequence: 0,
  };
  const controls = el("div", "audit-controls");
  const runSelect = el("select");
  const typeSelect = el("select");
  const pageLabel = el("span", "audit-page", "");
  const previous = el("button", "button", "Anterior");
  const next = el("button", "button", "Siguiente");
  previous.type = "button";
  next.type = "button";
  const tableHost = el("div", "audit-events-table");
  controls.append(
    el("label", "", "Ejecución"), runSelect,
    el("label", "", "Tipo"), typeSelect,
    previous, pageLabel, next,
  );
  eventsHost.append(el("h2", "audit-subheading", "Eventos por registro y campo"), controls, tableHost);

  runSelect.addEventListener("change", () => selectRun(runSelect.value || null));
  typeSelect.addEventListener("change", () => {
    state.type = typeSelect.value;
    state.page = 1;
    loadEvents();
  });
  previous.addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadEvents();
    }
  });
  next.addEventListener("click", () => {
    if (state.page < state.totalPages) {
      state.page += 1;
      loadEvents();
    }
  });

  async function selectRun(runId) {
    state.runId = runId;
    state.page = 1;
    runSelect.value = runId || "";
    await loadSummary(runId);
    if (state.runId === runId) loadEvents();
  }

  async function loadSummary(runId) {
    const sequence = ++state.summarySequence;
    clear(summaryHost);
    summaryHost.append(el("p", "loading-state", "Cargando resumen de auditoría…"));
    try {
      const summary = await getAuditSummary(runId);
      if (sequence !== state.summarySequence) return;
      renderSummary(summaryHost, summary);

      const types = Object.keys(summary.events?.by_type || {}).sort();
      if (!types.includes(state.type)) state.type = "";
      clear(typeSelect);
      const allTypes = el("option", "", "Todos los tipos");
      allTypes.value = "";
      typeSelect.append(allTypes);
      for (const type of types) {
        const option = el("option", "", type);
        option.value = type;
        typeSelect.append(option);
      }
      typeSelect.value = state.type;
    } catch (error) {
      if (sequence !== state.summarySequence) return;
      clear(summaryHost);
      summaryHost.append(errorView(error.message || "No se pudo cargar el resumen", () => loadSummary(runId)));
    }
  }

  async function loadEvents() {
    const sequence = ++state.sequence;
    clear(tableHost);
    tableHost.append(el("p", "loading-state", "Cargando eventos…"));
    try {
      const body = await getAuditEvents({
        runId: state.runId,
        type: state.type,
        page: state.page,
        size: EVENT_PAGE_SIZE,
      });
      if (sequence !== state.sequence) return;
      state.totalPages = Math.max(1, Math.ceil((body.total || 0) / (body.size || EVENT_PAGE_SIZE)));
      pageLabel.textContent = `página ${body.page || 1} de ${state.totalPages} (${body.total || 0} eventos)`;
      clear(tableHost);
      if (!body.items || !body.items.length) {
        tableHost.append(el("p", "", "No hay eventos para estos filtros."));
        return;
      }
      const table = el("table", "audit-table");
      const head = el("tr");
      for (const name of ["Tipo", "Registro", "Campo", "Antes", "Después", "Método", "Motivo"]) {
        head.append(el("th", "", name));
      }
      const thead = el("thead");
      thead.append(head);
      table.append(thead);
      const tbody = el("tbody");
      for (const event of body.items) {
        for (const row of eventRows(event)) tbody.append(row);
      }
      table.append(tbody);
      tableHost.append(table);
    } catch (error) {
      if (sequence !== state.sequence) return;
      clear(tableHost);
      tableHost.append(errorView(error.message || "No se pudieron cargar los eventos", loadEvents));
    }
  }

  async function load() {
    clear(summaryHost);
    summaryHost.append(el("p", "loading-state", "Cargando resumen de auditoría…"));
    try {
      const [summary, runs] = await Promise.all([getAuditSummary(), getAuditRuns(1, RUN_PAGE_SIZE)]);
      renderSummary(summaryHost, summary);
      renderRuns(runsHost, runs, selectRun);

      runSelect.append(el("option", "", "Última ejecución"));
      runSelect.firstChild.value = "";
      for (const run of runs.items || []) {
        const option = el("option", "", run.run_id || run.id || "—");
        option.value = run.run_id || run.id || "";
        runSelect.append(option);
      }
      state.runId = summary.run?.run_id || summary.run?.id || runs.items?.[0]?.run_id || runs.items?.[0]?.id || null;
      runSelect.value = state.runId || "";
      const types = Object.keys(summary.events?.by_type || {}).sort();
      const allTypes = el("option", "", "Todos los tipos");
      allTypes.value = "";
      typeSelect.append(allTypes);
      for (const type of types) {
        const option = el("option", "", type);
        option.value = type;
        typeSelect.append(option);
      }
      await loadEvents();
    } catch (error) {
      clear(summaryHost);
      summaryHost.append(errorView(error.message || "No se pudo cargar la auditoría", load));
    }
  }

  load();
}
