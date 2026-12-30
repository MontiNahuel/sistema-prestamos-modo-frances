import React, { useEffect, useRef } from 'react';
import { ingresarConPase } from '../../services/api/ssoApi';
import { leerPaseSso } from '../../utils/ssoHelpers';

interface EntradaSsoProps {
  onIngreso: (token: string) => void;
  onError: (mensaje: string) => void;
}

const AVISO = 'No pudimos ingresarte automáticamente. Iniciá sesión o volvé a saltar desde el otro sistema.';

/** Recibe a quien salta desde otro sistema: canjea el pase y abre la sesión. */
export const EntradaSso: React.FC<EntradaSsoProps> = ({ onIngreso, onError }) => {
  // El pase sirve una sola vez: evita canjearlo de nuevo si React repite el efecto.
  // No sumar una limpieza que descarte la respuesta: la pantalla quedaría en "Ingresando…".
  const iniciado = useRef(false);

  useEffect(() => {
    if (iniciado.current) return;
    iniciado.current = true;

    const pase = leerPaseSso(window.location.hash);
    window.history.replaceState({}, '', '/');

    const ingresar = async () => {
      try {
        if (!pase) throw new Error('El enlace no trae un pase');
        onIngreso(await ingresarConPase(pase.ticket, pase.origen));
      } catch {
        onError(AVISO);
      }
    };
    void ingresar();
  }, [onIngreso, onError]);

  return (
    <main role="status" className="flex min-h-screen items-center justify-center text-[#64748b] [font-family:system-ui,_sans-serif]">
      Ingresando…
    </main>
  );
};
