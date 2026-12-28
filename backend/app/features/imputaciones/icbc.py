"""Lectura y separación por lista del archivo de rendición de débito directo de ICBC.

Diseño A.2 del instructivo de ICBC: líneas de 200 caracteres con una cabecera, un
registro por débito y un pie con la cantidad y la suma de los importes.
"""

from dataclasses import dataclass, field, replace
import hashlib
import re

LARGO = 200
MAX_BYTES = 20 * 1024 * 1024
CODIGO_DEBITO = "3700"
# Código propio, no del banco: el débito se envió y el banco no lo respondió.
NO_PROCESADO = "NP"

MOTIVOS = {
    "OK": "Cobrado",
    "R02": "Cuenta cerrada o suspendida",
    "R03": "Cuenta inexistente",
    "R04": "Número de cuenta inválido",
    "R08": "Orden de no pagar",
    "R10": "Falta de fondos",
    "R13": "Sucursal, entidad o destino inexistente",
    "R14": "Identificador del cliente en la empresa erróneo",
    "R15": "Baja de servicio",
    "R17": "Error de formato",
    "R18": "Fecha de compensación errónea",
    "R19": "Importe erróneo",
    "R20": "Moneda distinta a la cuenta débito",
    "R23": "Sucursal no habilitada",
    "R24": "Transacción duplicada",
    "R28": "Rechazo primer vencimiento",
    "R29": "Reversión ya efectuada",
    "R34": "Cliente no adherido",
    "R75": "Fecha inválida",
    "R86": "Identificador de la empresa erróneo",
    "R94": "Día no laborable",
    NO_PROCESADO: "No procesado: el banco no lo respondió",
}


class ArchivoInvalido(ValueError):
    """El archivo no es una rendición de ICBC completa y legible."""


@dataclass(frozen=True)
class Registro:
    linea: str
    lista: int
    referencia: str
    id_persona: int
    cbu: str
    importe_centavos: int
    resultado: str
    vencimiento: str
    reversion: bool

    def con_lista(self, lista: int) -> "Registro":
        """Devuelve el mismo renglón con otro número de lista; nada más cambia."""
        referencia = f"{lista:06d}{self.referencia[6:]}"
        return replace(self, lista=lista, referencia=referencia,
                       linea=self.linea[:71] + referencia.ljust(15) + self.linea[86:])


@dataclass
class ListaRecibida:
    numero: int
    cabecera: str
    registros: list[Registro] = field(default_factory=list)

    def contenido(self) -> bytes:
        """Arma el archivo de esta lista: mismos registros y un pie recalculado."""
        total = sum(r.importe_centavos for r in self.registros)
        pie = f"9{len(self.registros):08d}{total:014d}".ljust(LARGO)
        lineas = [self.cabecera, *(r.linea for r in self.registros), pie]
        return ("\n".join(lineas) + "\n").encode("latin-1")

    def huella(self) -> str:
        """Identifica el contenido exacto que se descarga o se imputa."""
        return hashlib.sha256(self.contenido()).hexdigest()

    @property
    def cuit(self) -> str:
        """CUIT con el que se presentó; vacío si la cabecera no lo trae."""
        cuit = self.cabecera[2:13]
        return cuit if cuit.isascii() and cuit.isdigit() and len(cuit) == 11 else ""

    @property
    def nombre(self) -> str:
        return f"RESPUESTA_{self.numero}.txt"


def _digito(cifras: str, pesos: str) -> int:
    return -sum(int(c) * int(p) for c, p in zip(cifras, pesos)) % 10


def cbu_valido(cbu: str) -> bool:
    """Controla los dos dígitos verificadores del CBU."""
    return (re.fullmatch(r"[0-9]{22}", cbu) is not None
            and _digito(cbu[:7], "7139713") == int(cbu[7])
            and _digito(cbu[8:21], "3971397139713") == int(cbu[21]))


