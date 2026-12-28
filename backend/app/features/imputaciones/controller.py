"""API de Imputación: separa la respuesta del banco, la controla y la imputa dejando constancia."""

import hashlib
from io import BytesIO
import logging
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel
import pyodbc
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.auth.service import AuthService
from app.features.imputaciones import historial, repository
from app.features.imputaciones.cliente import (
    ImputacionIncierta, ImputacionRechazada, cargar_respuesta_icbc, registrar_cobro_manual,
)
from app.features.imputaciones.cobros import CobroManual, candidatos, planificar
from app.features.imputaciones.icbc import MAX_BYTES, ArchivoInvalido, ListaRecibida, Registro, separar
from app.features.imputaciones.planilla import MAX_BYTES as MAX_PLANILLA, PlanillaInvalida, leer_planilla
from app.features.imputaciones.registros import RegistroLista, detallar
from app.features.imputaciones.service import Bloque, ListaControlada, armar_bloques, separar_ajenos

router = APIRouter(
    prefix="/imputaciones/icbc",
    tags=["Imputación"],
    dependencies=[Depends(obtener_perfil_verificado)],
)
logger = logging.getLogger(__name__)

Archivo = Annotated[UploadFile, File()]
Planilla = Annotated[UploadFile | None, File()]


class Destino(BaseModel):
    """Sistema en el que se va a imputar, para mostrarlo antes de confirmar."""

    produccion: bool
    sitio: str
    base: str


class AnalisisImputacion(BaseModel):
    destino: Destino
    registros: int
    importe_centavos: int
    cobrados: int
    cobrado_centavos: int
    listas: list[ListaControlada]
    cobros: list[CobroManual]


class ResultadoImputacion(BaseModel):
    operacion: int
    completa: bool
    mensaje: str
    respuestas: int
    imputados: int


class ResultadoCobro(BaseModel):
    clave: str
    operacion: int | None = None
    estado: Literal["APLICADA", "RECHAZADA", "INCIERTA", "OMITIDO"]
    mensaje: str


class ResultadoCobros(BaseModel):
    resultados: list[ResultadoCobro]
    detenido: bool  # hubo algo que revisar antes de seguir


def destino() -> Destino:
    """Informa contra qué CoopYa trabaja este servidor."""
    return Destino(produccion="prod" in settings.COOPYA_DB_NAME.lower(),
                   sitio=urlsplit(settings.COOPYA_BASE_URL).hostname or "", base=settings.COOPYA_DB_NAME)


def leer_listas(archivo: UploadFile) -> list[ListaRecibida]:
    """Lee el archivo subido y devuelve sus listas, o explica por qué no se puede usar."""
    contenido = archivo.file.read(MAX_BYTES + 1)
    if len(contenido) > MAX_BYTES:
        raise HTTPException(413, "El archivo supera el máximo de 20 MB.")
    try:
        return separar(contenido)
    except ArchivoInvalido as exc:
        raise HTTPException(422, str(exc)) from None


def buscar_lista(listas: list[ListaRecibida], numero: int) -> ListaRecibida:
    """Ubica una lista dentro del archivo subido."""
    for lista in listas:
        if lista.numero == numero:
            return lista
    raise HTTPException(404, f"El archivo no contiene la lista {numero}.")


def controlar_en_coopya(listas: list[ListaRecibida]) -> list[Bloque]:
    """Controla las listas contra las presentaciones guardadas en CoopYa SQL."""
    try:
        enviadas = repository.obtener_enviadas([lista.numero for lista in listas])
        vencimientos = sorted({r.vencimiento for lista in listas
                               for r in separar_ajenos(lista, enviadas.get(lista.numero))[1]})
        otras = set(repository.listas_por_vencimiento(vencimientos)) - set(enviadas)
        enviadas |= repository.obtener_enviadas(sorted(otras))
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudieron consultar las presentaciones ICBC en CoopYa SQL")
        raise HTTPException(503, "No se pudieron controlar las listas contra CoopYa SQL.") from None
    return armar_bloques(listas, enviadas)


def buscar_bloque(archivo: UploadFile, huella: str) -> Bloque:
    """Vuelve a controlar el archivo y ubica la lista elegida por su contenido exacto."""
    for bloque in controlar_en_coopya(leer_listas(archivo)):
        if bloque.control.huella == huella:
            return bloque
    raise HTTPException(409, "La lista cambió desde el control. Volvé a controlar el archivo.")


