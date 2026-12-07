# Motor de recomendaciones

## Motor de recomendaciones

Se implementó un **híbrido contenido + colaborativo**:

- **Contenido:** TF-IDF sobre un *metadata soup* de géneros, directores, reparto, título y sinopsis. Se ponderan géneros y personas repitiéndolos en el documento; la similitud coseno produce vecinos por película.
- **Colaborativo:** matriz película–usuario centrada por el promedio de cada usuario; se calcula similitud entre películas, atenuada para pares con pocas valoraciones compartidas.
- **Ranking híbrido:** combina ambas señales y una calidad bayesiana basada en ratings de la comunidad y puntuación/votos de IMDb. Para cada usuario se precomputan recomendaciones a partir de sus películas mejor valoradas y afinidad por género; se excluyen títulos ya puntuados.

Cuando Mongo informa que la limpieza terminó, `recsys` busca un snapshot comprimido en el volumen persistente `recsys_index_data`. La clave del snapshot incluye el `run_id` de limpieza, la versión y configuración del recomendador, y una huella de los IDs de las interacciones persistidas. Si coincide, carga las listas precalculadas sin volver a leer el catálogo ni recalcular similitudes; si no existe, está corrupto o no coincide, reconstruye el índice y reemplaza el archivo de forma atómica. El snapshot solo contiene los datos necesarios para servir recomendaciones, no el objeto Python completo. `recsys.status=ready` se publica después de que el índice esté disponible en memoria. Consume `data.cleaned` desde RabbitMQ; un arranque caliente no vuelve a ejecutar la limpieza ni reconstruye el índice cuando el snapshot es válido.

El endpoint `/health` mantiene la comprobación de liveness independiente de `/ready`: Compose puede iniciar el gateway y dejar el catálogo navegable durante un arranque frío, mientras recomendaciones y valoraciones siguen condicionadas a que el índice esté listo. La caché reduce el tiempo de arranque caliente, pero no cambia la latencia de las peticiones.

## Latencia y prueba reproducible

El gateway mantiene en caché la última fase durante 20 ms y agrupa consultas concurrentes de readiness para evitar una lectura idéntica en Mongo por cada petición. `GET /api/status` sigue consultando Mongo y actualiza esa caché; el margen máximo de obsolescencia del gate es 20 ms. Los endpoints de recomendaciones mantienen el gate de readiness y no devuelven resultados mientras la limpieza o la indexación están pendientes.

La prueba mide los dos endpoints públicos del gateway y, como diagnóstico, sus equivalentes internos de `recsys` y `/api/status`. Con el stack listo y el índice precargado, se ejecutó:

```bash
docker compose run --build --rm --no-deps recsys \
  python tools/benchmark_latency.py \
  --concurrency 10 --duration-seconds 10 --limit 20 --target-ms 100
```

La aceptación se define como **p95 < 100 ms en ambas rutas del gateway**, con cero errores, a 10 solicitudes concurrentes y `limit=20`. En una corrida sobre 19.145 películas y 58.383 reseñas válidas, Docker con 8 CPUs y 7,7 GiB:

| Ruta | p50 | p95 | p99 | Máximo | Errores |
|---|---:|---:|---:|---:|---:|
| Gateway: recomendaciones | 43,01 ms | 80,35 ms | 109,80 ms | 143,92 ms | 0 |
| Gateway: similares | 40,07 ms | 74,42 ms | 98,80 ms | 204,27 ms | 0 |
| `recsys`: recomendaciones | 13,73 ms | 20,33 ms | 25,05 ms | 35,59 ms | 0 |
| `recsys`: similares | 13,15 ms | 19,77 ms | 27,82 ms | 39,22 ms | 0 |
| Gateway: estado (diagnóstico) | 16,53 ms | 23,57 ms | 35,71 ms | 61,15 ms | 0 |

La corrida cumple el umbral p95 acordado, pero no implica que cada petición termine en menos de 100 ms: se observaron valores máximos superiores. Estos resultados describen esta máquina y esta carga; para comparar cambios, repetir la misma orden después de que `/api/status` indique `ready`. El script sale con código distinto de cero si alguna ruta pública supera el p95 objetivo o devuelve errores.

Los usuarios sin historial reciben una lista de calidad global con diversidad de géneros. El servicio ofrece `/health` para liveness y `/ready` para readiness; los endpoints de recomendación devuelven `503` mientras el índice todavía se construye. La medición reportada verifica el p95 objetivo a 10 solicitudes concurrentes; no representa un límite duro por petición ni una garantía bajo concurrencias superiores.
