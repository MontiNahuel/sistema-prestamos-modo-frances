"""Control de cada lista recibida contra lo enviado desde CoopYa."""

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.features.imputaciones.icbc import MOTIVOS, ListaRecibida, Registro, cbu_valido, no_procesado
from app.features.imputaciones.repository import ListaEnviada

Estado = Literal["LISTA", "INCOMPLETA", "NO_COINCIDE", "YA_RESPONDIDA", "NO_ESTA"]


class ResultadoBanco(BaseModel):
    codigo: str
    descripcion: str
    registros: int
    importe_centavos: int


class SinRespuesta(BaseModel):
    referencia: str
    id_persona: int
    cbu: str
    cbu_valido: bool
    importe_centavos: int | None
    completable: bool  # tiene importe y un único movimiento donde anotar el NP


class ListaControlada(BaseModel):
    numero: int
    numero_banco: int  # el que trajo la respuesta; distinto de `numero` si hubo que corregirlo
    estado: Estado
    motivos: list[str]
    vencimientos: list[str]
    enviados: int | None
    recibidos: int
    importe_centavos: int
    cobrados: int
    cobrado_centavos: int
    rechazados: int
    resultados: list[ResultadoBanco]
    sin_respuesta: list[SinRespuesta]
    huella: str


def _plural(cantidad: int, uno: str, varios: str) -> str:
    return f"{cantidad} {uno if cantidad == 1 else varios}"


def controlar(recibida: ListaRecibida, enviada: ListaEnviada | None, numero_banco: int | None = None) -> ListaControlada:
    """Compara una lista por referencia, persona, CBU e importe y define si se puede imputar."""
    renumerada = numero_banco not in (None, recibida.numero)
    registros = recibida.registros
    cobrados = [r for r in registros if r.resultado == "OK"]
    motivos: list[str] = []
    faltantes: list[SinRespuesta] = []

    if enviada is None:
        estado: Estado = "NO_ESTA"
        motivos.append("CoopYa no tiene una presentación ICBC con este número.")
    else:
        originales = {(e.referencia, e.id_persona): e for e in enviada.registros}
        claves = Counter((r.referencia, r.id_persona) for r in registros)
        distintos = sum(
            1 for r in registros
            if (e := originales.get((r.referencia, r.id_persona))) is None
            or e.cbu != r.cbu or e.importe_centavos != r.importe_centavos
        )
        if distintos:
            motivos.append(_plural(distintos, "registro no coincide", "registros no coinciden")
                           + " con la persona, el CBU o el importe enviados.")
        repetidos = sum(n - 1 for n in claves.values())
        if repetidos:
            motivos.append(_plural(repetidos, "registro repetido", "registros repetidos") + " en el archivo.")
        reversiones = sum(r.reversion for r in registros)
        if reversiones:
            motivos.append(_plural(reversiones, "registro es", "registros son")
                           + " de reversión y se deben revisar aparte.")
        # Sin un único movimiento, CoopYa guarda la respuesta pero no tiene dónde imputarla.
        sin_movimiento = sum(e.movimientos != 1 for clave, e in originales.items() if clave in claves)
        if sin_movimiento:
            motivos.append(_plural(sin_movimiento, "registro enviado no tiene", "registros enviados no tienen")
                           + " un único movimiento donde imputar.")
        if enviada.cantidad_pie != len(enviada.registros) or len(originales) != len(enviada.registros):
            motivos.append("La presentación guardada en CoopYa tiene cantidades o referencias inconsistentes.")

        faltantes = [
            SinRespuesta(referencia=e.referencia, id_persona=e.id_persona, cbu=e.cbu,
                         cbu_valido=cbu_valido(e.cbu), importe_centavos=e.importe_centavos,
                         completable=e.movimientos == 1 and e.importe_centavos is not None)
            for clave, e in originales.items() if clave not in claves
        ]
        no_coincide = bool(motivos)
        if renumerada:
            motivos.insert(0, f"El banco la devolvió con el número {numero_banco}. Coincide registro por registro con "
                              f"la lista {recibida.numero} de CoopYa: al imputar sólo se corrige ese número.")
        if faltantes:
            motivos.append(_plural(len(faltantes), "registro enviado quedó", "registros enviados quedaron")
                           + " sin respuesta del banco.")
        if enviada.tiene_respuesta:
            estado = "YA_RESPONDIDA"
            motivos.insert(0, "CoopYa ya tiene una respuesta cargada para esta lista.")
        elif no_coincide:
            estado = "NO_COINCIDE"
        else:
            estado = "INCOMPLETA" if faltantes else "LISTA"

    cantidades = Counter(r.resultado for r in registros)
    importes: Counter[str] = Counter()
    for r in registros:
        importes[r.resultado] += r.importe_centavos
    return ListaControlada(
        numero=recibida.numero, numero_banco=recibida.numero if numero_banco is None else numero_banco, estado=estado, motivos=motivos,
        vencimientos=sorted({r.vencimiento for r in registros}),
        enviados=len(enviada.registros) if enviada else None,
        recibidos=len(registros), importe_centavos=sum(importes.values()),
        cobrados=len(cobrados), cobrado_centavos=importes["OK"],
        rechazados=len(registros) - len(cobrados),
        resultados=[
            ResultadoBanco(codigo=codigo, descripcion=MOTIVOS.get(codigo, "Código no informado en el instructivo"),
                           registros=cantidad, importe_centavos=importes[codigo])
            for codigo, cantidad in sorted(cantidades.items(), key=lambda x: (x[0] != "OK", -x[1], x[0]))
        ],
        sin_respuesta=faltantes, huella=recibida.huella(),
    )


