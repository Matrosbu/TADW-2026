# DCIC-Flix26

Plataforma web de catálogo cinematográfico construida con microservicios y Docker Compose. Integra MongoDB, RabbitMQ, un agente de curación de datos asistido por un modelo de lenguaje local y un motor híbrido de recomendaciones.

## Ejecución

Requisitos: Docker Desktop con Docker Compose v2.

```bash
docker compose up --build
```

Abrir <http://localhost:8080>. No se requieren migraciones, configuración manual de colas ni claves de API. La primera construcción descarga el modelo local y puede tardar varios minutos; ver [Ejecución y limitaciones](docs/operations.md).

Para repetir un arranque en frío, `docker compose down -v` elimina los volúmenes persistentes de MongoDB, RabbitMQ y el índice de recomendaciones. **Esto borra sus datos**; luego ejecutar de nuevo `docker compose up --build`. En los reinicios normales, omitir `-v` para conservarlos.

## Arquitectura y redes

Para acceder a las APIs, el frontend solo se comunica con el gateway. Las redes `backend` y `data` son internas; MongoDB no comparte una red con el frontend, por lo que este no puede resolver su nombre ni conectarse directamente.

```mermaid
flowchart LR
  browser[Navegador] -->|":8080"| frontend
  frontend -->|"/api/*"| gateway
  gateway -->|lecturas| mongo[(MongoDB)]
  gateway -->|publica interacciones| rabbitmq[(RabbitMQ)]
  rabbitmq --> consumer[ingest-consumer]
  consumer -->|persiste| mongo
  cleaner[cleaner] -->|limpia y audita| mongo
  cleaner -->|data.cleaned| rabbitmq
  rabbitmq --> recsys[recsys]
  recsys -->|índice inicial| mongo
  gateway -.->|recomendaciones| recsys
  gateway -.->|traducción y chat| llmservice[llm-service]
  cleaner -.->|imputación de ratings| llmservice
  llmservice --> llm[LLM local]
```

| Red | Servicios |
|---|---|
| `edge` | `frontend`, `gateway` |
| `backend` (interna) | `gateway`, `rabbitmq`, `ingest-consumer`, `cleaner`, `recsys`, `llm-service`, `llm` |
| `data` (interna) | `gateway`, `ingest-consumer`, `cleaner`, `recsys`, `mongo` |

Las valoraciones se envían al gateway, que las publica en RabbitMQ; un consumidor desacoplado las valida y las persiste en MongoDB. El navegador no accede directamente ni a MongoDB ni al broker. La justificación completa y el detalle del ciclo de vida están en [Arquitectura y ciclo de vida](docs/architecture.md); las decisiones de aislamiento, en [Seguridad](docs/security.md).

## Curación de datos y arranque en frío

MongoDB importa el dataset inicial desde `dataset/`. El agente `cleaner` aplica reglas determinísticas para deduplicar y normalizar películas, limpiar reseñas y resolver votos duplicados. Para ratings nulos o inválidos con comentarios útiles, usa el LLM local para inferir una calificación y registra el resultado y su justificación. No se inventa una nota cuando el texto no aporta información suficiente.

Durante la curación e indexación inicial, el frontend muestra el estado y permite explorar el catálogo, las fichas y las reseñas previas. Las recomendaciones y las nuevas valoraciones permanecen bloqueadas hasta que el sistema confirme que está listo; entonces se habilitan automáticamente. En los arranques posteriores, los volúmenes conservan el estado saneado y el índice para evitar repetir el trabajo cuando siguen siendo válidos.

El detalle de las etapas, el modelo y los resultados de la limpieza está en [Curación de datos y uso del LLM](docs/data-curation.md). Los estados y la coordinación entre servicios se describen en [Arranque en frío vs. caliente](docs/architecture.md#arranque-en-frío-vs-caliente).

## Auditoría

La ruta directa [`/audit`](http://localhost:8080/audit) permite inspeccionar la ejecución de limpieza: muestra métricas consolidadas y eventos individuales con comparaciones de antes y después. No está enlazada desde la navegación pública. Los datos se consultan mediante los endpoints de auditoría del gateway.

Más información: [Auditoría de la curación](docs/audit.md) y [contratos de la API](docs/api.md).

## Motor de recomendaciones

El recomendador combina:

- **Contenido:** TF-IDF sobre géneros, directores, reparto, título y sinopsis, con similitud coseno entre películas.
- **Colaboración:** similitud entre películas a partir de las valoraciones de usuarios, atenuada cuando hay pocas valoraciones compartidas.
- **Ranking híbrido:** combinación de ambas señales con una medida de calidad basada en ratings de la comunidad e IMDb.

Los índices y las recomendaciones por usuario se preparan antes de atender consultas y se guardan en un snapshot persistente. Las peticiones HTTP no reentrenan el modelo ni calculan similitudes sobre todo el catálogo; el objetivo de latencia documentado es p95 menor a 100 ms. La [documentación del recomendador](docs/recommendations.md) explica el ranking, la invalidación del snapshot y cómo reproducir la medición.

## Integraciones con LLM en la interfaz

- **Traducción:** permite traducir sinopsis y reseñas al español desde la ficha de una película, conservando la opción de volver al original.
- **Chat cinéfilo:** está disponible en el catálogo y en las fichas. Para una película, el gateway recupera su contexto; en el catálogo, construye un contexto relevante desde los datos disponibles.

El modelo corre localmente y el navegador se comunica únicamente con el gateway. Detalles: [Integraciones con LLM](docs/llm-integrations.md).

## Documentación

La documentación detallada y organizada por tema está en [`docs/`](docs/README.md):

| Tema | Documento |
|---|---|
| Arquitectura, redes, mensajería y ciclo de vida | [architecture.md](docs/architecture.md) |
| Ejecución, configuración y limitaciones | [operations.md](docs/operations.md) |
| API y contratos HTTP | [api.md](docs/api.md) |
| Reglas de limpieza e integración del LLM | [data-curation.md](docs/data-curation.md) |
| Métricas y eventos de auditoría | [audit.md](docs/audit.md) |
| Estrategia y rendimiento del recomendador | [recommendations.md](docs/recommendations.md) |
| Traducción y chat en la interfaz | [llm-integrations.md](docs/llm-integrations.md) |
| Aislamiento y seguridad | [security.md](docs/security.md) |
| Enunciado y rúbrica | [enunciado.md](enunciado.md) · [PDF](docs/ENUNCIADO_PROYECTO_FINAL_TADW_2026.pdf) |