def planificar_cobros(db: Session, bloques: list[Bloque], planilla: UploadFile | None) -> list[CobroManual]:
    """Arma la propuesta de cobros manuales con lo que hay en CoopYa, la planilla y el historial."""
    documentos: dict[str, set[str]] = {}
    if planilla is not None:
        contenido = planilla.file.read(MAX_PLANILLA + 1)
        if len(contenido) > MAX_PLANILLA:
            raise HTTPException(413, "La planilla supera el máximo de 15 MB.")
        try:
            documentos = leer_planilla(contenido)
        except PlanillaInvalida as exc:
            raise HTTPException(422, str(exc)) from None
    claves = [c for original, en_coopya, _ in candidatos(bloques)
              for c in (historial.clave(original), historial.clave_completado(en_coopya))]
    try:
        return planificar(bloques, documentos, historial.claves_vigentes(db, claves))
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudieron vincular los cobros con CoopYa SQL")
        raise HTTPException(503, "No se pudieron buscar las personas y cuotas en CoopYa SQL.") from None


def exigir_destino(base: str) -> None:
    """Evita imputar en un sistema distinto del que se mostró en pantalla."""
    if base != settings.COOPYA_DB_NAME:
        raise HTTPException(409, "El sistema de destino cambió desde el control. Volvé a controlar el archivo.")


def identificar_archivo(archivo: UploadFile) -> historial.Archivo:
    """Nombre y huella del archivo original del banco."""
    archivo.file.seek(0)
    sha256 = hashlib.sha256(archivo.file.read()).hexdigest()
    return historial.Archivo((archivo.filename or "sin nombre").replace("\\", "/").rsplit("/", 1)[-1], sha256)


@router.post("/analizar", response_model=AnalisisImputacion)
def analizar(archivo: Archivo, planilla: Planilla = None, db: Session = Depends(get_db)):
    """Separa el archivo general y propone qué hacer con cada lista y cobro. No modifica datos."""
    bloques = controlar_en_coopya(leer_listas(archivo))
    listas = [b.control for b in bloques]
    return AnalisisImputacion(
        destino=destino(),
        registros=sum(lista.recibidos for lista in listas),
        importe_centavos=sum(lista.importe_centavos for lista in listas),
        cobrados=sum(lista.cobrados for lista in listas),
        cobrado_centavos=sum(lista.cobrado_centavos for lista in listas),
        listas=listas,
        cobros=planificar_cobros(db, bloques, planilla),
    )


@router.post("/registros", response_model=list[RegistroLista])
def registros(archivo: Archivo, huella: Annotated[str, Form(min_length=64, max_length=64)]):
    """Muestra cada registro de una lista con su persona y su cuota. No modifica datos."""
    bloque = buscar_bloque(archivo, huella)
    try:
        return detallar(bloque)
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudo consultar el detalle de la lista ICBC %s", bloque.control.numero)
        raise HTTPException(503, "No se pudieron buscar las personas de la lista en CoopYa SQL.") from None


@router.post("/descargar")
def descargar(archivo: Archivo, lista: Annotated[int | None, Form(ge=0, le=999999)] = None):
    """Descarga una lista en TXT o todas en un ZIP."""
    listas = leer_listas(archivo)
    if lista is not None:
        elegida = buscar_lista(listas, lista)
        nombre, tipo, contenido = elegida.nombre, "text/plain", elegida.contenido()
    else:
        salida = BytesIO()
        with ZipFile(salida, "w", ZIP_DEFLATED) as comprimido:
            for elegida in listas:
                comprimido.writestr(elegida.nombre, elegida.contenido())
        nombre, tipo, contenido = "RESPUESTAS_ICBC_POR_LISTA.zip", "application/zip", salida.getvalue()
    return Response(contenido, media_type=tipo, headers={
        "Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store",
    })


def _token(authorization: str | None, x_token: str | None) -> str:
    return AuthService.limpiar_token(authorization if authorization is not None else x_token)


def _estado_en_coopya(lista: int, esperados: int) -> tuple[str, repository.Carga | None]:
    """Mira en CoopYa cómo quedó una lista, sin suponer nada si no se puede consultar."""
    try:
        carga = repository.obtener_carga(lista)
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudo verificar la lista ICBC %s después de enviarla", lista)
        return "INCIERTA", None
    # En una carga parcial CoopYa podría responder por su cuenta los que faltan.
    if carga.respuestas == carga.imputados >= esperados:
        return "APLICADA", carga
    return ("INCIERTA" if carga.respuestas else "SIN_CARGA"), carga


