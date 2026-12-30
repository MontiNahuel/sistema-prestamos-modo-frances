from pydantic import BaseModel, Field


class SistemaResponse(BaseModel):
    clave: str
    nombre: str


class SaltoResponse(BaseModel):
    url: str


class CanjeRequest(BaseModel):
    ticket: str = Field(..., min_length=20, max_length=200)
    sistema: str = Field(..., max_length=60, description="Clave del sistema que canjea el pase")


class CanjeResponse(BaseModel):
    usuario: str
    token_central: str


class IngresoRequest(BaseModel):
    ticket: str = Field(..., min_length=20, max_length=200)
    origen: str = Field(..., max_length=60, description="Clave del sistema que emitió el pase")


class IngresoResponse(BaseModel):
    token: str
