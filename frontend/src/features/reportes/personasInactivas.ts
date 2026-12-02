import type { Columna, Reporte, Valor } from './reportes';

export type PersonaInactivaSQL = Record<string, Valor>;

export const FILTROS_PERSONAS_INACTIVAS_VACIOS = {
  estado: '', altaDesde: '', altaHasta: '', bajaDesde: '', bajaHasta: '',
};

export type FiltrosPersonasInactivas = typeof FILTROS_PERSONAS_INACTIVAS_VACIOS;

export const RANGOS_PERSONAS_INACTIVAS = [
  { titulo: 'Fecha de alta', campo: 'FechaAlta', desde: 'altaDesde', hasta: 'altaHasta' },
  { titulo: 'Fecha de baja', campo: 'FechaBaja', desde: 'bajaDesde', hasta: 'bajaHasta' },
] as const;

const columnas: Columna[] = [
  { key: 'Id', titulo: 'ID persona', tipo: 'numero' },
  { key: 'NroSocio', titulo: 'N° socio', tipo: 'numero' },
  { key: 'Apellido', titulo: 'Apellido' },
  { key: 'Nombre', titulo: 'Nombre' },
  { key: 'NumeroDoc', titulo: 'Documento' },
  { key: 'Cuil', titulo: 'CUIL' },
  { key: 'EstadoNombre', titulo: 'Estado persona' },
  { key: 'FechaAlta', titulo: 'Fecha de alta', tipo: 'fecha-hora' },
  { key: 'FechaBaja', titulo: 'Fecha de baja', tipo: 'fecha-hora' },
  { key: 'Mail', titulo: 'Email' },
  { key: 'Calle', titulo: 'Calle' },
  { key: 'NumeroCalle', titulo: 'Número de calle' },
  { key: 'Piso', titulo: 'Piso' },
  { key: 'Dpto', titulo: 'Departamento' },
  { key: 'CP', titulo: 'Código postal' },
  { key: 'ProvinciaId', titulo: 'ID provincia', tipo: 'numero' },
  { key: 'LocalidadId', titulo: 'ID localidad', tipo: 'numero' },
  { key: 'Observaciones', titulo: 'Observaciones' },
  { key: 'FechaNac', titulo: 'Fecha de nacimiento', tipo: 'fecha-hora' },
  { key: 'FechaAsociado', titulo: 'Fecha de asociación', tipo: 'fecha-hora' },
  { key: 'FechaServicio', titulo: 'Fecha de servicio', tipo: 'fecha-hora' },
  { key: 'FechaServicioAsistodo', titulo: 'Fecha de servicio Asistodo', tipo: 'fecha-hora' },
  { key: 'Estado', titulo: 'Código de estado', tipo: 'numero' },
  { key: 'TipoDoc', titulo: 'Tipo de documento', tipo: 'numero' },
  { key: 'NroEnte', titulo: 'N° ente' },
  { key: 'Tipo', titulo: 'Código de tipo', tipo: 'numero' },
  { key: 'Razon', titulo: 'Código de razón', tipo: 'numero' },
  { key: 'Sexo', titulo: 'Código de sexo', tipo: 'numero' },
  { key: 'Remuneracion', titulo: 'Remuneración (ARS)', tipo: 'pesos' },
  { key: 'CapitalSocial', titulo: 'Capital social (ARS)', tipo: 'pesos' },
  { key: 'PlanId_CuotaSocial', titulo: 'ID plan Cuota Social', tipo: 'numero' },
  { key: 'PlanId_ServEsp', titulo: 'ID plan Servicios', tipo: 'numero' },
  { key: 'PlanId_Asistodo', titulo: 'ID plan Asistodo', tipo: 'numero' },
  { key: 'UsuarioAlta', titulo: 'ID usuario de alta', tipo: 'numero' },
  { key: 'UsuarioModif', titulo: 'ID usuario de modificación', tipo: 'numero' },
  { key: 'TipoCuit', titulo: 'Tipo de CUIT', tipo: 'numero' },
  { key: 'Organismo', titulo: 'ID organismo', tipo: 'numero' },
  { key: 'TipoJub', titulo: 'Tipo de jubilación', tipo: 'numero' },
];

