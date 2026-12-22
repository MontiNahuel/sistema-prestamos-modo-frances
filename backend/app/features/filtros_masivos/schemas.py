from datetime import date
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

BancoFiltroMasivo = Literal["ICBC", "BAPRO", "BNA", "COMERCIO"]
OrigenBaseLista = Literal["ACTUAL", "VERSION"]
FuenteBusquedaAltas = Literal["COOPYA_PERSONA", "ORACLE_PRESTAMO"]
CampoFechaOracle = Literal["VENCIMIENTO_CUOTA", "FECHA_ALTA"]


class PersonaListaItem(BaseModel):
    id_persona: int
    fecha: Optional[str] = None
    apellido: Optional[str] = None
    nombre: Optional[str] = None
    numero_doc: Optional[str] = None
    estado: str = "ACTIVA"


class ResumenListaActual(BaseModel):
    id_version: Optional[int] = None
    descripcion: Optional[str] = None
    origen: Optional[str] = None
    origen_usuario: Optional[str] = None
    origen_banco: Optional[str] = None
    total: int = 0
    activas: int = 0
    inactivas: int = 0
    inexistentes: int = 0
    fecha_carga: Optional[str] = None


class ListaActualResponse(BaseModel):
    banco: BancoFiltroMasivo
    resumen: ResumenListaActual
    personas: List[PersonaListaItem] = Field(default_factory=list)


class UsuarioListaGuardada(BaseModel):
    id: int
    usuario: str


class ListaGuardadaItem(BaseModel):
    id: int
    usuario_id: int
    usuario: str
    banco: str
    fecha: Optional[str] = None
    descripcion: Optional[str] = None
    cantidad: int = 0
    origen: Optional[str] = None
    es_vigente: bool = False
    es_propia: bool = False
    origen_usuario: Optional[str] = None
    origen_banco: Optional[str] = None


class BuscarListasResponse(BaseModel):
    listas: List[ListaGuardadaItem] = Field(default_factory=list)
    total: int = 0
    pagina: int = 1
    por_pagina: int = 10


class VersionPersonasResponse(BaseModel):
    id_version: int
    total: int
    activas: int = 0
    inactivas: int = 0
    id_personas: List[int] = Field(default_factory=list)
    personas: List[PersonaListaItem] = Field(default_factory=list)


class ParsearExcelResponse(BaseModel):
    archivo: str
    total_filas_validas: int
    id_personas_unicos: List[int] = Field(default_factory=list)
    duplicados_en_archivo: int = 0
    filas_invalidas: List[str] = Field(default_factory=list)


class AgregarRegistrosRequest(BaseModel):
    banco_destino: BancoFiltroMasivo
    origen_base: OrigenBaseLista = "ACTUAL"
    id_version_base: Optional[int] = Field(default=None, gt=0)
    id_personas_agregar: List[int] = Field(..., min_length=1)
    descripcion: Optional[str] = Field(default=None, max_length=200)

    @field_validator("id_personas_agregar")
    @classmethod
    def validar_ids_positivos(cls, valores: List[int]) -> List[int]:
        invalidos = [v for v in valores if not isinstance(v, int) or v <= 0]
        if invalidos:
            raise ValueError("Todos los IdPersona deben ser enteros positivos.")
        return valores

    @model_validator(mode="after")
    def validar_origen_base(self) -> "AgregarRegistrosRequest":
        if self.origen_base == "VERSION" and self.id_version_base is None:
            raise ValueError("Debe indicar id_version_base cuando origen_base es VERSION.")
        return self


class AgregarRegistrosResponse(BaseModel):
    ok: bool
    mensaje: str
    banco_destino: BancoFiltroMasivo
    origen_base: OrigenBaseLista
    id_version_base: Optional[int] = None
    total_base: int
    total_recibidos: int
    duplicados_en_entrada: int
    ya_existentes_en_base: int
    nuevos_agregados: int
    total_final_subido: int
    id_version_nueva: Optional[int] = None
    activos: Optional[int] = None
    inactivos: Optional[int] = None
    id_personas_invalidos: List[int] = Field(default_factory=list)


class TipoOrganismoItem(BaseModel):
    id: int
    nombre: str
    activo: bool = True


class PersonaFechaAltaItem(BaseModel):
    id_persona: int
    apellido: Optional[str] = None
    nombre: Optional[str] = None
    numero_doc: Optional[str] = None
    estado: str
    fecha_alta: Optional[str] = None
    tipo_id: Optional[int] = None
    tipo_nombre: Optional[str] = None


class BuscarPorFechaAltaRequest(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    tipo_ids: List[int] = Field(default_factory=list)
    fuente: FuenteBusquedaAltas = "COOPYA_PERSONA"
    campo_fecha_oracle: CampoFechaOracle = "VENCIMIENTO_CUOTA"
    numero_cuota: Optional[int] = Field(default=None, ge=1, le=360)
    solo_cuotas_activas: bool = True

    @field_validator("tipo_ids")
    @classmethod
    def validar_tipo_ids(cls, valores: List[int]) -> List[int]:
        if any(not isinstance(v, int) or v <= 0 for v in valores):
            raise ValueError("Todos los tipo_ids deben ser enteros positivos.")
        return list(dict.fromkeys(valores))

    @model_validator(mode="after")
    def validar_rango_fechas(self) -> "BuscarPorFechaAltaRequest":
        if self.fecha_desde > self.fecha_hasta:
            raise ValueError("La fecha de alta desde no puede ser posterior a la fecha hasta.")
        return self


class BuscarPorFechaAltaResponse(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    tipo_ids: List[int] = Field(default_factory=list)
    fuente: FuenteBusquedaAltas = "COOPYA_PERSONA"
    campo_fecha_oracle: CampoFechaOracle = "VENCIMIENTO_CUOTA"
    numero_cuota: Optional[int] = None
    total: int
    activas: int
    inactivas: int
    id_personas: List[int] = Field(default_factory=list)
    muestra: List[PersonaFechaAltaItem] = Field(default_factory=list)
    no_sincronizadas: int = 0
    id_personas_no_sincronizadas: List[int] = Field(default_factory=list)
    muestra_no_sincronizadas: List[PersonaFechaAltaItem] = Field(default_factory=list)


class ExportarAltasExcelRequest(BaseModel):
    id_personas: List[int] = Field(..., min_length=1, max_length=5000)

    @field_validator("id_personas")
    @classmethod
    def validar_id_personas(cls, valores: List[int]) -> List[int]:
        if any(not isinstance(v, int) or v <= 0 for v in valores):
            raise ValueError("Todos los IdPersona deben ser enteros positivos.")
        return list(dict.fromkeys(valores))