@router.post("/imputar", response_model=ResultadoImputacion)
def imputar(
    request: Request,
    archivo: Archivo,
    huella: Annotated[str, Form(min_length=64, max_length=64)],
    base: Annotated[str, Form(max_length=60)],
    completar: Annotated[bool, Form()] = False,
    authorization: Annotated[str | None, Header()] = None,
    x_token: Annotated[str | None, Header(alias="X-Auth-Token")] = None,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
    db: Session = Depends(get_db),
):
    """Vuelve a controlar la lista, la anota en el historial, la carga y verifica cómo quedó.

    Con `completar`, lo que el banco no respondió se agrega como no procesado (NP). Es para las
    versiones de CoopYa que sólo aceptan listas enteras; sin él se envía lo recibido.
    """
    exigir_destino(base)
    bloque = buscar_bloque(archivo, huella)
    control, lista = bloque.control, bloque.lista
    if control.estado not in ("LISTA", "INCOMPLETA"):
        raise HTTPException(409, " ".join([f"La lista {lista.numero} no se puede imputar.", *control.motivos]))
    token = _token(authorization, x_token)
    faltan = len(control.sin_respuesta)
    tipo, detalle, completados = "LISTA", [*control.motivos], []
    if faltan and completar:
        if not all(f.completable for f in control.sin_respuesta):
            raise HTTPException(409, "Hay registros sin respuesta que CoopYa no tiene cómo imputar. No se puede completar "
                                     "la lista.")
        tipo, completados = "LISTA_COMPLETADA", bloque.completados()
        detalle.append(f"Se completaron {faltan} como no procesados (NP).")
        lista = ListaRecibida(lista.numero, lista.cabecera,
                              sorted([*lista.registros, *completados], key=lambda r: r.referencia))
    elif faltan:
        tipo = "LISTA_INCOMPLETA"
        detalle.append("Se envió sólo lo recibido.")

    try:
        operacion = historial.iniciar(
            db, quien=historial.Quien(perfil.id, perfil.usuario, request.client.host if request.client else None),
            archivo=identificar_archivo(archivo), tipo=tipo,
            lista_banco=control.numero_banco, lista_coopya=lista.numero,
            detalle=" ".join(detalle) or "Coincide registro por registro con lo enviado.",
            original=bloque.original.contenido(), enviado=lista.contenido(),
            registros=[(r, {"id_persona": r.id_persona, "identificado_por": "LISTA"})
                       for r in [*bloque.original.registros, *completados]],
        )
    except historial.YaImputado as exc:
        raise HTTPException(409, str(exc)) from None

    logger.info("Imputación ICBC %s: lista %s, %s registros, usuario %s",
                operacion, lista.numero, len(lista.registros), perfil.id)
    mensaje, rechazo = "", None
    try:
        mensaje = cargar_respuesta_icbc(token, lista.numero, lista.nombre, lista.contenido())
    except ImputacionRechazada as exc:
        mensaje, rechazo = str(exc), HTTPException(exc.status_code, str(exc))
    except (ImputacionIncierta, pyodbc.Error, RuntimeError) as exc:
        logger.error("CoopYa no confirmó la lista ICBC %s: %s", lista.numero, type(exc).__name__)
        mensaje = "CoopYa no contestó con claridad."

    estado, carga = _estado_en_coopya(lista.numero, len(lista.registros))
    if rechazo and estado == "SIN_CARGA":
        if tipo == "LISTA_INCOMPLETA" and rechazo.status_code == 409:
            rechazo.detail = (f"CoopYa no aceptó la carga parcial y no cambió nada: {mensaje.rstrip(' .')}. "
                              "Podés elegir completar con NP los registros sin respuesta.")
        historial.cerrar(db, operacion, "RECHAZADA", mensaje)
        raise rechazo
    if estado == "SIN_CARGA":
        estado = "INCIERTA"
    historial.cerrar(db, operacion, estado, mensaje)
    if carga is None or not carga.respuestas:
        raise HTTPException(502, f"No se pudo confirmar si la lista {lista.numero} quedó cargada. "
                                 f"Quedó anotada en el historial (operación {operacion}) para verificarla.")
    return ResultadoImputacion(operacion=operacion, completa=estado == "APLICADA", mensaje=mensaje,
                               respuestas=carga.respuestas, imputados=carga.imputados)