@dataclass(frozen=True)
class Bloque:
    """Parte de una lista recibida que tiene un único destino en CoopYa."""

    control: ListaControlada
    lista: ListaRecibida  # con el número corregido, si hizo falta
    original: ListaRecibida

    def completados(self) -> list[Registro]:
        """Renglones que el banco no respondió, para que CoopYa reciba la lista entera."""
        return [no_procesado(self.lista.registros[0], referencia=f.referencia, id_persona=f.id_persona, cbu=f.cbu,
                             importe_centavos=f.importe_centavos) for f in self.control.sin_respuesta]


def _sin_lista(registro) -> tuple:
    """Todo lo que identifica un renglón, menos el número de lista."""
    return registro.referencia[7:], registro.id_persona, registro.cbu, registro.importe_centavos


def separar_ajenos(lista: ListaRecibida, enviada: ListaEnviada | None) -> tuple[list[Registro], list[Registro]]:
    """Divide los renglones entre los que son de esta lista de CoopYa y los que no tienen nada que ver.

    Uno que comparte orden y persona pero cambió el CBU o el importe se considera propio: es una
    discrepancia que hay que mirar, no un cobro de otra lista.
    """
    if enviada is None:
        return [], lista.registros
    claves = {(e.referencia, e.id_persona) for e in enviada.registros}
    propios = [r for r in lista.registros if (r.referencia, r.id_persona) in claves]
    ajenos = [r for r in lista.registros if (r.referencia, r.id_persona) not in claves]
    return propios, ajenos


def armar_bloques(recibidas: list[ListaRecibida], enviadas: dict[int, ListaEnviada]) -> list[Bloque]:
    """Ubica cada renglón en la lista de CoopYa que le corresponde, aunque haya vuelto con otro número.

    Para corregir el número se exige el mismo vencimiento y que TODOS los renglones coincidan en
    orden, persona, CBU e importe con una única lista. Si no, quedan sin presentación.
    """
    bloques: list[Bloque] = []
    con_respuesta_propia = {
        lista.numero for lista in recibidas if separar_ajenos(lista, enviadas.get(lista.numero))[0]
    }
    for lista in recibidas:
        propios, ajenos = separar_ajenos(lista, enviadas.get(lista.numero))
        if propios:
            propia = ListaRecibida(lista.numero, lista.cabecera, propios)
            bloques.append(Bloque(controlar(propia, enviadas[lista.numero]), propia, propia))
        sueltos: list[Registro] = []
        for vencimiento in sorted({r.vencimiento for r in ajenos}):
            grupo = [r for r in ajenos if r.vencimiento == vencimiento]
            buscados = {_sin_lista(r) for r in grupo}
            destinos = [
                numero for numero, enviada in enviadas.items()
                if numero not in con_respuesta_propia and enviada.vencimiento == vencimiento
                and buscados <= {_sin_lista(e) for e in enviada.registros}
            ]
            if len(destinos) != 1:
                sueltos.extend(grupo)
                continue
            corregida = ListaRecibida(destinos[0], lista.cabecera, [r.con_lista(destinos[0]) for r in grupo])
            bloques.append(Bloque(controlar(corregida, enviadas[destinos[0]], lista.numero), corregida,
                                  ListaRecibida(lista.numero, lista.cabecera, grupo)))
        if sueltos:
            resto = ListaRecibida(lista.numero, lista.cabecera, sueltos)
            control = controlar(resto, None)
            if enviadas.get(lista.numero):
                control.motivos = [f"La lista {lista.numero} de CoopYa tiene otras personas: "
                                   "esta respuesta es de una presentación que CoopYa no registró."]
            bloques.append(Bloque(control, resto, resto))
    return bloques
