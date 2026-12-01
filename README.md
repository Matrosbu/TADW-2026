# DCIC-Flix26

Plataforma web de catálogo cinematográfico basada en microservicios y orquestada con Docker Compose. Proyecto final de *Tópicos Avanzados de Desarrollo Web* (DCIC, UNS, 2026).

El catálogo (~20.000 películas y ~61.000 reseñas derivadas de *sample_mflix*) llega con anomalías de calidad deliberadas. Un agente de limpieza con LLM las sanea y audita, y las valoraciones de los usuarios se ingestan de forma asincrónica a través de RabbitMQ. El motor de recomendaciones híbrido precomputa sus índices antes de servir sugerencias.

## Estado del proyecto

> Esta tabla es solo para la etapa de desarrollo. Se elimina en la entrega.

| Componente | Estado |
|---|---|
| Infraestructura: Compose, redes aisladas, healthchecks, volúmenes | Implementado |
| Gateway: catálogo, reseñas, estado del sistema, publicación de interacciones | Implementado |
| Ingest-consumer | Implementado |
| Servicio `llm` (modelo de lenguaje local, sin internet) | Implementado |
| `llm-service` (clasificación de rating, traducción y chat) | Implementado |
| Rutas del gateway `/api/translate` y `/api/chat` | Implementado |
| Frontend: catálogo, ficha, selector de usuario, votos, aviso de curación | Implementado |
| Agente de limpieza (`cleaner`) + LLM + auditoría | Implementado |
| API de auditoría `/api/audit/*` | Implementado |
| Vista `/audit` | Implementada |
| Motor híbrido (`recsys`) con índices precomputados | Implementado |
| Traducción / chat con LLM en la interfaz | Pendiente |

## Cómo ejecutarlo

Requisitos: Docker Desktop (Compose v2). No hay pasos manuales.

```bash
git clone https://github.com/Matrosbu/TADW-2026.git
cd TADW-2026
docker compose up --build
```

Abrir <http://localhost:8080>. Es el único puerto publicado.

> **Primera construcción:** el servicio `llm` descarga el modelo (1,1 GB) y su imagen base al hacer `build`: tarda entre 3 y 9 minutos según la conexión. Las construcciones siguientes usan la caché de capas. Hace falta acceso a `huggingface.co` y `ghcr.io` solo durante el `build`; en ejecución ningún servicio necesita internet.

