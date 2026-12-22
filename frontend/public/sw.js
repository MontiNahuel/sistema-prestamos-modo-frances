// Service Worker minimalista para instalabilidad PWA de Administración Extra.
// Regla de seguridad financiera: /api/* nunca se intercepta ni se cachea;
// las navegaciones son siempre network-first para reflejar cada deploy al instante.

const OFFLINE_HTML = `<!doctype html>
<html lang="es">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Sin conexión — Administración Extra</title>
    <style>
      body {
        margin: 0;
        min-height: 100vh;
        display: grid;
        place-items: center;
        font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
        background: #f8fafc;
        color: #0f172a;
        padding: 1.5rem;
      }
      main {
        max-width: 26rem;
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 0.75rem;
        padding: 1.75rem;
        text-align: center;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
      }
      h1 { font-size: 1.125rem; margin: 0 0 0.5rem; }
      p { font-size: 0.9375rem; color: #475569; margin: 0 0 1.25rem; line-height: 1.5; }
      button {
        background: #1d4ed8;
        color: #ffffff;
        border: 0;
        border-radius: 0.5rem;
        padding: 0.625rem 1.25rem;
        font-size: 0.875rem;
        font-weight: 600;
        cursor: pointer;
      }
      button:hover { background: #1e40af; }
    </style>
  </head>
  <body>
    <main>
      <h1>Sin conexión con el servidor</h1>
      <p>Administración Extra requiere conexión activa para consultar y actualizar datos en tiempo real.</p>
      <button type="button" onclick="window.location.reload()">Reintentar</button>
    </main>
  </body>
</html>`;

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(
        () =>
          new Response(OFFLINE_HTML, {
            status: 503,
            headers: {
              'Content-Type': 'text/html; charset=utf-8',
              'Cache-Control': 'no-store'
            }
          })
      )
    );
  }
});
