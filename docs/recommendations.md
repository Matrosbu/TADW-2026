# Motor de recomendaciones

## Motor de recomendaciones

Se implementó un **híbrido contenido + colaborativo**:

- **Contenido:** TF-IDF sobre un *metadata soup* de géneros, directores, reparto, título y sinopsis. Se ponderan géneros y personas repitiéndolos en el documento; la similitud coseno produce vecinos por película.
- **Colaborativo:** matriz película–usuario centrada por el promedio de cada usuario; se calcula similitud entre películas, atenuada para pares con pocas valoraciones compartidas.
- **Ranking híbrido:** combina ambas señales y una calidad bayesiana basada en ratings de la comunidad y puntuación/votos de IMDb. Para cada usuario se precomputan recomendaciones a partir de sus películas mejor valoradas y afinidad por género; se excluyen títulos ya puntuados.

Cuando Mongo informa que la limpieza terminó, `recsys` carga catálogo y reseñas, construye los índices fuera del loop HTTP y publica `recsys.status=ready`. Consume `data.cleaned` desde RabbitMQ; al reiniciar con datos ya saneados reconstruye el índice en memoria, pero no vuelve a ejecutar la limpieza. Las peticiones solo recuperan y serializan los primeros resultados de listas precalculadas: no entrenan modelos ni recorren el catálogo, por lo que su coste depende del `limit` y no del tamaño total del catálogo.

Los usuarios sin historial reciben una lista de calidad global con diversidad de géneros. El servicio ofrece `/health` para liveness y `/ready` para readiness; los endpoints de recomendación devuelven `503` mientras el índice todavía se construye. El objetivo del proyecto es responder en menos de 100 ms; no se informa una medición de latencia representativa hasta validar el índice con el dataset completo.
