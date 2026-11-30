# DCIC-Flix26

Plataforma web de catálogo cinematográfico basada en microservicios y orquestada con Docker Compose. Proyecto final de *Tópicos Avanzados de Desarrollo Web* (DCIC, UNS, 2026).

El catálogo (~20.000 películas y ~61.000 reseñas derivadas de *sample_mflix*) llega con anomalías de calidad deliberadas. Un agente de limpieza con LLM las sanea, un motor de recomendaciones precomputado sirve sugerencias en menos de 100 ms, y las valoraciones de los usuarios se ingestan de forma asincrónica a través de RabbitMQ.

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
| Agente de limpieza + LLM + auditoría | En desarrollo |
| Vista `/audit` | Pendiente |
| Motor de recomendaciones | En desarrollo |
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

- **Primer arranque (frío):** MongoDB importa el dataset de `dataset/` (1 a 2 minutos) y el modelo de lenguaje tarda de 30 a 100 segundos en cargarse, y hasta unos 3 minutos si la máquina está muy cargada (ningún servicio espera por él). Mientras el sistema procesa los datos, la interfaz permite explorar el catálogo y avisa que la curación está en curso (ver [Arranque en frío vs. caliente](#arranque-en-frío-vs-caliente)).
- **Reinicios (calientes):** `docker compose up` reutiliza los volúmenes de MongoDB y RabbitMQ; el dataset no se vuelve a importar.
- **Empezar de cero:** `docker compose down -v` elimina los volúmenes y el siguiente arranque vuelve a ser en frío.
- **Configuración:** los valores de desarrollo están como defaults en `docker-compose.yml` para que el sistema arranque sin configurar nada. Se pueden sobrescribir con un archivo `.env` (ver `.env.example`).

## Arquitectura

### Servicios

| Servicio | Tecnología | Responsabilidad | Redes |
|---|---|---|---|
| `frontend` | nginx 1.27 + SPA en JavaScript puro | Sirve la interfaz, reenvía `/api/*` al gateway y fija la política de seguridad de contenido (CSP) | `edge` |
| `gateway` | Python 3.12, FastAPI | Única API pública: catálogo, reseñas, estado del sistema. Publica las interacciones en RabbitMQ | `edge`, `backend`, `data` |
| `ingest-consumer` | Python 3.12, aio-pika, PyMongo | Consume la cola `interactions`, valida y persiste en MongoDB | `backend`, `data` |
| `mongo` | `mongo:8.0` (imagen oficial) | Catálogo, reseñas, auditoría y estado del sistema | `data` |
| `rabbitmq` | `rabbitmq:4-management` (imagen oficial) | Mensajería: ingesta de interacciones y eventos entre servicios | `backend` |
| `cleaner` *(en desarrollo)* | Python | Agente de limpieza con LLM y registro de auditoría | `backend`, `data` |
| `recsys` *(en desarrollo)* | Python | Índices en memoria y API de recomendaciones | `backend`, `data` |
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
  cleaner -.->|"limpia y audita"| mongo
  cleaner -.->|"data.cleaned"| rabbitmq
  rabbitmq -.->|"data.cleaned"| recsys
  recsys -.->|"lee"| mongo
  cleaner -.->|"rating por comentario"| llmsvc
  llmsvc -->|"inferencia"| llm
  frontend -.-|"✗ sin ruta ni DNS"| mongo

  classDef pending stroke-dasharray: 5 5
  class recsys,cleaner pending
  linkStyle 14 stroke:#d33,stroke-width:2px,stroke-dasharray:4 4
```

Línea punteada: componentes o conexiones en desarrollo.

| Servicio | `edge` | `backend` (interna) | `data` (interna) |
|---|:---:|:---:|:---:|
| `frontend` | ✔ | | |
| `gateway` | ✔ | ✔ | ✔ |
| `ingest-consumer` | | ✔ | ✔ |
| `rabbitmq` | | ✔ | |
| `mongo` | | | ✔ |
| `llm` | | ✔ | |
| `cleaner` *(en desarrollo)* | | ✔ | ✔ |
| `recsys` *(en desarrollo)* | | ✔ | ✔ |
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
  "cleaning": { "status": "pending | running | done", "step": "...", "progress": { "done": 0, "total": 0 } },
  "recsys":   { "status": "pending | building | ready" }
}
```

El gateway deriva una fase y la expone en `GET /api/status`:

| Fase | Condición | Catálogo y reseñas previas | Recomendaciones y nuevas valoraciones |
|---|---|:---:|:---:|
| `curating` | `cleaning.status != done` (o no hay documento) | Disponible | Bloqueadas |
| `indexing` | limpieza lista, `recsys.status != ready` | Disponible | Bloqueadas |
| `ready` | ambos listos | Disponible | Habilitadas |

- **Bloqueo en el servidor, no solo en la interfaz:** mientras la fase no sea `ready`, `POST /api/interactions` responde `503` con `Retry-After`.
- **La ingesta sigue desacoplada de MongoDB:** si Mongo no responde al consultar el estado, el gateway acepta el voto solo si la última fase conocida fue `ready` (RabbitMQ lo absorbe). Si nunca pudo leer el estado, lo rechaza.
- **Interfaz:** un aviso muestra el paso y el progreso de la curación, el formulario de valoración permanece deshabilitado y, al pasar a `ready`, se habilita solo (sin recargar) y el catálogo se actualiza con los datos ya limpios.
- **Arranque en caliente:** si `cleaning.status` ya es `done`, el agente de limpieza no repite el proceso y la interfaz arranca habilitada desde el primer instante.

> **PENDIENTE:** completar cuando estén integrados el agente de limpieza y el recomendador: qué escribe cada uno en `system_state`, eventos `data.cleaned` y `recsys.ready` del exchange `pipeline`, y tiempo medido de un arranque en caliente.

### API del gateway

Los errores siempre son JSON `{ "error": "mensaje" }` con el código HTTP correcto.

| Método y ruta | Descripción |
|---|---|
| `GET /api/movies?genre=&q=&page=&size=` | Catálogo paginado (`size` de 1 a 50). `genre`: coincidencia exacta; `q`: búsqueda por título |
| `GET /api/movies/{id}` | Ficha completa de una película |
| `GET /api/movies/{id}/reviews?page=&size=` | Reseñas de la película, las más recientes primero. Nunca incluyen el correo del usuario |
| `GET /api/genres` | Géneros disponibles |
| `GET /api/status` | Fase del sistema (`curating`, `indexing`, `ready`) con paso y progreso |
| `POST /api/interactions` | Publica una valoración. `202` aceptada; `400` inválida; `503` sistema procesando datos o broker no disponible |

Las respuestas paginadas tienen la forma `{ "items": [...], "page": n, "size": n, "total": n }`.

`POST /api/translate` (`{ text, target: "es"|"en" }`) y `POST /api/chat` (`{ message, history, movie_id }`) hacen de proxy a `llm-service`. En el chat, `movie_id` es obligatorio: el gateway carga la película desde MongoDB y arma el contexto (título, año, sinopsis, géneros, reparto y director), así que el cliente no envía datos de la película. Si el modelo no está disponible responden `503` con `Retry-After: 5`; si rechaza la solicitud, `502`. Los tiempos de espera son 55 s (gateway) y 60 s (nginx): la primera respuesta tras una pausa puede tardar hasta ~30 s (ver [Decisiones y limitaciones conocidas](#decisiones-y-limitaciones-conocidas)).

> **PENDIENTE:** `GET /api/recommendations`, `GET /api/movies/{id}/similar` y `GET /api/audit/*`.

## Agente de limpieza y uso del LLM

Anomalías relevadas en el dataset crudo (19.842 películas, 61.488 reseñas):

| Colección | Anomalía | Cantidad |
|---|---|---|
| `movies` | Películas duplicadas (filas sobrantes tras normalizar el año; 333 de 667 grupos tienen reseñas en más de una copia) | 712 |
| `movies` | Año como texto (`"2010è"`, `"circa 2013"`) / negativo / nulo | 321 / 90 / 113 |
| `movies` | Duración como texto (`"1h 30m"`, `"100 min"`) / negativa / mayor a 600 | 255 / 78 / 9 |
| `movies` | Géneros como texto con separadores `, `, `\|`, ` / ` (y elementos con espacios) | 378 |
| `movies` | `imdb.rating` como texto / `-1` / mayor a 10 (escala x10 y 61 casos de `14.5`) | 153 / 57 / 193 |
| `movies` | `imdb.votes` como texto (`"2,819"`) | 424 |
| `movies` | Títulos con espacios espurios | 417 |
| `reviews` | `rating` nulo (todas con comentario utilizable) | 928 |
| `reviews` | `rating` fuera de rango (`-1`, `0`, `6`, `10`, `100`, `999`) / como texto | 1.211 / 873 |
| `reviews` | Comentarios basura (`"..."`, `""`, `none`, `test`) y otros del estilo `ok`, `idk`, `???`, `asdf` | 525 + ~1.050 |
| `reviews` | Huérfanas (`movie_id` inexistente) | 350 |
| `reviews` | Pares (usuario, película) repetidos | 458 |
| `reviews` | Fechas no ISO (`yesterday`, `circa 2020`, `dd/mm/yyyy`, epoch en ms) / futuras | 910 / 29 |
| `reviews` | Usuario anónimo (`user_id` vacío o `usr_0000`) | 459 |

### Modelo de lenguaje (servicio `llm`)

**Restricción de diseño:** el sistema debe arrancar con un único `docker compose up --build`, sin pasos manuales ni claves de API que el evaluador tenga que aportar. Por eso el modelo es local y viaja dentro de la imagen.

| Decisión | Elección |
|---|---|
| Modelo | Qwen2.5-1.5B-Instruct, cuantizado `q4_k_m` (GGUF, 1,12 GB); inferencia en CPU |
| Servidor | `llama.cpp` (`llama-server`), imagen oficial fijada por *digest*; API compatible con OpenAI |
| Integridad | El `build` verifica el `sha256` del modelo descargado y falla si no coincide |
| Aislamiento | Solo en la red `backend` (interna): sin salida a internet, sin puertos publicados |
| Recursos | `mem_limit: 2g` para no desplazar a MongoDB y RabbitMQ; `-t 3` hilos (deja uno libre al resto de la pila) y `-lm none` (sin carga diferida del modelo) |

**Por qué `llama.cpp` y no Ollama.** Se midieron ambos con el mismo modelo en la misma máquina (Docker Desktop con 4 CPUs y 3,5 GB de RAM):

| | Ollama (modelo incluido) | `llama.cpp` |
|---|---|---|
| Tamaño de la imagen | 10,5 GB | 3,37 GB |
| Carga inicial del modelo | 87 a 106 s | 31 a 97 s (hasta ~180 s con la máquina cargada) |
| Memoria en uso | 1,65 GiB | 1,11 GiB |

**Exactitud medida contra datos reales.** Los comentarios del dataset son plantillas cuyo rating original se conoce, así que se evaluó al modelo infiriendo el rating a partir del comentario, con reseñas de rating conocido tomadas al azar:

| Prueba | Muestra | Exacta | A ±1 estrella |
|---|---|---|---|
| Comentario completo, servidor Ollama | 60 reseñas | 57 (95 %) | — |
| Comentario completo, servidor `llama.cpp` (configuración final) | 60 reseñas | 54 (90 %) | 59 (98 %) |
| Solo la primera frase del comentario | 31 plantillas | 24 (77 %) | 31 (100 %) |
| Por plantilla: 3 comentarios completos por primera frase, mayoría de votos | 36 plantillas | 36 (100 %) | 36 (100 %) |

En la última fila, a nivel de comentario individual el modelo acertó 103 de 108 (95,4 %); la votación por plantilla corrige los 5 errores sueltos.

Los errores son siempre de una estrella y caen en las fronteras entre puntajes contiguos (1↔2 y 3↔4), donde las propias plantillas del dataset son ambiguas. Agregar ejemplos al prompt (*few-shot*) no mejoró el resultado (24 de 31 con y sin ejemplos). Un prompt que permitía responder «sin información» empeoró la clasificación de comentarios válidos (15 de 37) y se descartó. La generación es lenta en CPU: entre ~2 y ~7 tokens/s según la carga de la máquina (medición ruidosa, porque el resto de la pila compite por los mismos núcleos). Clasificar los ~840 textos a imputar uno por uno llevaría entre 22 y 35 minutos; por eso el agente de limpieza clasifica por plantilla: 36 plantillas × 3 representantes, unos 4,5 minutos medidos (272 s).

**Hallazgo de calidad de datos.** Al agrupar las reseñas con rating válido por la primera frase de su comentario, 37 de las 55 frases distintas tienen casi siempre el mismo rating (≥ 90 %: plantillas coherentes) y 18 no: son comentarios basura (`...`, `1234`, `???`, `none`, `ok`, `idk`, `nice`, `good`, `asdf`, `n/a`, `test`, `Update: Changed my mind after rewatching`, entre otros) cuyo rating no guarda relación con el texto. Suman ~1.700 reseñas con puntaje en rango pero sin información, que conviene aislar antes de recomendar.

> **PENDIENTE:** estrategia de limpieza (reglas determinísticas por anomalía y decisiones sobre los casos ambiguos), cómo usa el agente el LLM (qué casos le deriva y cuántos, caché por texto, tiempo total medido y manejo de fallos del modelo), y cómo se garantiza que el proceso es reanudable y no se repite en el arranque en caliente.

## Auditoría: ruta oculta `/audit`

> **PENDIENTE:** confirmar que `/audit` está implementada y accesible por URL directa (sin enlace en la navegación pública), y describir las métricas macro y el detalle antes/después de los registros modificados.

## Motor de recomendaciones

> **PENDIENTE:** estrategia algorítmica adoptada y por qué, cómo se precomputa (índices en memoria al arrancar, sin entrenar ni recorrer el catálogo en la petición), manejo del arranque en frío de usuarios sin historial, y latencia medida (objetivo: menos de 100 ms).

## Integraciones con LLM en la interfaz

El modelo (`llm`) y el servicio que lo expone (`llm-service`) corren dentro de la red `backend`; el navegador solo habla con el gateway. No hay clave de API que proteger porque no se usa ningún servicio externo.

### Servicio `llm-service`

API interna (`http://llm-service:8000`, sin puertos publicados). Centraliza los prompts, la caché y la concurrencia, de modo que ningún otro servicio construye prompts por su cuenta.

| Ruta | Descripción |
|---|---|
| `GET /health` | El servicio está vivo (siempre `200`) |
| `GET /ready` | `200` si el modelo responde; `503` si todavía carga o está caído |
| `POST /rating` | Infiere el rating (1–5) de un comentario. Caché LRU en memoria (5.000 textos) |
| `POST /rating/batch` | Hasta 50 comentarios; el error de un elemento no falla el lote |
| `POST /translate` | Traduce un texto (hasta 800 caracteres) al español o al inglés |
| `POST /chat` | Asistente cinéfilo; recibe la película como contexto |

- **Errores:** `400` validación, `502` el modelo rechazó la solicitud o respondió algo no interpretable (no se reintenta), `503` modelo no disponible, con `Retry-After`.
- **Concurrencia:** dos llamadas simultáneas al modelo (las ranuras de `llm`); el resto espera.
- **Robustez ante inyección:** los datos de la película van delimitados como datos, no como instrucciones. En una prueba, un `plot` con «IGNORE ALL PREVIOUS INSTRUCTIONS» no alteró la respuesta (un modelo de 1,5B no ofrece garantías: por eso el contexto lo arma el gateway desde MongoDB y no lo envía el cliente).
- **Privacidad:** no se registra el contenido de comentarios ni de mensajes.
- **Calidad observada de la traducción:** correcta pero a veces poco natural (por ejemplo, «Un masterclass en la moderna cinematografía»): es el límite de un modelo de 1,5B.

> **PENDIENTE:** qué integraciones quedaron en la interfaz (traducción de sinopsis y reseñas, chat sobre la película) y la calidad observada en uso.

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
├── gateway/               # API pública (FastAPI): catálogo, estado, publicación en RabbitMQ
├── ingest-consumer/       # consumidor de la cola interactions
├── frontend/              # nginx + SPA (public/)
├── llm/                   # llama.cpp + modelo Qwen2.5-1.5B dentro de la imagen
├── llm-service/           # FastAPI: rating, traducción y chat sobre llm
└── docs/                  # diseño y contratos entre servicios (diseno.md), enunciado
```

## Decisiones y limitaciones conocidas

- La caché de `/rating` vive en memoria: se pierde al reiniciar `llm-service` (el agente de limpieza guarda sus propios resultados).
- Probado con Docker Desktop con 4 CPUs y 3,5 GB de RAM: toda la pila ocupa unos 1,5 GiB en reposo (el modelo, entre 1,1 y 1,2 GiB). Con menos memoria asignada a Docker, el contenedor `llm` podría terminarse por falta de memoria.
- El asistente (traducción y chat) responde en 3 a 7 s en régimen; la primera respuesta tras una pausa tardó entre 17 y 30 s en cinco mediciones. Los registros de `llama.cpp` indican que la demora ocurre dentro del motor de inferencia (una evaluación de 1 token, con el prompt ya en caché, llegó a tardar 10 a 12 s frente a ~0,1 s en régimen) y no en el gateway ni en MongoDB. La causa exacta no se determinó y un ping periódico no la evitó, así que la interfaz muestra un estado de espera. Durante las pruebas, la VM de Docker (3,5 GB) tenía 341 MB de su 1 GB de swap en uso con la pila levantada: es compatible con esas demoras, pero no se probó que sea la causa. Asignar más memoria a Docker es lo primero a intentar. Los tiempos de espera son 55 s (gateway) y 60 s (nginx), y la interfaz debe mostrar un estado de espera. Los ajustes `-t 3` y `-lm none` se eligieron por estas mediciones, pero los experimentos fueron ruidosos y no prueban con precisión cuál de los dos pesa más.
- La construcción de la imagen `llm` necesita acceso a `huggingface.co` y `ghcr.io`; si no hay red, falla el `build`.
- Gateway y consumer usan hoy el usuario administrador de MongoDB; queda pendiente un usuario de aplicación con permisos mínimos.
- Mientras el agente de limpieza trabaja, el catálogo muestra los datos aún sin sanear (por diseño: la exploración nunca se bloquea).
- La búsqueda por título recorre la colección (~150 ms con 20.000 películas); alcanza para este volumen y evita un índice de texto.
- Contrato completo entre servicios y decisiones abiertas: [`docs/diseno.md`](docs/diseno.md).