def no_procesado(modelo: Registro, *, referencia: str, id_persona: int, cbu: str, importe_centavos: int) -> Registro:
    """Arma el renglón de un débito que el banco no respondió, con las fechas de otro de su lista.

    `separar` no acepta este código: un archivo completado no se puede volver a cargar como si
    fuera del banco.
    """
    cbu = cbu[:22]
    linea = (f"{modelo.linea[:35]}{CODIGO_DEBITO}{cbu:<22}{importe_centavos:010d}{referencia:<15}{id_persona:<22}"
             f"{NO_PROCESADO:<3}{'0' * 22:<38}SIN RESPUESTA DEL BANCO - SISTEMA FRANCES").ljust(LARGO)
    return Registro(linea=linea, lista=int(referencia[:6]), referencia=referencia, id_persona=id_persona, cbu=cbu,
                    importe_centavos=importe_centavos, resultado=NO_PROCESADO, vencimiento=modelo.vencimiento,
                    reversion=False)


def _leer_registro(linea: str, numero: int) -> Registro:
    """Interpreta un débito y rechaza los que no se pueden leer sin adivinar."""
    referencia = linea[71:86].strip()
    persona = linea[86:108].strip()
    cbu = linea[39:61].strip()
    importe = linea[61:71]
    resultado = linea[108:111].strip()
    # Campo por campo: una línea corrida no debe terminar imputada a otra persona.
    if not (linea[0] == "2" and re.fullmatch(r"[0-9]{6}-[0-9]{6}", referencia)
            and re.fullmatch(r"[0-9]{1,10}", persona) and re.fullmatch(r"[0-9]{10}", importe)):
        raise ArchivoInvalido(f"La línea {numero} no tiene el formato de respuesta de ICBC.")
    if resultado != "OK" and not re.fullmatch(r"R[0-9]{2}", resultado):
        raise ArchivoInvalido(f"La línea {numero} no informa un resultado conocido.")
    return Registro(
        linea=linea, lista=int(referencia[:6]), referencia=referencia, id_persona=int(persona),
        cbu=cbu, importe_centavos=int(importe), resultado=resultado, vencimiento=linea[11:19],
        reversion=linea[35:39] != CODIGO_DEBITO or bool(linea[141:149].strip(" 0")),
    )


def separar(contenido: bytes) -> list[ListaRecibida]:
    """Valida la rendición completa y agrupa sus registros por número de lista."""
    lineas = [linea.rstrip("\r") for linea in contenido.decode("latin-1").split("\n")]
    while lineas and not lineas[-1].strip():
        lineas.pop()
    if len(lineas) < 3:
        raise ArchivoInvalido("El archivo está vacío o no es una respuesta de ICBC.")
    if any(len(linea) > LARGO for linea in lineas):
        raise ArchivoInvalido("El archivo no tiene el formato de respuesta de ICBC (líneas de 200 caracteres).")
    lineas = [linea.ljust(LARGO) for linea in lineas]
    cabecera, pie = lineas[0], lineas[-1]
    if not re.fullmatch(r"1[0-9]{12} *", cabecera):
        raise ArchivoInvalido("El archivo no empieza con la cabecera de respuesta de ICBC.")
    if not re.fullmatch(r"9[0-9]{22} *", pie):
        raise ArchivoInvalido("El archivo no termina con el pie de ICBC: puede estar cortado.")

    registros = [_leer_registro(linea, n) for n, linea in enumerate(lineas[1:-1], start=2)]
    total = sum(r.importe_centavos for r in registros)
    if int(pie[1:9]) != len(registros) or int(pie[9:23]) != total:
        raise ArchivoInvalido("La cantidad o el importe total no coincide con el pie: el archivo puede estar cortado.")

    listas: dict[int, ListaRecibida] = {}
    for registro in registros:
        listas.setdefault(registro.lista, ListaRecibida(registro.lista, cabecera)).registros.append(registro)
    return [listas[numero] for numero in sorted(listas)]
