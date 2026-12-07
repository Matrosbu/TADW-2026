# Arquitectura y ciclo de vida

## Arquitectura

### Servicios

| Servicio | Tecnología | Responsabilidad | Redes |
|---|---|---|---|
| `frontend` | nginx 1.27 + SPA en JavaScript puro | Sirve la interfaz, reenvía `/api/*` al gateway y fija la política de seguridad de contenido (CSP) | `edge` |
| `gateway` | Python 3.12, FastAPI | API pública: catálogo, reseñas, auditoría, estado e interacciones; delega recomendaciones | `edge`, `backend`, `data` |
| `ingest-consumer` | Python 3.12, aio-pika, PyMongo | Consume la cola `interactions`, valida y persiste en MongoDB | `backend`, `data` |
| `mongo` | `mongo:8.0` (imagen oficial) | Catálogo, reseñas, auditoría y estado del sistema | `data` |
| `rabbitmq` | `rabbitmq:4-management` (imagen oficial) | Mensajería: ingesta de interacciones y eventos entre servicios | `backend` |
| `cleaner` | Python | Agente de limpieza con LLM, checkpoints y registro de auditoría | `backend`, `data` |
| `recsys` | Python 3.12, FastAPI, scikit-learn, SciPy | Construye índices híbridos en memoria al terminar la curación y sirve recomendaciones | `backend`, `data` |
| `llm` | `llama.cpp` (imagen oficial) + Qwen2.5-1.5B-Instruct | Modelo de lenguaje local; el modelo viaja dentro de la imagen | `backend` |
| `llm-service` | Python 3.12, FastAPI | Prompts, caché y concurrencia sobre `llm`: clasificación de rating, traducción y chat | `backend` |

### Redes y aislamiento

```mermaid
flowchart TB
  user([Navegador]) -->|":8080"| frontend

  subgraph edge["red edge"]
    frontend["frontend<br/>nginx + SPA"]
    gateway["gateway<br/>edge + backend + data"]
  end

  subgraph backend["red backend (interna)"]
    rabbitmq[("RabbitMQ")]
    consumer["ingest-consumer<br/>backend + data"]
    recsys["recsys<br/>backend + data"]
    cleaner["cleaner<br/>backend + data"]
    llmsvc["llm-service<br/>backend"]
    llm["llm<br/>llama.cpp + Qwen2.5<br/>backend"]
  end

  subgraph data["red data (interna)"]
    mongo[("MongoDB")]
  end

  frontend -->|"/api/*"| gateway
  gateway -->|"publica"| rabbitmq
  rabbitmq -->|"entrega"| consumer
  consumer -->|"upsert"| mongo
  gateway -->|"lee"| mongo
  gateway -.->|"recomendaciones"| recsys
  gateway -.->|"traducción y chat"| llmsvc
  cleaner -->|"limpia y audita"| mongo
  cleaner -->|"data.cleaned"| rabbitmq
  rabbitmq -.->|"data.cleaned"| recsys
  recsys -.->|"lee"| mongo
  cleaner -->|"rating por comentario"| llmsvc
  llmsvc -->|"inferencia"| llm
  frontend -.-|"✗ sin ruta ni DNS"| mongo

  linkStyle 13 stroke:#d33,stroke-width:2px,stroke-dasharray:4 4
```

La conexión a MongoDB solo existe en servicios que necesitan persistencia; el frontend pertenece únicamente a `edge` y no puede resolver ni alcanzar el host `mongo`.

| Servicio | `edge` | `backend` (interna) | `data` (interna) |
|---|:---:|:---:|:---:|
| `frontend` | ✔ | | |
| `gateway` | ✔ | ✔ | ✔ |
| `ingest-consumer` | | ✔ | ✔ |
| `rabbitmq` | | ✔ | |
| `mongo` | | | ✔ |
| `llm` | | ✔ | |
| `cleaner` | | ✔ | ✔ |
| `recsys` | | ✔ | ✔ |
| `llm-service` | | ✔ | |

**Por qué esta topología**

