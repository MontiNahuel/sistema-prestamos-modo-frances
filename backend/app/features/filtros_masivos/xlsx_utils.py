import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Iterable, List, Optional, Tuple
import xlsxwriter

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_COL_REF_RE = re.compile(r"^([A-Za-z]+)")


def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _leer_shared_strings(zf: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    valores: List[str] = []
    for si in root.findall(f"{{{_NS_MAIN}}}si"):
        partes = [t.text or "" for t in si.iter(f"{{{_NS_MAIN}}}t")]
        valores.append("".join(partes))
    return valores


def _valor_celda(cell: ET.Element, shared_strings: List[str]) -> str:
    cell_type = cell.attrib.get("t", "")
    if cell_type == "inlineStr":
        return "".join(t.text or "" for t in cell.iter(f"{{{_NS_MAIN}}}t")).strip()
    v_elem = cell.find(f"{{{_NS_MAIN}}}v")
    if v_elem is None or v_elem.text is None:
        return ""
    raw = v_elem.text.strip()
    if cell_type == "s":
        idx = int(raw)
        return shared_strings[idx].strip() if 0 <= idx < len(shared_strings) else ""
    return raw


def _parsear_entero_positivo(valor: str) -> Optional[int]:
    texto = valor.strip()
    if not texto:
        return None
    if re.fullmatch(r"\d+", texto):
        n = int(texto)
        return n if n > 0 else None
    # Excel a veces serializa enteros como "12345.0"
    if re.fullmatch(r"\d+\.0+", texto):
        n = int(texto.split(".", 1)[0])
        return n if n > 0 else None
    return None


def _leer_filas_xlsx(contenido: bytes) -> List[dict[int, str]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(contenido))
    except zipfile.BadZipFile as exc:
        raise ValueError("El archivo no es un Excel (.xlsx) válido.") from exc

    with zf:
        hojas = sorted(
            n for n in zf.namelist()
            if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        if not hojas:
            raise ValueError("El archivo Excel no contiene hojas de cálculo.")
        shared_strings = _leer_shared_strings(zf)
        sheet_root = ET.fromstring(zf.read(hojas[0]))

    filas: List[dict[int, str]] = []
    sheet_data = sheet_root.find(f"{{{_NS_MAIN}}}sheetData")
    if sheet_data is None:
        return filas

    for row in sheet_data.findall(f"{{{_NS_MAIN}}}row"):
        celdas: dict[int, str] = {}
        fallback_col = 0
        for cell in row.findall(f"{{{_NS_MAIN}}}c"):
            ref = cell.attrib.get("r", "")
            m = _COL_REF_RE.match(ref)
            col_idx = _col_letters_to_index(m.group(1)) if m else fallback_col
            fallback_col = col_idx + 1
            celdas[col_idx] = _valor_celda(cell, shared_strings)
        if any(v for v in celdas.values()):
            filas.append(celdas)
    return filas


def _leer_filas_csv(contenido: bytes) -> List[dict[int, str]]:
    texto = contenido.decode("utf-8-sig", errors="replace")
    muestra = texto[:2048]
    delimitador = ";" if muestra.count(";") > muestra.count(",") else ","
    reader = csv.reader(io.StringIO(texto), delimiter=delimitador)
    filas: List[dict[int, str]] = []
    for row in reader:
        celdas = {idx: val.strip() for idx, val in enumerate(row)}
        if any(celdas.values()):
            filas.append(celdas)
    return filas


def extraer_columna_de_archivo(
    contenido: bytes,
    nombre_archivo: str,
    columna_esperada: str,
) -> List[Tuple[int, str]]:
    """
    Extrae pares (nro_fila, valor_str) buscando exactamente `columna_esperada`
    en la primera fila de un .xlsx o .csv.
    """
    es_csv = nombre_archivo.lower().endswith(".csv")
    filas = _leer_filas_csv(contenido) if es_csv else _leer_filas_xlsx(contenido)
    if not filas:
        raise ValueError("El archivo está vacío.")

    objetivo = re.sub(r"\s+", "", columna_esperada).lower()
    encabezados = filas[0]
    col_idx: Optional[int] = None
    for idx, nombre in encabezados.items():
        if re.sub(r"\s+", "", nombre).lower() == objetivo:
            col_idx = idx
            break

    if col_idx is None:
        raise ValueError(
            f"No se encontró la columna '{columna_esperada}' en la primera fila del archivo."
        )

    resultado: List[Tuple[int, str]] = []
    for num_fila, celdas in enumerate(filas[1:], start=2):
        raw = celdas.get(col_idx, "").strip()
        if raw:
            resultado.append((num_fila, raw))
    return resultado


def extraer_id_personas_de_archivo(
    contenido: bytes,
    nombre_archivo: str = "archivo.xlsx",
) -> Tuple[List[int], int, List[str]]:
    """
    Extrae IdPersona de un .xlsx o .csv buscando la columna 'IdPersona' en la primera fila.
    Retorna: (ids_unicos_en_orden, cantidad_duplicados, errores_de_filas).
    """
    pares = extraer_columna_de_archivo(contenido, nombre_archivo, "IdPersona")

    vistos: set[int] = set()
    unicos: List[int] = []
    duplicados = 0
    invalidas: List[str] = []

    for num_fila, raw in pares:
        parsed = _parsear_entero_positivo(raw)
        if parsed is None:
            if len(invalidas) < 25:
                invalidas.append(f"Fila {num_fila}: '{raw}'")
            continue
        if parsed in vistos:
            duplicados += 1
        else:
            vistos.add(parsed)
            unicos.append(parsed)

    return unicos, duplicados, invalidas


def generar_xlsx_id_personas(id_personas: Iterable[int]) -> bytes:
    """Genera un .xlsx en memoria con columna 'IdPersona' en A1 listo para el monolito."""
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    worksheet = workbook.add_worksheet("FiltroMasivo")
    worksheet.write(0, 0, "IdPersona")
    for fila, id_persona in enumerate(id_personas, start=1):
        worksheet.write_number(fila, 0, int(id_persona))
    workbook.close()
    return buffer.getvalue()
