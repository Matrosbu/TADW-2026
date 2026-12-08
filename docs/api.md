# API y contratos HTTP

## API del gateway

Los errores siempre son JSON `{ "error": "mensaje" }` con el código HTTP correcto.
`GET /api/users` solo expone el identificador y nombre del perfil; la interfaz genera retratos ilustrados locales porque el dataset no contiene fotos.

| Método y ruta | Descripción |
|---|---|
| `GET /api/movies?genre=&q=&page=&size=` | Catálogo paginado (`size` de 1 a 50). `genre`: coincidencia exacta; `q`: búsqueda por título |
| `GET /api/movies/{id}` | Ficha completa de una película |
| `GET /api/movies/{id}/reviews?page=&size=` | Reseñas de la película, las más recientes primero. Nunca incluyen el correo del usuario |
| `GET /api/genres` | Géneros disponibles |
| `GET /api/users` | Perfiles seleccionables (`user_id` y `name`, sin correos electrónicos) |
| `GET /api/status` | Fase del sistema (`curating`, `error`, `indexing`, `ready`) con paso, progreso, warnings y error de limpieza |
| `POST /api/interactions` | Publica una valoración. `202` aceptada; `400` inválida; `503` sistema procesando datos o broker no disponible |
| `GET /api/audit/summary?run_id=` | Resumen de la última ejecución (o de la ejecución indicada): stats macro y eventos por tipo |
| `GET /api/audit/runs?page=&size=` | Ejecuciones de auditoría, con estado, fechas y stats |
| `GET /api/audit/events?run_id=&type=&page=&size=` | Detalle antes/después por registro y campo, filtrable por ejecución y tipo |
| `GET /api/recommendations?user_id=&limit=` | Recomendaciones personalizadas (el motor debe estar listo) |
| `GET /api/movies/{id}/similar?limit=` | Películas similares precomputadas |

Las respuestas paginadas tienen la forma `{ "items": [...], "page": n, "size": n, "total": n }`.

`POST /api/translate` (`{ text, target: "es"|"en" }`) y `POST /api/chat` (`{ message, history, movie_id? }`) hacen de proxy a `llm-service`. En el chat, `movie_id` es opcional: si se envía, el gateway carga la película desde MongoDB y arma el contexto; si no se envía, el gateway busca películas relevantes en el catálogo. Para pedidos de recomendación, además filtra candidatos reales por género, época y términos de búsqueda; el modelo devuelve únicamente IDs de esos candidatos, y el gateway arma la respuesta con los títulos de MongoDB. Si no hay coincidencias, lo informa sin pedirle al modelo que invente opciones. El cliente no envía datos de la película. Si el modelo no está disponible responden `503` con `Retry-After: 5`; si rechaza la solicitud, `502`. Los tiempos de espera son 55 s (gateway) y 60 s (nginx): la primera respuesta tras una pausa puede tardar hasta ~30 s (ver [Decisiones y limitaciones conocidas](./operations.md#decisiones-y-limitaciones-conocidas)).

Las recomendaciones consultan un índice ya cargado en memoria. Durante la curación o la indexación inicial, el gateway responde `503` en vez de bloquear la exploración del catálogo.
