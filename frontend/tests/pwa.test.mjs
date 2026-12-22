import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import { registrarServiceWorker } from '../src/utils/pwa.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, '..');
const publicDir = path.join(frontendDir, 'public');

function leerDimensionesPng(filePath) {
  const buf = fs.readFileSync(filePath);
  const pngSig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  assert.ok(buf.subarray(0, 8).equals(pngSig), `${path.basename(filePath)} debe tener firma PNG válida`);
  return {
    width: buf.readUInt32BE(16),
    height: buf.readUInt32BE(20),
  };
}

test('manifest.webmanifest es válido y referencia íconos PNG existentes con dimensiones exactas', () => {
  const manifestPath = path.join(publicDir, 'manifest.webmanifest');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));

  assert.equal(manifest.name, 'Administración Extra');
  assert.equal(manifest.short_name, 'Admin Extra');
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.start_url, '/');
  assert.equal(manifest.scope, '/');
  assert.ok(Array.isArray(manifest.icons) && manifest.icons.length >= 3);

  for (const icon of manifest.icons) {
    const iconFile = path.join(publicDir, icon.src.replace(/^\//, ''));
    assert.ok(fs.existsSync(iconFile), `Falta ícono ${icon.src}`);
    const [w, h] = icon.sizes.split('x').map(Number);
    const dims = leerDimensionesPng(iconFile);
    assert.deepEqual(dims, { width: w, height: h }, `Dimensiones inesperadas en ${icon.src}`);
  }

  const appleDims = leerDimensionesPng(path.join(publicDir, 'apple-touch-icon.png'));
  assert.deepEqual(appleDims, { width: 180, height: 180 });
});

test('index.html enlaza manifest, ícono Apple y título Administración Extra', () => {
  const html = fs.readFileSync(path.join(frontendDir, 'index.html'), 'utf8');
  assert.match(html, /<link\s+rel="manifest"\s+href="\/manifest\.webmanifest"\s*\/>/);
  assert.match(html, /<link\s+rel="apple-touch-icon"\s+sizes="180x180"\s+href="\/apple-touch-icon\.png"\s*\/>/);
  assert.match(html, /<meta\s+name="theme-color"\s+content="#1d4ed8"\s*\/>/);
  assert.match(html, /<title>Administración Extra<\/title>/);
});

test('sw.js nunca intercepta /api/* ni POST, y devuelve fallback 503 offline solo en navegaciones fallidas', async () => {
  const swSource = fs.readFileSync(path.join(publicDir, 'sw.js'), 'utf8');
  const listeners = new Map();
  let fetchImpl = async () => new Response('ok', { status: 200 });

  const sandbox = {
    URL,
    Response,
    fetch: (req) => fetchImpl(req),
    caches: {
      keys: async () => ['vieja-cache'],
      delete: async () => true,
    },
    self: {
      location: { origin: 'https://administracionextra.asistodo.com.ar' },
      skipWaiting: () => {},
      clients: { claim: async () => {} },
      addEventListener: (type, fn) => listeners.set(type, fn),
    },
  };
  vm.runInNewContext(swSource, sandbox);

  const onFetch = listeners.get('fetch');
  assert.equal(typeof onFetch, 'function');

  // 1) /api/* GET nunca se intercepta
  let respondidoApi = false;
  onFetch({
    request: {
      method: 'GET',
      mode: 'cors',
      url: 'https://administracionextra.asistodo.com.ar/api/v1/prestamos',
    },
    respondWith: () => {
      respondidoApi = true;
    },
  });
  assert.equal(respondidoApi, false);

  // 2) POST nunca se intercepta
  let respondidoPost = false;
  onFetch({
    request: {
      method: 'POST',
      mode: 'navigate',
      url: 'https://administracionextra.asistodo.com.ar/login',
    },
    respondWith: () => {
      respondidoPost = true;
    },
  });
  assert.equal(respondidoPost, false);

  // 3) Navegación GET online pasa directo a red
  let promOnline = null;
  onFetch({
    request: {
      method: 'GET',
      mode: 'navigate',
      url: 'https://administracionextra.asistodo.com.ar/',
    },
    respondWith: (p) => {
      promOnline = p;
    },
  });
  assert.ok(promOnline);
  const resOnline = await promOnline;
  assert.equal(resOnline.status, 200);

  // 4) Navegación GET offline responde 503 HTML sin caché
  fetchImpl = async () => {
    throw new TypeError('Failed to fetch');
  };
  let promOffline = null;
  onFetch({
    request: {
      method: 'GET',
      mode: 'navigate',
      url: 'https://administracionextra.asistodo.com.ar/',
    },
    respondWith: (p) => {
      promOffline = p;
    },
  });
  const resOffline = await promOffline;
  assert.equal(resOffline.status, 503);
  assert.equal(resOffline.headers.get('Cache-Control'), 'no-store');
  const htmlOffline = await resOffline.text();
  assert.match(htmlOffline, /Administración Extra/);
  assert.match(htmlOffline, /Sin conexión con el servidor/);
});

test('registrarServiceWorker solo registra en producción al disparar load y loguea errores', async () => {
  const llamadas = [];
  const warnings = [];
  const loadHandlers = [];

  // En dev no registra nada
  registrarServiceWorker({
    isProd: false,
    serviceWorker: {
      register: async (...args) => {
        llamadas.push(args);
        return {};
      },
    },
    win: { addEventListener: (_ev, fn) => loadHandlers.push(fn) },
    logger: { warn: (...args) => warnings.push(args) },
  });
  assert.equal(loadHandlers.length, 0);
  assert.equal(llamadas.length, 0);

  // En prod registra /sw.js con updateViaCache: 'none'
  registrarServiceWorker({
    isProd: true,
    serviceWorker: {
      register: async (...args) => {
        llamadas.push(args);
        throw new Error('fallo simulado');
      },
    },
    win: { addEventListener: (_ev, fn) => loadHandlers.push(fn) },
    logger: { warn: (...args) => warnings.push(args) },
  });
  assert.equal(loadHandlers.length, 1);
  loadHandlers[0]();
  await new Promise((r) => setTimeout(r, 10));

  assert.deepEqual(llamadas, [['/sw.js', { scope: '/', updateViaCache: 'none' }]]);
  assert.equal(warnings.length, 1);
});
