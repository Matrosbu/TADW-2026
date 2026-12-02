# Auditoría de la curación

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
