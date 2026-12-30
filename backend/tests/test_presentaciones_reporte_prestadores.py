"""Prestador de las listas de servicios sin detalle de cuotas en CoopYa."""

import pytest

from app.features.presentaciones_reporte.prestadores import prestador_comun

UNO, DOS = {1: "Prestador Uno"}, {2: "Prestador Dos"}


@pytest.mark.parametrize("personas, por_persona, esperado", [
    ({10, 11}, {10: UNO, 11: UNO}, UNO),
    ({10, 11}, {10: UNO | DOS, 11: UNO}, UNO),
    ({10, 11}, {10: UNO, 11: DOS}, {}),
    ({10, 11}, {10: UNO | DOS, 11: UNO | DOS}, {}),
    ({10, 11}, {10: UNO}, {}),
    ({10, None}, {10: UNO}, {}),
    ({10}, {10: UNO}, {}),
    (set(), {}, {}),
])
def test_solo_deduce_el_unico_prestador_que_comparten_todas(personas, por_persona, esperado):
    assert prestador_comun(personas, por_persona) == esperado
