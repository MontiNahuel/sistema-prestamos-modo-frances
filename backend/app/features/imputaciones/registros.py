"""Detalle registro por registro de una lista, para revisar a cada persona."""

from pydantic import BaseModel

from app.features.imputaciones import repository
from app.features.imputaciones.icbc import MOTIVOS
from app.features.imputaciones.service import Bloque


class RegistroLista(BaseModel):
    referencia: str
    id_persona: int | None  # vacío si no se puede saber con seguridad quién es
    id_persona_banco: int
    documento: str = ""
    nombre: str = ""
    cbu: str
    importe_centavos: int | None
    resultado: str  # vacío si el banco no respondió
    descripcion: str
    haber: str | None = None
    estado_cuota: str | None = None  # como está ahora en CoopYa


def detallar(bloque: Bloque) -> list[RegistroLista]:
    """Devuelve lo que respondió el banco y, al final, lo enviado que quedó sin respuesta."""
    control = bloque.control
    registros = bloque.lista.registros
    if control.estado == "NO_ESTA":
        # El número que informa el banco puede no ser el de CoopYa: la persona se busca por CBU.
        duenos = repository.personas_por_cbu(sorted({r.cbu for r in registros}))
        personas = {cbu: next(iter(ids)) for cbu, ids in duenos.items() if len(ids) == 1}
        cuotas = {}
    else:
        personas = {}
        cuotas = repository.cuotas_de_lista(control.numero)

    def armar(r, resultado: str, descripcion: str) -> RegistroLista:
        propias = cuotas.get((r.referencia, r.id_persona))
        cuota = max(propias, key=lambda c: c.haber) if propias else None
        return RegistroLista(
            referencia=r.referencia, id_persona_banco=r.id_persona, cbu=r.cbu, importe_centavos=r.importe_centavos,
            id_persona=personas.get(r.cbu) if control.estado == "NO_ESTA" else r.id_persona,
            resultado=resultado, descripcion=descripcion, haber=cuota.haber if cuota else None,
            estado_cuota=cuota.estado if cuota else None,
        )

    filas = [armar(r, r.resultado, MOTIVOS.get(r.resultado, "Código no informado en el instructivo")) for r in registros]
    filas += [armar(r, "", f"Sin respuesta del banco · CBU {'válido' if r.cbu_valido else 'inválido'}")
              for r in control.sin_respuesta]
    fichas = repository.nombres(sorted({f.id_persona for f in filas if f.id_persona is not None}))
    for fila in filas:
        fila.documento, fila.nombre = fichas.get(fila.id_persona, ("", ""))
    return filas
