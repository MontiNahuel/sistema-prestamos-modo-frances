export interface RegistrarServiceWorkerOptions {
  isProd?: boolean;
  serviceWorker?: Pick<ServiceWorkerContainer, 'register'>;
  win?: Pick<Window, 'addEventListener'>;
  logger?: Pick<Console, 'warn'>;
}

export function registrarServiceWorker(
  options: RegistrarServiceWorkerOptions = {}
): void {
  const isProd = options.isProd ?? Boolean(import.meta.env?.PROD);
  if (!isProd) return;

  const sw =
    options.serviceWorker ??
    (typeof navigator !== 'undefined' && 'serviceWorker' in navigator
      ? navigator.serviceWorker
      : undefined);
  const win = options.win ?? (typeof window !== 'undefined' ? window : undefined);
  const logger = options.logger ?? console;

  if (!sw || !win) return;

  win.addEventListener('load', () => {
    sw.register('/sw.js', { scope: '/', updateViaCache: 'none' }).catch((err: unknown) => {
      logger.warn('No se pudo registrar el Service Worker PWA:', err);
    });
  });
}
