"""Lectura de las planillas de cuotas sociales para saber a qué documento corresponde un CBU."""

from collections import defaultdict
from io import BytesIO
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from app.features.filtros_masivos.xlsx_utils import _col_letters_to_index, _leer_shared_strings, _valor_celda

MAX_BYTES = 15 * 1024 * 1024
MAX_DESCOMPRIMIDO = 300 * 1024 * 1024
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOCUMENTO = {"DNI", "DOCUMENTO", "NUMERODOC", "NRODOC"}


class PlanillaInvalida(ValueError):
    """La planilla no se puede leer o no relaciona CBU con documento."""


def leer_planilla(contenido: bytes) -> dict[str, set[str]]:
    """Relaciona CBU y documento en todas las hojas. El CBU se reconoce por sus 22 dígitos."""
    documentos: dict[str, set[str]] = defaultdict(set)
    try:
        with ZipFile(BytesIO(contenido)) as libro:
            if sum(i.file_size for i in libro.infolist()) > MAX_DESCOMPRIMIDO:
                raise PlanillaInvalida("La planilla es demasiado grande.")
            textos = _leer_shared_strings(libro)
            for hoja in libro.namelist():
                if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", hoja):
                    _leer_hoja(ElementTree.fromstring(libro.read(hoja)), textos, documentos)
    except (BadZipFile, ElementTree.ParseError, KeyError):
        raise PlanillaInvalida("La planilla no es un Excel (.xlsx) válido.") from None
    if not documentos:
        raise PlanillaInvalida("La planilla no tiene columnas de CBU y documento.")
    return documentos


def _leer_hoja(raiz, textos: list[str], documentos: dict[str, set[str]]) -> None:
    columna = None
    for fila in raiz.iter(f"{NS}row"):
        celdas = {}
        for celda in fila.findall(f"{NS}c"):
            letras = re.match(r"[A-Z]+", celda.attrib.get("r", ""))
            if letras:
                celdas[_col_letters_to_index(letras[0])] = _valor_celda(celda, textos).strip()
        if columna is None:
            columna = next((i for i, v in celdas.items() if re.sub(r"[^A-Z]", "", v.upper()) in DOCUMENTO), None)
            continue
        documento = re.sub(r"\.0+$", "", celdas.get(columna, "")).lstrip("0")
        if not re.fullmatch(r"\d{6,9}", documento):
            continue
        for valor in celdas.values():
            cbu = re.search(r"(?<!\d)\d{22}(?!\d)", valor)
            if cbu:
                documentos[cbu[0]].add(documento)
