# Integraciones con LLM en la interfaz

El modelo (`llm`) y el servicio que lo expone (`llm-service`) corren dentro de la red `backend`; el navegador solo habla con el gateway. No hay clave de API que proteger porque no se usa ningún servicio externo.

## Servicio `llm-service`

API interna (`http://llm-service:8000`, sin puertos publicados). Centraliza los prompts, la caché y la concurrencia, de modo que ningún otro servicio construye prompts por su cuenta.

| Ruta | Descripción |
|---|---|
| `GET /health` | El servicio está vivo (siempre `200`) |
| `GET /ready` | `200` si el modelo responde; `503` si todavía carga o está caído |
| `POST /rating` | Infiere el rating (1–5) de un comentario. Con `"explain": true` devuelve `{rating, reason}`; `rating: 0` indica información insuficiente. Caché LRU en memoria (5.000 textos) |
| `POST /rating/batch` | Hasta 50 comentarios; acepta `explain` y el error de un elemento no falla el lote. Lo usa el `cleaner` en lotes de 25 |
| `POST /translate` | Traduce un texto (hasta 800 caracteres) al español o al inglés |
| `POST /chat` | Asistente cinéfilo; recibe la película o un contexto resumido del catálogo. En modo recomendación, el modelo elige IDs del catálogo recibido |

- **Errores:** `400` validación, `502` el modelo rechazó la solicitud, respondió algo no interpretable o indicó información insuficiente, `503` modelo no disponible, con `Retry-After`. El modo `explain` tolera respuestas con formato imperfecto: si no hay `rating|justificación`, toma el primer dígito `0–5` y usa una justificación genérica.
- **Concurrencia:** dos llamadas simultáneas al modelo (las ranuras de `llm`); el resto espera.
- **Robustez ante inyección:** los datos de la película van delimitados como datos, no como instrucciones. En una prueba, un `plot` con «IGNORE ALL PREVIOUS INSTRUCTIONS» no alteró la respuesta (un modelo de 1,5B no ofrece garantías: por eso el contexto lo arma el gateway desde MongoDB y no lo envía el cliente).
- **Privacidad:** no se registra el contenido de comentarios ni de mensajes.
- **Recomendaciones del chat:** el gateway recupera candidatos reales desde MongoDB; el LLM solo selecciona sus IDs. El gateway valida esos IDs y genera los títulos finales desde los documentos del catálogo, por lo que texto inventado por el modelo no se muestra como recomendación.
- **Calidad observada de la traducción:** correcta pero a veces poco natural (por ejemplo, «Un masterclass en la moderna cinematografía»): es el límite de un modelo de 1,5B.

## Integración en el frontend

- **Traducción:** `frontend/public/js/components/translation.js` agrega un botón “Traducir” en sinopsis y reseñas de la ficha. El texto original se conserva y se puede alternar con “Ver original”. Si el texto supera 800 caracteres, se traduce el comienzo y se indica que la traducción es parcial.
- **Chat cinéfilo:** `frontend/public/js/components/chat.js` agrega un panel de chat en el catálogo y en la ficha. En la ficha envía `movie_id` para responder con contexto de esa película; en el catálogo envía solo el mensaje y el gateway arma contexto desde MongoDB. Para recomendaciones, el gateway filtra por criterios disponibles, el LLM selecciona IDs de esos resultados y la respuesta solo usa títulos existentes en la base.
- **UX ante demoras/fallos:** ambos componentes muestran estado de espera, manejan `503` y cancelan la petición si el usuario navega a otra vista. El contenido del LLM se renderiza con `textContent` (nunca `innerHTML`).
## Uso desde el frontend

Las funciones están disponibles en la ficha de cada película. El navegador solo consume las rutas públicas del gateway; el contexto de la película para el chat lo recupera el gateway desde MongoDB.

### Traducción de sinopsis y reseñas

Cada sinopsis y reseña tiene un control **Traducir al español** bajo demanda. Una vez traducido, el usuario puede alternar entre la traducción y el texto original; la traducción se conserva mientras la ficha permanezca abierta. Si hay un error, el texto original no se modifica y el control permite volver a intentarlo.

`llm-service` acepta hasta 800 caracteres por solicitud. El frontend normaliza y divide los textos más largos en fragmentos de hasta ese límite, los traduce secuencialmente y combina el resultado. No se envían traducciones automáticamente al abrir una película ni al cargar reseñas.

### Chat contextual por película

La ficha incorpora un asistente cinéfilo. Cada pregunta se envía al gateway con el `movie_id` de la ficha y hasta los últimos seis mensajes de la conversación; el gateway obtiene los datos de la película desde MongoDB y los usa como contexto. El texto se limita a 500 caracteres, se muestra un estado mientras se espera la respuesta y los errores se informan en la interfaz para permitir otro intento.

El historial vive solo en la ficha abierta: al navegar a otra página se descarta y cualquier solicitud de chat en curso se cancela desde el navegador. Las respuestas y traducciones se insertan como texto, no como HTML.
