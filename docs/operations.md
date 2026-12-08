# Ejecución y limitaciones conocidas

## Cómo ejecutarlo

Requisitos: Docker Desktop (Compose v2). No hay pasos manuales.

```bash
git clone https://github.com/Matrosbu/TADW-2026.git
cd TADW-2026
docker compose up --build
```

Abrir <http://localhost:8080>. Es el único puerto publicado.

## Versión de la interfaz

El footer muestra `v1.0.1`; `v1.0.0` fue la primera versión estable asignada al producto según las funciones presentes en el historial. Al preparar una actualización coordinada, actualizar el número en `frontend/public/index.html` y reconstruir la pila con `docker compose up -d --build`.

Se sigue SemVer: cambios correctivos incrementan el último número (por ejemplo, `1.0.1` a `1.0.2`), funciones compatibles incrementan el número del medio (`1.1.0`) y cambios incompatibles incrementan el primero (`2.0.0`). El número se sirve desde la imagen `frontend`: por sí solo confirma qué versión de la interfaz está cargada, no inspecciona ni verifica individualmente los demás contenedores.

> **Primera construcción:** el servicio `llm` descarga el modelo (1,1 GB) y su imagen base al hacer `build`: tarda entre 3 y 9 minutos según la conexión. Las construcciones siguientes usan la caché de capas. Hace falta acceso a `huggingface.co` y `ghcr.io` solo durante el `build`; en ejecución ningún servicio necesita internet.

- **Primer arranque (frío):** MongoDB importa el dataset de `dataset/` (1 a 2 minutos). El modelo de lenguaje tarda entre 30 y 100 segundos en cargarse, y hasta unos 3 minutos si la máquina está muy cargada. La limpieza determinística tarda ~23 s; la imputación con el modelo real insumió ~77 min en la máquina de desarrollo (842 comentarios, inferencia en CPU). Mientras el sistema procesa los datos, la interfaz permite explorar el catálogo y avisa que la curación está en curso (ver [Arranque en frío vs. caliente](./architecture.md#arranque-en-frío-vs-caliente)).
- **Reinicios (calientes):** `docker compose up` reutiliza los volúmenes de MongoDB y RabbitMQ, además del snapshot persistente del índice de recomendaciones. `recsys` lo carga si coincide la ejecución de limpieza, la configuración del recomendador y la revisión de interacciones; si falta o no coincide, reconstruye el índice y reemplaza el snapshot de forma atómica.
- **Empezar de cero:** `docker compose down -v` elimina los volúmenes y el siguiente arranque vuelve a ser en frío.
- **Configuración:** los valores de desarrollo están como defaults en `docker-compose.yml` para que el sistema arranque sin configurar nada. Se pueden sobrescribir con un archivo `.env` (ver `.env.example`).


## Decisiones y limitaciones conocidas

- La caché de `/rating` vive en memoria: se pierde al reiniciar `llm-service` (el agente de limpieza guarda sus propios resultados).
- Probado con Docker Desktop con 4 CPUs y 3,5 GB de RAM: toda la pila ocupa unos 1,5 GiB en reposo (el modelo, entre 1,1 y 1,2 GiB). Con menos memoria asignada a Docker, el contenedor `llm` podría terminarse por falta de memoria.
- El asistente (traducción y chat) responde en 3 a 7 s en régimen; la primera respuesta tras una pausa tardó entre 17 y 30 s en cinco mediciones. Los registros de `llama.cpp` indican que la demora ocurre dentro del motor de inferencia (una evaluación de 1 token, con el prompt ya en caché, llegó a tardar 10 a 12 s frente a ~0,1 s en régimen) y no en el gateway ni en MongoDB. La causa exacta no se determinó y un ping periódico no la evitó, así que la interfaz muestra un estado de espera. Durante las pruebas, la VM de Docker (3,5 GB) tenía 341 MB de su 1 GB de swap en uso con la pila levantada: es compatible con esas demoras, pero no se probó que sea la causa. Asignar más memoria a Docker es lo primero a intentar. Los tiempos de espera son 55 s (gateway) y 60 s (nginx), y la interfaz debe mostrar un estado de espera. Los ajustes `-t 3` y `-lm none` se eligieron por estas mediciones, pero los experimentos fueron ruidosos y no prueban con precisión cuál de los dos pesa más.
- La construcción de la imagen `llm` necesita acceso a `huggingface.co` y `ghcr.io`; si no hay red, falla el `build`.
- Gateway, consumer y cleaner usan hoy el usuario administrador de MongoDB; queda pendiente un usuario de aplicación con permisos mínimos.
- Mientras el agente de limpieza trabaja, el catálogo muestra los datos aún sin sanear (por diseño: la exploración nunca se bloquea).
- El snapshot de `recsys` se conserva en el volumen `recsys_index_data`; se invalida al cambiar las interacciones persistidas o la versión/configuración del recomendador. Si la caché es ilegible, el servicio registra el error y reconstruye el índice.
- La estrategia del recomendador tiene objetivo de latencia menor a 100 ms; falta medirla con carga y el dataset completo antes de afirmar ese umbral.
- La búsqueda por título recorre la colección (~150 ms con 20.000 películas); alcanza para este volumen y evita un índice de texto.
- El contrato de `system_state`, auditoría y `data.cleaned` está documentado en [Arquitectura y ciclo de vida](./architecture.md); el [enunciado del proyecto](./ENUNCIADO_PROYECTO_FINAL_TADW_2026.pdf) está disponible en esta carpeta.