/** Normaliza el texto para buscar con o sin tildes. */
function normalizar(valor: Valor | undefined): string {
  return String(valor ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

/** Usa el código para que el filtro funcione aunque falte la descripción del catálogo. */
function claveEstado(persona: PersonaInactivaSQL): string {
  return String(persona.Estado ?? 'sin-estado');
}

/** Devuelve las opciones del listado completo, incluso si hay un filtro activo. */
export function obtenerEstadosPersonasInactivas(personas: PersonaInactivaSQL[]): [string, string][] {
  const estados = new Map<string, string>();
  for (const persona of personas) {
    const clave = claveEstado(persona);
    if (estados.has(clave)) continue;
    const nombre = String(persona.EstadoNombre ?? '').trim();
    estados.set(clave, nombre || (persona.Estado == null ? 'Sin estado asignado' : `Estado ${clave}`));
  }
  return [...estados].sort((a, b) => a[1].localeCompare(b[1], 'es'));
}

/** Construye el reporte completo conservando el orden devuelto por SQL. */
export function construirReportePersonasInactivas(
  personas: PersonaInactivaSQL[],
  busqueda: string,
  filtros: FiltrosPersonasInactivas = FILTROS_PERSONAS_INACTIVAS_VACIOS,
): Reporte {
  const buscar = normalizar(busqueda).trim().replace(/\s+/g, ' ');
  const rangos = RANGOS_PERSONAS_INACTIVAS.filter(({ desde, hasta }) => filtros[desde] || filtros[hasta]);
  const hayFiltros = Boolean(buscar || filtros.estado || rangos.length);
  const filas = hayFiltros ? personas.filter(p => {
    if (filtros.estado && claveEstado(p) !== filtros.estado) return false;
    for (const { campo, desde, hasta } of rangos) {
      const dia = String(p[campo] ?? '').slice(0, 10);
      if (!dia || (filtros[desde] && dia < filtros[desde]) || (filtros[hasta] && dia > filtros[hasta])) return false;
    }
    if (!buscar) return true;
    const nombre = String(p.Nombre ?? '').trim();
    const apellido = String(p.Apellido ?? '').trim();
    const campos = [p.Id, p.NroSocio, `${nombre} ${apellido}`, `${apellido} ${nombre}`, p.NumeroDoc, p.Cuil, p.Mail];
    return campos.some(campo => normalizar(campo).replace(/\s+/g, ' ').includes(buscar));
  }) : personas;
  // Conserva también cualquier campo agregado a Personas después del esquema documentado.
  const conocidas = new Set(columnas.map(c => c.key));
  const adicionales = [...new Set(personas.flatMap(p => Object.keys(p)))].filter(key => !conocidas.has(key));
  return {
    titulo: 'Personas inactivas',
    columnas: [...columnas, ...adicionales.map(key => ({ key, titulo: key }))],
    filas,
    resumen: [{ titulo: 'Personas inactivas', valor: personas.length },
      ...(hayFiltros ? [{ titulo: 'Resultados filtrados', valor: filas.length }] : [])],
    notas: [
      'Fuente: dbo.Personas y dbo.TipoEstados de la base SQL CoopYa configurada. Consulta actual, sin límite de cantidad ni filtro de período.',
      'Incluye personas con un código de estado distinto de 1 (Activo) y personas sin estado asignado.',
      ...(filtros.estado ? [`Estado seleccionado: ${new Map(obtenerEstadosPersonasInactivas(personas)).get(filtros.estado) ?? filtros.estado}.`] : []),
      ...rangos.map(({ titulo, desde, hasta }) => `${titulo}: desde ${filtros[desde] || 'cualquier fecha'} hasta ${filtros[hasta] || 'cualquier fecha'} (inclusive).`),
      'Orden: fecha de alta descendente y, en caso de empate, ID descendente. Las altas sin fecha quedan al final; no representa la fecha de cambio a inactivo.',
      'Las fechas y horas conservan el valor registrado en SQL, sin conversión de zona horaria. Los códigos de catálogo se muestran con sus ID originales.',
      'Excel incluye todas las personas del resultado y todos los campos de Personas, sin limitarse a la página visible. Remuneración y capital social están expresados en pesos.',
    ],
    advertencias: [],
  };
}