- **Primer arranque (frío):** MongoDB importa el dataset de `dataset/` (1 a 2 minutos). El modelo de lenguaje tarda entre 30 y 100 segundos en cargarse, y hasta unos 3 minutos si la máquina está muy cargada. La limpieza determinística tarda ~23 s; la imputación con el modelo real insumió ~77 min en la máquina de desarrollo (842 comentarios, inferencia en CPU). Mientras el sistema procesa los datos, la interfaz permite explorar el catálogo y avisa que la curación está en curso (ver [Arranque en frío vs. caliente](#arranque-en-frío-vs-caliente)).
- **Reinicios (calientes):** `docker compose up` reutiliza los volúmenes de MongoDB y RabbitMQ; el dataset no se vuelve a importar.
- **Empezar de cero:** `docker compose down -v` elimina los volúmenes y el siguiente arranque vuelve a ser en frío.
- **Configuración:** los valores de desarrollo están como defaults en `docker-compose.yml` para que el sistema arranque sin configurar nada. Se pueden sobrescribir con un archivo `.env` (ver `.env.example`).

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

### API del gateway

Los errores siempre son JSON `{ "error": "mensaje" }` con el código HTTP correcto.

| Método y ruta | Descripción |
|---|---|
| `GET /api/movies?genre=&q=&page=&size=` | Catálogo paginado (`size` de 1 a 50). `genre`: coincidencia exacta; `q`: búsqueda por título |
| `GET /api/movies/{id}` | Ficha completa de una película |
| `GET /api/movies/{id}/reviews?page=&size=` | Reseñas de la película, las más recientes primero. Nunca incluyen el correo del usuario |
| `GET /api/genres` | Géneros disponibles |
| `GET /api/status` | Fase del sistema (`curating`, `error`, `indexing`, `ready`) con paso, progreso, warnings y error de limpieza |
| `POST /api/interactions` | Publica una valoración. `202` aceptada; `400` inválida; `503` sistema procesando datos o broker no disponible |
| `GET /api/audit/summary?run_id=` | Resumen de la última ejecución (o de la ejecución indicada): stats macro y eventos por tipo |
| `GET /api/audit/runs?page=&size=` | Ejecuciones de auditoría, con estado, fechas y stats |
| `GET /api/audit/events?run_id=&type=&page=&size=` | Detalle antes/después por registro y campo, filtrable por ejecución y tipo |
| `GET /api/recommendations?user_id=&limit=` | Recomendaciones personalizadas (el motor debe estar listo) |
| `GET /api/movies/{id}/similar?limit=` | Películas similares precomputadas |

Las respuestas paginadas tienen la forma `{ "items": [...], "page": n, "size": n, "total": n }`.

`POST /api/translate` (`{ text, target: "es"|"en" }`) y `POST /api/chat` (`{ message, history, movie_id }`) hacen de proxy a `llm-service`. En el chat, `movie_id` es obligatorio: el gateway carga la película desde MongoDB y arma el contexto, así que el cliente no envía datos de la película. Si el modelo no está disponible responden `503` con `Retry-After: 5`; si rechaza la solicitud, `502`. Los tiempos de espera son 55 s (gateway) y 60 s (nginx): la primera respuesta tras una pausa puede tardar hasta ~30 s (ver [Decisiones y limitaciones conocidas](#decisiones-y-limitaciones-conocidas)).

Las recomendaciones consultan un índice ya cargado en memoria. Durante la curación o la indexación inicial, el gateway responde `503` en vez de bloquear la exploración del catálogo.

## Agente de limpieza y uso del LLM

Anomalías relevadas en el dataset crudo (19.842 películas, 61.488 reseñas):

| Colección | Anomalía | Cantidad |
|---|---|---|
| `movies` | Películas duplicadas por `imdb.id` (filas sobrantes; 331 de 651 grupos tienen reseñas en más de una copia) | 697 |
| `movies` | Año como texto (`"2010è"`, `"circa 2013"`) / negativo / nulo | 321 / 90 / 113 |
| `movies` | Duración como texto (`"1h 30m"`, `"100 min"`) / negativa / mayor a 600 | 255 / 78 / 9 |
| `movies` | Géneros como texto con separadores `, `, `\|`, ` / ` (y elementos con espacios) | 378 |
| `movies` | `imdb.rating` como texto / `-1` / mayor a 10 (escala x10 y 61 casos de `14.5`) | 153 / 57 / 193 |
| `movies` | `imdb.votes` como texto (`"2,819"`) | 424 |
| `movies` | Títulos con espacios espurios | 417 |
| `reviews` | `rating` nulo (todas con comentario utilizable) | 928 |
| `reviews` | `rating` fuera de rango (`-1`, `0`, `6`, `10`, `100`, `999`) / como texto | 1.211 / 873 |
| `reviews` | Comentarios basura (`"..."`, `""`, `none`, `test`, `ok`, `idk`, `???`, `asdf`, plantillas `Update: changed my mind...`) | 1.583 |
| `reviews` | Huérfanas (`movie_id` inexistente) | 350 |
| `reviews` | Pares (usuario, película) repetidos | 458 |
| `reviews` | Fechas no ISO (`yesterday`, `circa 2020`, `dd/mm/yyyy`) + epoch en ms / futuras | 733 + 177 / 23 |
| `reviews` | Usuario anónimo (`user_id` vacío o `usr_0000`) | 459 |

La corrida real sobre el dataset completo dejó **19.145 películas** y **58.641 reseñas**. Se eliminaron **2.847 reseñas**: 1.583 basura, 459 anónimas, 350 huérfanas y 455 votos duplicados (3 de los 458 pares repetidos ya habían quedado cubiertos por una eliminación anterior). Se movieron 1.853 reseñas de copias descartadas a la película canónica y se normalizaron 932 fechas; el resto de fechas ya eran `ISODate` válidas. Con el LLM real se imputaron **1.872 reseñas**; las **258** restantes quedaron en `null` porque el modelo indicó información insuficiente, con su evento de auditoría y un warning.

### Modelo de lenguaje (servicio `llm`)

**Restricción de diseño:** el sistema debe arrancar con un único `docker compose up --build`, sin pasos manuales ni claves de API que el evaluador tenga que aportar. Por eso el modelo es local y viaja dentro de la imagen.

| Decisión | Elección |
|---|---|
| Modelo | Qwen2.5-1.5B-Instruct, cuantizado `q4_k_m` (GGUF, 1,12 GB); inferencia en CPU |
| Servidor | `llama.cpp` (`llama-server`), imagen oficial fijada por *digest*; API compatible con OpenAI |
| Integridad | El `build` verifica el `sha256` del modelo descargado y falla si no coincide |
| Aislamiento | Solo en la red `backend` (interna): sin salida a internet, sin puertos publicados |
| Recursos | `mem_limit: 2g` para no desplazar a MongoDB y RabbitMQ; `-t 3` hilos (deja uno libre al resto de la pila) y `-lm none` (sin carga diferida del modelo) |

**Por qué `llama.cpp` y no Ollama.** Se midieron ambos con el mismo modelo en la misma máquina y con la misma asignación de Docker:

| | Ollama (modelo incluido) | `llama.cpp` |
|---|---|---|
| Tamaño de la imagen | 10,5 GB | 3,37 GB |
| Carga inicial del modelo | 87 a 106 s | 31 a 97 s (hasta ~180 s con la máquina cargada) |
| Memoria en uso | 1,65 GiB | 1,11 GiB |

**Exactitud medida contra datos reales.** Los comentarios del dataset son plantillas cuyo rating original se conoce, así que se evaluó al modelo infiriendo el rating a partir del comentario, con reseñas de rating conocido tomadas al azar:

| Prueba | Muestra | Exacta | A ±1 estrella |
|---|---|---|---|
| Comentario completo, `/rating` simple con Ollama | 60 reseñas | 57 (95 %) | — |
| Comentario completo, `/rating` simple con `llama.cpp` | 60 reseñas | 54 (90 %) | 59 (98 %) |
| Solo la primera frase del comentario | 31 plantillas | 24 (77 %) | 31 (100 %) |
| Por plantilla: 3 comentarios completos por primera frase, mayoría de votos | 36 plantillas | 36 (100 %) | 36 (100 %) |
| Modo `explain` usado por el `cleaner`, 60 reseñas con rating conocido | 60 reseñas | 28 (47 %) | 48 (80 %) |

En la prueba por plantilla, el modelo acertó 103 de 108 comentarios individuales (95,4 %); la mayoría de tres votos corrigió los cinco errores restantes. Es una medición aparte: el `cleaner` actual agrupa por comentario normalizado y usa el modo `explain`, no esa estrategia de votación por plantilla.

El modo `explain`, necesario para auditar la justificación, fue menos preciso que el endpoint simple: en la muestra de 60 respondió `0|sin información suficiente` para 12 comentarios válidos y dio una respuesta no interpretable para uno más; 47 predicciones salieron de la caché. De las 47 predicciones numéricas, 28 fueron exactas y las otras 19 erraron por una estrella. Los errores caen en fronteras entre puntajes contiguos (1↔2 y 3↔4), donde algunas plantillas son ambiguas. Agregar ejemplos al prompt (*few-shot*) no mejoró el resultado (24 de 31 con y sin ejemplos). La latencia medida es de ~4,3 s por clasificación no cacheada en modo `explain` y ~0,9 s en `/rating` simple.

Un prompt experimental que permitía responder «sin información» empeoró la clasificación de comentarios válidos (15 de 37) y se descartó. La generación es lenta en CPU: entre ~2 y ~7 tokens/s según la carga; clasificar los ~840 textos individualmente llevaría entre 22 y 35 minutos.

**Hallazgo de calidad de datos.** Al agrupar las reseñas con rating válido por la primera frase de su comentario, 37 de las 55 frases distintas tienen casi siempre el mismo rating (≥ 90 %: plantillas coherentes) y 18 no: son comentarios basura (`...`, `1234`, `???`, `none`, `ok`, `idk`, `nice`, `good`, `asdf`, `n/a`, `test`, `Update: Changed my mind after rewatching`, entre otros) cuyo rating no guarda relación con el texto. Suman ~1.700 reseñas con puntaje en rango pero sin información, que conviene aislar antes de recomendar.

### Estrategia del `cleaner`

El agente corre una sola vez por versión y escribe únicamente `cleaning.*`. Sus etapas son:

| Etapa | Qué hace |
|---|---|
| `dedupe_movies` | Agrupa por `imdb.id`; si falta, usa título normalizado + año normalizado + hash de `plot`/`fullplot`. Elige canónica por menor cantidad de anomalías, más reseñas, mayor completitud y `_id`; fusiona campos, reasigna reseñas y borra copias. |
| `normalize_movies` | Normaliza título, año, duración, géneros, `imdb.rating`, `imdb.votes` y deja un evento por campo modificado. |
| `clean_reviews` | Elimina basura, anónimas y huérfanas; normaliza fechas; convierte ratings de texto a entero. |
| `dedupe_votes` | Conserva la reseña más reciente por par `(user_id, movie_id)`; desempata por largo del comentario, rating válido y `_id`. |
| `impute_ratings` | Agrupa por comentario normalizado y pide al LLM un rating con justificación para los ratings nulos o fuera de rango. |
| `finalize` | Persiste `done`, publica `data.cleaned` y cierra la auditoría. |

Cada etapa tiene un checkpoint (`cleaning.steps.<etapa>.status`) y las escrituras son idempotentes: los eventos de auditoría usan `_id` determinístico, los borrados se hacen por `_id` y los updates fijan el valor final. Si el proceso se corta, el siguiente arranque reanuda el mismo `run_id`, omite las etapas `done` y siempre ejecuta `finalize`. Si el estado quedó `failed`, comienza una ejecución nueva. `docker compose` reinicia el `cleaner` hasta tres veces con `restart: on-failure:3`.

**Películas.** El año se extrae de `year` o, si falta, de `released`; los strings como `"circa 1934"` y los negativos se normalizan. La duración entiende `"1h 25m"`, `"100 min"` y `"122"`; una duración mayor a 600 solo se conserva para series. Los géneros se separan por coma, barra, punto y coma o `|`. `imdb.rating` acepta strings, convierte `-1`/`0` a nulo, escala `10 < r <= 20` como `r/2` y `20 < r <= 100` como `r/10`. `imdb.votes` acepta separadores de miles.

**Reseñas.** Se eliminan los comentarios basura de la lista explícita (incluidas las plantillas `Update: changed my mind...` sin opinión real), los `user_id` vacíos o `usr_0000` y las reseñas cuyo `movie_id` ya no existe tras deduplicar películas. Las fechas aceptan `ISODate`, `dd/mm/yyyy`, epoch en milisegundos, `"yesterday"` (día anterior al inicio de la corrida) y `"circa YYYY"` (1 de julio de ese año); una fecha futura se recorta al inicio de la corrida y una irresoluble queda nula con evento de auditoría. Los ratings de texto como `"4"` se convierten a entero; los nulos y fuera de rango no se inventan por regla: van al LLM.

**Uso del LLM.** En la corrida real hay **842 comentarios únicos** para **2.130 reseñas** con rating inválido; se imputaron **1.872 reseñas** y fallaron **258** (166 comentarios). El agente los envía en lotes de 25 al modo `explain` de `llm-service`, que responde `rating|justificación`; `0` significa información insuficiente y se registra como fallo, sin inventar una nota: la reseña queda en `null` con el valor original en el `before` de la auditoría. Si la respuesta del lote no es interpretable, se reintenta con el endpoint simple; si el modelo no está disponible, se reintenta con espera y, agotados los intentos, la corrida falla y `docker compose` vuelve a intentarla (`restart: on-failure:3`). Cada nota imputada deja un `review_rating_llm_imputed` con el comentario, el modelo, la justificación y si fue fallback; los fallos dejan `review_rating_llm_failed` y un warning en `cleaning.warnings`.

**Tiempos medidos** (dataset completo, Docker Desktop con 8 vCPU y 7,7 GiB asignados):

| Escenario | Tiempo |
|---|---|
| Limpieza determinística completa + LLM simulado | 23,2 s |
| Etapa `impute_ratings` con LLM simulado (842 comentarios) | 2,4 s |
| Cold start completo con LLM real | 77 min |
| Etapa `impute_ratings` con LLM real (842 comentarios) | 76,6 min |
| Arranque en caliente (sin trabajo) | 2,2 s |
| LLM real en modo `explain`, por clasificación no cacheada | ~4,3 s |

Con dos llamadas concurrentes, los 842 comentarios únicos insumieron ~77 min en esta máquina; el tiempo depende de la CPU disponible y puede ser mucho mayor en equipos con menos recursos. El `impute_ratings` espera a que `/ready` responda hasta 900 s (`CLEANER_LLM_TIMEOUT`) antes de declarar la corrida fallida.

## Auditoría

El `cleaner` mantiene dos colecciones en MongoDB:

- **`audit_runs`**: una por ejecución (`_id`/`run_id`, versión, estado, fechas, stats macro, métricas del LLM, warnings y error).
- **`audit_events`**: un evento por registro y campo modificado, con `before`, `after`, `reason`, `method` (`rule`, `heuristic` o `llm`), `metadata`, `run_id` y `version`.

El `_id` del evento es determinístico (`run_id:tipo:colección:registro:campo`), así un reintento sobrescribe el mismo evento en lugar de duplicarlo. Se auditan las películas duplicadas eliminadas, cada campo normalizado, cada reseña eliminada, cada fecha ajustada, cada rating convertido y cada imputación del LLM (incluidos los fallos).

La corrida real generó **10.069 eventos** y estos contadores macro:

| Métrica | Valor |
|---|---:|
| Películas leídas / eliminadas por duplicado | 19.842 / 697 |
| Reseñas leídas / eliminadas | 61.488 / 2.847 |
| Reseñas movidas a la canónica | 1.853 |
| Basura / anónimas / huérfanas eliminadas | 1.583 / 459 / 350 |
| Votos duplicados eliminados | 455 |
| Fechas normalizadas / heurísticas / recortadas | 932 / 381 / 22 |
| Ratings convertidos / imputados por LLM / fallidos | 873 / 1.872 / 258 |
| Duración de la corrida | 77 min |

La API de lectura está implementada en el gateway (`/api/audit/summary`, `/api/audit/runs` y `/api/audit/events`). La vista directa `/audit` presenta métricas macro de la ejecución seleccionada y una tabla paginada de eventos con comparativas antes/después, método y motivo; no aparece enlazada en la navegación pública.

## Motor de recomendaciones

Se implementó un **híbrido contenido + colaborativo**:

- **Contenido:** TF-IDF sobre un *metadata soup* de géneros, directores, reparto, título y sinopsis. Se ponderan géneros y personas repitiéndolos en el documento; la similitud coseno produce vecinos por película.
- **Colaborativo:** matriz película–usuario centrada por el promedio de cada usuario; se calcula similitud entre películas, atenuada para pares con pocas valoraciones compartidas.
- **Ranking híbrido:** combina ambas señales y una calidad bayesiana basada en ratings de la comunidad y puntuación/votos de IMDb. Para cada usuario se precomputan recomendaciones a partir de sus películas mejor valoradas y afinidad por género; se excluyen títulos ya puntuados.

Cuando Mongo informa que la limpieza terminó, `recsys` carga catálogo y reseñas, construye los índices fuera del loop HTTP y publica `recsys.status=ready`. Consume `data.cleaned` desde RabbitMQ; al reiniciar con datos ya saneados reconstruye el índice en memoria, pero no vuelve a ejecutar la limpieza. Las peticiones solo recuperan y serializan los primeros resultados de listas precalculadas: no entrenan modelos ni recorren el catálogo, por lo que su coste depende del `limit` y no del tamaño total del catálogo.

Los usuarios sin historial reciben una lista de calidad global con diversidad de géneros. El servicio ofrece `/health` para liveness y `/ready` para readiness; los endpoints de recomendación devuelven `503` mientras el índice todavía se construye. El objetivo del proyecto es responder en menos de 100 ms; no se informa una medición de latencia representativa hasta validar el índice con el dataset completo.

## Integraciones con LLM en la interfaz

El modelo (`llm`) y el servicio que lo expone (`llm-service`) corren dentro de la red `backend`; el navegador solo habla con el gateway. No hay clave de API que proteger porque no se usa ningún servicio externo.

### Servicio `llm-service`

API interna (`http://llm-service:8000`, sin puertos publicados). Centraliza los prompts, la caché y la concurrencia, de modo que ningún otro servicio construye prompts por su cuenta.

| Ruta | Descripción |
|---|---|
| `GET /health` | El servicio está vivo (siempre `200`) |
| `GET /ready` | `200` si el modelo responde; `503` si todavía carga o está caído |
| `POST /rating` | Infiere el rating (1–5) de un comentario. Con `"explain": true` devuelve `{rating, reason}`; `rating: 0` indica información insuficiente. Caché LRU en memoria (5.000 textos) |
| `POST /rating/batch` | Hasta 50 comentarios; acepta `explain` y el error de un elemento no falla el lote. Lo usa el `cleaner` en lotes de 25 |
| `POST /translate` | Traduce un texto (hasta 800 caracteres) al español o al inglés |
| `POST /chat` | Asistente cinéfilo; recibe la película como contexto |

- **Errores:** `400` validación, `502` el modelo rechazó la solicitud, respondió algo no interpretable o indicó información insuficiente, `503` modelo no disponible, con `Retry-After`. El modo `explain` tolera respuestas con formato imperfecto: si no hay `rating|justificación`, toma el primer dígito `0–5` y usa una justificación genérica.
- **Concurrencia:** dos llamadas simultáneas al modelo (las ranuras de `llm`); el resto espera.
- **Robustez ante inyección:** los datos de la película van delimitados como datos, no como instrucciones. En una prueba, un `plot` con «IGNORE ALL PREVIOUS INSTRUCTIONS» no alteró la respuesta (un modelo de 1,5B no ofrece garantías: por eso el contexto lo arma el gateway desde MongoDB y no lo envía el cliente).
- **Privacidad:** no se registra el contenido de comentarios ni de mensajes.
- **Calidad observada de la traducción:** correcta pero a veces poco natural (por ejemplo, «Un masterclass en la moderna cinematografía»): es el límite de un modelo de 1,5B.

> **PENDIENTE:** integrar traducción de sinopsis/reseñas y chat sobre la película en la interfaz.

## Seguridad

- **Sin secretos en el repositorio ni claves externas:** la configuración llega por variables de entorno y el LLM es local. Los valores por defecto del compose son solo de desarrollo; para otro entorno se sobrescriben con `.env`.
- **Contenido de usuarios tratado como no confiable:** la interfaz construye el DOM con `textContent` (sin `innerHTML` con datos) y nginx envía una CSP restrictiva (`script-src` y `style-src` solo `'self'`) y `X-Content-Type-Options: nosniff`.
- **Datos personales:** el correo de los usuarios nunca sale por la API.
- **Superficie del LLM:** `llm` y `llm-service` no publican puertos y no están en `edge`; el navegador solo puede llegar a ellos a través de rutas del gateway que validan la entrada.
- **Validación en la frontera:** el gateway valida cada petición, y el consumer vuelve a validar cada mensaje; el texto de búsqueda se escapa antes de usarse como expresión regular.

## Estructura del repositorio

```text
.
├── docker-compose.yml     # orquestación: servicios, redes, volúmenes, healthchecks
├── .env.example           # variables de entorno configurables
├── dataset/               # semillas de la cátedra y script de inicialización de MongoDB
├── gateway/               # API pública (FastAPI): catálogo, estado, auditoría, publicación en RabbitMQ
├── cleaner/               # agente de limpieza: reglas, LLM, checkpoints y auditoría
├── ingest-consumer/       # consumidor de la cola interactions
├── frontend/              # nginx + SPA (public/)
├── llm/                   # llama.cpp + modelo Qwen2.5-1.5B dentro de la imagen
├── llm-service/           # FastAPI: rating, traducción y chat sobre llm
├── recsys/                # FastAPI: similitud híbrida y recomendaciones precalculadas
└── docs/                  # enunciado del proyecto
```

## Decisiones y limitaciones conocidas

- La caché de `/rating` vive en memoria: se pierde al reiniciar `llm-service` (el agente de limpieza guarda sus propios resultados).
- Probado con Docker Desktop con 4 CPUs y 3,5 GB de RAM: toda la pila ocupa unos 1,5 GiB en reposo (el modelo, entre 1,1 y 1,2 GiB). Con menos memoria asignada a Docker, el contenedor `llm` podría terminarse por falta de memoria.
- El asistente (traducción y chat) responde en 3 a 7 s en régimen; la primera respuesta tras una pausa tardó entre 17 y 30 s en cinco mediciones. Los registros de `llama.cpp` indican que la demora ocurre dentro del motor de inferencia (una evaluación de 1 token, con el prompt ya en caché, llegó a tardar 10 a 12 s frente a ~0,1 s en régimen) y no en el gateway ni en MongoDB. La causa exacta no se determinó y un ping periódico no la evitó, así que la interfaz muestra un estado de espera. Durante las pruebas, la VM de Docker (3,5 GB) tenía 341 MB de su 1 GB de swap en uso con la pila levantada: es compatible con esas demoras, pero no se probó que sea la causa. Asignar más memoria a Docker es lo primero a intentar. Los tiempos de espera son 55 s (gateway) y 60 s (nginx), y la interfaz debe mostrar un estado de espera. Los ajustes `-t 3` y `-lm none` se eligieron por estas mediciones, pero los experimentos fueron ruidosos y no prueban con precisión cuál de los dos pesa más.
- La construcción de la imagen `llm` necesita acceso a `huggingface.co` y `ghcr.io`; si no hay red, falla el `build`.
- Gateway, consumer y cleaner usan hoy el usuario administrador de MongoDB; queda pendiente un usuario de aplicación con permisos mínimos.
- Mientras el agente de limpieza trabaja, el catálogo muestra los datos aún sin sanear (por diseño: la exploración nunca se bloquea).
- El índice de `recsys` se recalcula al iniciar el servicio; un reinicio caliente evita la limpieza, pero la construcción del índice de similitud sigue teniendo coste de arranque.
- La estrategia del recomendador tiene objetivo de latencia menor a 100 ms; falta medirla con carga y el dataset completo antes de afirmar ese umbral.
- La búsqueda por título recorre la colección (~150 ms con 20.000 películas); alcanza para este volumen y evita un índice de texto.
- El contrato de `system_state`, auditoría y `data.cleaned` está documentado en este README; el enunciado del proyecto está en [`docs/ENUNCIADO_PROYECTO_FINAL_TADW_2026.pdf`](docs/ENUNCIADO_PROYECTO_FINAL_TADW_2026.pdf).
