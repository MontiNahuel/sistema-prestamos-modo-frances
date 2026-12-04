from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

ModoBusquedaAmsesa = Literal["documento_nro", "idsocio"]


class ParsearExcelAmsesaResponse(BaseModel):
    archivo: str
    modo: ModoBusquedaAmsesa
    columna_requerida: str
    total_filas_validas: int
    valores_unicos: List[str] = Field(default_factory=list)
    duplicados_en_archivo: int = 0
    filas_invalidas: List[str] = Field(default_factory=list)


class AmsesaBuscarPersonasRequest(BaseModel):
    modo: ModoBusquedaAmsesa = "documento_nro"
    valores: List[str] = Field(..., min_length=1)

    @field_validator("valores")
    @classmethod
    def limpiar_valores(cls, vals: List[str]) -> List[str]:
        limpios: List[str] = []
        vistos: set[str] = set()
        for v in vals:
            s = str(v).strip()
            if s and s not in vistos:
                vistos.add(s)
                limpios.append(s)
        if not limpios:
            raise ValueError("Debe enviar al menos un valor válido para buscar.")
        return limpios


class AmsesaPersonaItem(BaseModel):
    valor_buscado: str
    id_persona: int
    idsocio: Optional[int] = None
    documento_nro: Optional[str] = None
    cuil: Optional[str] = None
    apellido: Optional[str] = None
    nombre: Optional[str] = None
    fechanacimiento: Optional[str] = None
    fechaalta: Optional[str] = None
    fechabaja: Optional[str] = None
    idestadopersona: Optional[int] = None
    mail: Optional[str] = None
    telefono_nro: Optional[str] = None


class AmsesaNoEncontradoItem(BaseModel):
    valor_buscado: str
    motivo: str


class AmsesaResumen(BaseModel):
    total_buscados: int
    normales_filas: int
    repetidos_filas: int
    repetidos_claves: int
    no_encontrados: int


class AmsesaBuscarPersonasResponse(BaseModel):
    modo: ModoBusquedaAmsesa
    resumen: AmsesaResumen
    normales: List[AmsesaPersonaItem] = Field(default_factory=list)
    repetidos: List[AmsesaPersonaItem] = Field(default_factory=list)
    no_encontrados: List[AmsesaNoEncontradoItem] = Field(default_factory=list)
