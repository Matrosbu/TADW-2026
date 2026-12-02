# Seguridad

## Seguridad

- **Sin secretos en el repositorio ni claves externas:** la configuración llega por variables de entorno y el LLM es local. Los valores por defecto del compose son solo de desarrollo; para otro entorno se sobrescriben con `.env`.
- **Contenido de usuarios tratado como no confiable:** la interfaz construye el DOM con `textContent` (sin `innerHTML` con datos) y nginx envía una CSP restrictiva (`script-src` y `style-src` solo `'self'`) y `X-Content-Type-Options: nosniff`.
- **Datos personales:** el correo de los usuarios nunca sale por la API.
- **Superficie del LLM:** `llm` y `llm-service` no publican puertos y no están en `edge`; el navegador solo puede llegar a ellos a través de rutas del gateway que validan la entrada.
- **Validación en la frontera:** el gateway valida cada petición, y el consumer vuelve a validar cada mensaje; el texto de búsqueda se escapa antes de usarse como expresión regular.