- **El frontend no puede alcanzar MongoDB.** Solo comparte red con el gateway. El DNS de Docker únicamente resuelve nombres de servicios que están en una red en común, así que desde el contenedor del frontend `mongo` ni siquiera se resuelve. Todo acceso a datos pasa por el gateway, que valida cada petición.
- **`backend` y `data` son redes internas** (`internal: true`): sin salida a internet y sin acceso desde el host. Lo único expuesto al exterior es el puerto 8080 del frontend; ni MongoDB ni RabbitMQ (ni su consola de administración) publican puertos.
- **Mínimo privilegio.** Cada servicio está solo en las redes que necesita: el consumer no está en `edge`; RabbitMQ no está en `data`; MongoDB no está en `backend`.
- **Ningún servicio necesita internet en ejecución.** El modelo de lenguaje corre dentro de la propia pila (servicio `llm`, solo en `backend`), así que ni el agente de limpieza ni el chat necesitan una API externa ni una clave: no hay secretos de LLM que proteger ni datos que salgan del entorno.

**Cómo comprobarlo**

```bash
docker compose exec frontend getent hosts gateway   # resuelve
docker compose exec frontend getent hosts mongo     # sin salida: no resuelve
docker compose exec frontend getent hosts llm       # sin salida: no resuelve
docker compose exec llm curl -sS -m 5 https://example.com   # falla: backend no tiene salida a internet
docker compose config | grep -B1 -A2 internal       # backend y data son internal: true
```

### Arranque y dependencias

Mongo y RabbitMQ tienen healthchecks (Mongo verifica que el dataset y sus índices ya estén cargados) y los servicios que dependen de ellos esperan con `depends_on: condition: service_healthy`. Los servicios Python reintentan con espera creciente al conectarse a Mongo y RabbitMQ y no asumen que ya están listos. Los datos persisten en los volúmenes `mongo_data` y `rabbitmq_data`; RabbitMQ usa un hostname fijo para que su cola durable sobreviva a `docker compose down` / `up`.

**Ningún servicio depende de que el modelo de lenguaje esté listo** (no hay `depends_on` hacia `llm`): su carga tarda más que la del resto y, si se la esperara, una máquina lenta impediría que `docker compose up` termine. El catálogo, las valoraciones y la interfaz arrancan sin él; quienes lo consumen reintentan hasta que responda.

### Flujo de una valoración (voto + comentario)

```mermaid
sequenceDiagram
  actor U as Usuario
  participant F as frontend (nginx)
  participant G as gateway
  participant M as MongoDB
  participant R as RabbitMQ
  participant C as ingest-consumer

  U->>F: POST /api/interactions
  F->>G: proxy
  G->>G: valida el cuerpo (400 si es inválido)
  G->>M: lee system_state (¿listo?)
  G->>R: publica (persistente, con confirmación)
  G-->>U: 202 Accepted
  R->>C: entrega el mensaje
  C->>C: valida (si falla: cola interactions.dead)
  C->>M: upsert (usuario, película)
  C->>R: ack
```

El cliente nunca espera a la base de datos: el gateway responde `202` apenas RabbitMQ confirma la recepción. Garantías:

- **Sin pérdida de mensajes:** cola durable, mensajes persistentes y confirmación de publicación; el consumer hace `ack` manual solo después de escribir en MongoDB.
- **Absorción de ráfagas y caídas:** si MongoDB no responde, el consumer devuelve el mensaje a la cola (`nack` con reencolado) y sigue vivo; si no hay consumer, los mensajes esperan en la cola. Si RabbitMQ se reinicia, gateway y consumer se reconectan solos.
- **Un voto por usuario y película:** el último reemplaza al anterior (`upsert`). Un mensaje reentregado no duplica nada (índice único parcial sobre `interaction_id`).
- **Mensajes inválidos:** se rechazan sin reencolar y quedan en la cola de mensajes muertos `interactions.dead` para su análisis.

### Contrato de mensajería

Cola `interactions` (durable). Productor: `gateway`. Consumidor: `ingest-consumer`.

```json
{
  "interaction_id": "uuid-v4",
  "user_id": "usr_0001",
  "movie_id": "573a1397f29313caabce8475",
  "rating": 4,
  "comment": "texto de 1 a 1000 caracteres",
  "ts": "2026-11-25T12:00:00Z"
}
```

| Elemento | Detalle |
|---|---|
| Validación | `user_id` entre `usr_0001` y `usr_2000`; `movie_id` de 24 hexadecimales y película existente; `rating` entero de 1 a 5; `comment` de 1 a 1000 caracteres; `ts` en UTC |
| Mensajes muertos | exchange `interactions.dlx` (direct) → cola `interactions.dead` |
| Tipos en MongoDB | `movie_id` se guarda como `ObjectId` y `date` como `ISODate` |

Cada servicio declara sus colas e intercambios al arrancar, de forma idempotente: no hace falta configurar nada en RabbitMQ a mano.

### Arranque en frío vs. caliente

