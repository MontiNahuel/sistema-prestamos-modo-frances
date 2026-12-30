import { apiClient } from './client';

export interface SistemaSso {
  clave: string;
  nombre: string;
}

/** Sistemas a los que se puede saltar, según la configuración del servidor. */
export function listarSistemas(): Promise<SistemaSso[]> {
  return apiClient<SistemaSso[]>('/api/v1/auth/sso/sistemas');
}

/** Emite un pase y devuelve la dirección que abre el otro sistema con la sesión iniciada. */
export async function pedirUrlDeSalto(clave: string): Promise<string> {
  const { url } = await apiClient<{ url: string }>(`/api/v1/auth/sso/ir/${encodeURIComponent(clave)}`, { method: 'POST' });
  return url;
}

/** Canjea el pase que trajo la dirección y devuelve la sesión. */
export async function ingresarConPase(ticket: string, origen: string): Promise<string> {
  const { token } = await apiClient<{ token: string }>('/api/v1/auth/sso/ingresar', {
    method: 'POST',
    body: JSON.stringify({ ticket, origen })
  });
  return token;
}