def _cobrar(db: Session, token: str, quien: historial.Quien, archivo: historial.Archivo,
            cobro: CobroManual, registro: Registro, cabecera: str) -> ResultadoCobro:
    """Registra un cobro manual y comprueba en CoopYa que haya quedado en la cuota elegida."""
    marca = f"[SF-{cobro.clave[:16]}]"
    fecha = f"{cobro.vencimiento[6:]}/{cobro.vencimiento[4:6]}/{cobro.vencimiento[:4]}"
    motivo = (f"Débito ICBC cobrado con vencimiento {fecha}, lista {cobro.lista_banco}, "
              f"referencia {cobro.referencia}, CBU terminado en {cobro.cbu[-4:]}."
              + (f" También cobrado en: {cobro.repetido_con}." if cobro.repetido_con else ""))[:440] + f" {marca}"
    try:
        operacion = historial.iniciar(
            db, quien=quien, archivo=archivo, tipo="COBRO_MANUAL", lista_banco=cobro.lista_banco, lista_coopya=None,
            detalle=motivo, original=ListaRecibida(registro.lista, cabecera, [registro]).contenido(), enviado=None,
            registros=[(registro, {
                "id_persona": cobro.id_persona, "identificado_por": cobro.identificado_por,
                "id_cuota": cobro.id_cuota, "haber": cobro.haber, "repetido_con": cobro.repetido_con or None,
            })],
        )
    except historial.YaImputado as exc:
        return ResultadoCobro(clave=cobro.clave, estado="OMITIDO", mensaje=str(exc))

    estado, mensaje, movimiento = "INCIERTA", "", None
    try:
        # La marca también detecta un cobro hecho desde otra instalación de este sistema.
        previo = repository.buscar_cobro_manual(cobro.id_persona, marca)
        if previo:
            estado, mensaje, movimiento = "APLICADA", "CoopYa ya tenía este cobro. No se volvió a registrar.", previo.id_movimiento
        else:
            _, mensaje = registrar_cobro_manual(
                token, id_persona=cobro.id_persona, id_cuota=cobro.id_cuota, haber=cobro.haber,
                importe_centavos=cobro.importe_centavos, motivo=motivo)
            hecho = repository.buscar_cobro_manual(cobro.id_persona, marca)
            if hecho:
                movimiento = hecho.id_movimiento
                if repository.estado_cuota(cobro.id_cuota) == "PAGADA":
                    estado = "APLICADA"
                else:
                    mensaje += " El cobro se registró, pero la cuota no quedó pagada: revisala en CoopYa."
    except ImputacionRechazada as exc:
        estado, mensaje = "RECHAZADA", str(exc)
    except (ImputacionIncierta, pyodbc.Error, RuntimeError) as exc:
        logger.error("CoopYa no confirmó el cobro manual de la operación %s: %s", operacion, type(exc).__name__)
        mensaje = "CoopYa no contestó con claridad. Verificá la operación en el historial."
    historial.cerrar(db, operacion, estado, mensaje, movimiento)
    return ResultadoCobro(clave=cobro.clave, operacion=operacion, estado=estado, mensaje=mensaje)


@router.post("/cobros/imputar", response_model=ResultadoCobros)
def imputar_cobros(
    request: Request,
    archivo: Archivo,
    claves: Annotated[list[str], Form(min_length=1, max_length=10)],
    base: Annotated[str, Form(max_length=60)],
    planilla: Planilla = None,
    authorization: Annotated[str | None, Header()] = None,
    x_token: Annotated[str | None, Header(alias="X-Auth-Token")] = None,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
    db: Session = Depends(get_db),
):
    """Registra cobros manuales de a uno. Se detiene ante el primero que no quede confirmado."""
    exigir_destino(base)
    bloques = controlar_en_coopya(leer_listas(archivo))
    cobros = {c.clave: c for c in planificar_cobros(db, bloques, planilla)}
    registros = {historial.clave(r): (r, b.original.cabecera)
                 for b in bloques if b.control.estado in ("NO_ESTA", "YA_RESPONDIDA") for r in b.original.registros}
    quien = historial.Quien(perfil.id, perfil.usuario, request.client.host if request.client else None)
    origen = identificar_archivo(archivo)
    token = _token(authorization, x_token)
    resultados: list[ResultadoCobro] = []
    for clave in dict.fromkeys(claves):
        cobro = cobros.get(clave)
        if cobro is None or cobro.estado != "PARA_IMPUTAR":
            resultados.append(ResultadoCobro(clave=clave, estado="OMITIDO",
                                             mensaje=cobro.motivo if cobro else "El archivo no tiene este cobro."))
            continue
        resultados.append(_cobrar(db, token, quien, origen, cobro, *registros[clave]))
        if resultados[-1].estado in ("RECHAZADA", "INCIERTA"):
            return ResultadoCobros(resultados=resultados, detenido=True)
    return ResultadoCobros(resultados=resultados, detenido=False)
