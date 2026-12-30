"""Empresa de las listas de Banco Nación, que no guardan el CUIT en la cabecera."""

import sqlite3

import pytest

from app.features.presentaciones_reporte.repository import AUDITORIAS, CUIT_POR_CUENTA_NACION, cabeceras


@pytest.mark.parametrize("casa, cuenta, cuit", [
    ("0085", "0005502347", "30663334014"),
    ("0085 ", " 0005502347", "30663334014"),
    ("0096", "0005502347", None),
    ("0085", "0009999999", None),
    (None, None, None),
])
def test_la_cuenta_de_nacion_identifica_a_la_empresa(casa, cuenta, cuit):
    with sqlite3.connect(":memory:") as db:
        db.create_function("CONCAT", -1, lambda *partes: "".join(p or "" for p in partes))
        fila = db.execute(
            f"SELECT {CUIT_POR_CUENTA_NACION} FROM (SELECT ? AS Cab_Casa, ? AS Cab_Cuenta) a", (casa, cuenta),
        ).fetchone()
    assert fila[0] == cuit


def test_la_cabecera_de_nacion_informa_la_empresa():
    assert "a.Cab_Cuenta" in cabeceras("NACION", AUDITORIAS["NACION"], por_numero=False)
