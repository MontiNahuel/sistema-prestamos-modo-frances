"""Consultas de personas para reportes de solo lectura en CoopYa SQL."""
from app.integrations.coopya_db_client import coopya_db_client


def consultar_personas_inactivas():
    """Incluye todas las personas inactivas, con el alta más reciente primero."""
    with coopya_db_client._connection() as conn:
        if conn is None:
            raise RuntimeError('Conexión deshabilitada')
        cursor = conn.cursor()
        # Cuota Social también considera activo únicamente el estado 1.
        cursor.execute("""
            SELECT p.*, e.Nombre AS EstadoNombre
            FROM dbo.Personas p
            LEFT JOIN dbo.TipoEstados e ON e.Id = p.Estado
            WHERE p.Estado <> 1 OR p.Estado IS NULL
            ORDER BY p.FechaAlta DESC, p.Id DESC
        """)
        columnas = [col[0] for col in cursor.description]
        return [dict(zip(columnas, fila)) for fila in cursor]