La fuente de verdad del estado es el documento `system_state` (`_id: "pipeline"`) en MongoDB; los eventos de RabbitMQ solo avisan, así un servicio que arranca tarde no pierde ninguna señal.

```json
{
  "cleaning": {
    "status": "pending | running | done | failed",
    "version": 1,
    "run_id": "uuid-v4",
    "step": "impute_ratings",
    "progress": { "done": 842, "total": 842 },
    "steps": {
      "dedupe_movies": { "status": "done", "started_at": "...", "finished_at": "..." },
      "normalize_movies": { "status": "done", "started_at": "...", "finished_at": "..." },
      "clean_reviews": { "status": "done", "started_at": "...", "finished_at": "..." },
      "dedupe_votes": { "status": "done", "started_at": "...", "finished_at": "..." },
      "impute_ratings": { "status": "done", "started_at": "...", "finished_at": "..." },
      "finalize": { "status": "done", "started_at": "...", "finished_at": "..." }
    },
    "stats": { "movies_deduped": 697, "reviews_deleted": 2847, "ratings_llm_imputed": 2130, "duration_seconds": 23.2 },
    "llm": { "calls": 842, "cache_hits": 0, "failed": 0, "duration_ms": 2408 },
    "warnings": [],
    "started_at": "...",
    "finished_at": "...",
    "error": null
  },
  "recsys": { "status": "pending | building | ready" }
}
```

El `cleaner` es el único que escribe `cleaning.*`; el futuro `recsys` escribirá `recsys.*`. El gateway deriva una fase y la expone en `GET /api/status`:

| Fase | Condición | Catálogo y reseñas previas | Recomendaciones y nuevas valoraciones |
|---|---|:---:|:---:|
| `curating` | `cleaning.status` es `pending` o `running` (o no hay documento) | Disponible | Bloqueadas |
| `error` | `cleaning.status == failed` | Disponible | Bloqueadas |
| `indexing` | limpieza lista, `recsys.status != ready` | Disponible | Bloqueadas |
| `ready` | ambos listos | Disponible | Habilitadas |

- **Bloqueo en el servidor, no solo en la interfaz:** mientras la fase no sea `ready`, `POST /api/interactions` responde `503` con `Retry-After`.
- **La ingesta sigue desacoplada de MongoDB:** si Mongo no responde al consultar el estado, el gateway acepta el voto solo si la última fase conocida fue `ready` (RabbitMQ lo absorbe). Si nunca pudo leer el estado, lo rechaza.
- **Interfaz:** un aviso muestra el paso y el progreso de la curación, el formulario de valoración permanece deshabilitado y, al pasar a `ready`, se habilita solo (sin recargar) y el catálogo se actualiza con los datos ya limpios. Si la limpieza falla, muestra el error y el detalle de `cleaning.error`.
- **Arranque en caliente:** si `cleaning.status` ya es `done` para la versión actual, el agente de limpieza no repite el proceso. Medido: **2,2 s** de punta a punta, incluyendo el arranque del contenedor.
- **Índice de recomendaciones:** `recsys` guarda un snapshot versionado en el volumen `recsys_index_data`. En arranques posteriores lo carga cuando coincide con el `run_id`, la configuración y las interacciones persistidas; si no es válido, reconstruye el índice. `/health` sigue siendo liveness para no bloquear el catálogo durante el cold start; `/ready` y `system_state.recsys.status` indican cuándo se pueden usar las recomendaciones.
- **Reanudación:** si el proceso se corta con `status = running`, el siguiente arranque conserva el `run_id` y omite las etapas ya marcadas como `done`; las etapas idempotentes se pueden repetir sin duplicar datos ni eventos. La etapa `finalize` siempre se ejecuta para completar el estado.

Cuando la limpieza termina, el `cleaner` publica en el exchange `pipeline` (topic, durable) el evento `data.cleaned`, con routing key `data.cleaned` y cola durable `recsys.cleaned`:

```json
{
  "event": "data.cleaned",
  "run_id": "uuid-del-run",
  "version": 1,
  "cleaned_at": "2026-11-30T22:36:47Z",
  "stats": { "movies": 19145, "reviews": 58641, "junk_reviews_deleted": 1583, "ratings_llm_imputed": 2130 }
}
```

El mensaje se publica **después** de persistir `cleaning.status = "done"`, con confirmación de RabbitMQ y hasta tres intentos. Si aun así falla, la limpieza queda completa, se agrega un warning y el arranque en caliente no republica el evento.
