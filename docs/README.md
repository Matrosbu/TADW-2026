# Documentación del proyecto DCIC-Flix26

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
| Frontend: catálogo, ficha, perfiles en `/users`, votos, aviso de curación | Implementado |
| Agente de limpieza (`cleaner`) + LLM + auditoría | Implementado |
| API de auditoría `/api/audit/*` | Implementado |
| Vista `/audit` | Implementada |
| Motor híbrido (`recsys`) con índices precomputados | Implementado |
| Traducción / chat con LLM en la interfaz | Implementado |


## Guía de documentación

Esta carpeta reúne la documentación técnica detallada del proyecto, organizada por responsabilidad para consultar y mantener cada tema por separado. El [README de la raíz](../README.md) resume la arquitectura, el ciclo de vida, la curación, la auditoría, las recomendaciones y las integraciones con LLM requeridas por el enunciado, y enlaza esta guía para profundizar en cada tema.

| Documento | Contenido |
|---|---|
| [Arquitectura y ciclo de vida](./architecture.md) | Servicios, redes, flujo de valoraciones, mensajería y arranque frío/caliente. |
| [API y contratos HTTP](./api.md) | Rutas del gateway, parámetros, respuestas y errores. |
| [Curación de datos y uso del LLM](./data-curation.md) | Reglas de limpieza, modelo local, etapas e imputación de ratings. |
| [Auditoría de la curación](./audit.md) | Ejecuciones, eventos, métricas y vista `/audit`. |
| [Motor de recomendaciones](./recommendations.md) | Señales híbridas, índices, ranking y preparación de recomendaciones. |
| [Integraciones con LLM](./llm-integrations.md) | Servicio de traducción/chat y estado de su integración en el frontend. |
| [Seguridad](./security.md) | Aislamiento de red, validación, privacidad y contenido no confiable. |
| [Ejecución y limitaciones](./operations.md) | Requisitos, comandos, tiempos de arranque y limitaciones conocidas. |
| [Enunciado del proyecto](./ENUNCIADO_PROYECTO_FINAL_TADW_2026.pdf) | Requisitos y rúbrica publicados por la cátedra. |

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
└── docs/                  # guía principal, documentación técnica y enunciado
```
