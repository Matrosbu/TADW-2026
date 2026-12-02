# Curación de datos y uso del LLM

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
