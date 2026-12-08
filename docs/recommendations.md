# Motor de recomendaciones

## Motor de recomendaciones

Se implementó un **híbrido contenido + colaborativo**:

- **Contenido:** TF-IDF sobre un *metadata soup* de géneros, directores, reparto, título y sinopsis. Se ponderan géneros y personas repitiéndolos en el documento; la similitud coseno produce vecinos por película.
- **Colaborativo:** matriz película–usuario centrada por el promedio de cada usuario; se calcula similitud entre películas, atenuada para pares con pocas valoraciones compartidas.
- **Ranking híbrido:** combina ambas señales y una calidad bayesiana basada en ratings de la comunidad y puntuación/votos de IMDb. Para cada usuario se precomputan recomendaciones a partir de sus películas mejor valoradas y afinidad por género; se excluyen títulos ya puntuados.

Cuando Mongo informa que la limpieza terminó, `recsys` busca un snapshot comprimido en el volumen persistente `recsys_index_data`. La clave del snapshot incluye el `run_id` de limpieza, la versión y configuración del recomendador, y una huella de los IDs de las interacciones persistidas. Si coincide, carga las listas precalculadas sin volver a leer el catálogo ni recalcular similitudes; si no existe, está corrupto o no coincide, reconstruye el índice y reemplaza el archivo de forma atómica. El snapshot solo contiene los datos necesarios para servir recomendaciones, no el objeto Python completo. `recsys.status=ready` se publica después de que el índice esté disponible en memoria. Consume `data.cleaned` desde RabbitMQ; un arranque caliente no vuelve a ejecutar la limpieza ni reconstruye el índice cuando el snapshot es válido.

El endpoint `/health` mantiene la comprobación de liveness independiente de `/ready`: Compose puede iniciar el gateway y dejar el catálogo navegable durante un arranque frío, mientras recomendaciones y valoraciones siguen condicionadas a que el índice esté listo. La caché reduce el tiempo de arranque caliente, pero no cambia la latencia de las peticiones.

Los usuarios sin historial reciben una lista de calidad global con diversidad de géneros. El servicio ofrece `/health` para liveness y `/ready` para readiness; los endpoints de recomendación devuelven `503` mientras el índice todavía se construye. El objetivo del proyecto es responder en menos de 100 ms; no se informa una medición de latencia representativa hasta validar el índice con el dataset completo.
