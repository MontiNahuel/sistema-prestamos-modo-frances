"""Sistemas con los que se intercambian pases. La dirección y el secreto salen de la configuración."""

from dataclasses import dataclass, field
import logging
from typing import List, Optional
from urllib.parse import urlsplit

from app.core.config import settings

logger = logging.getLogger(__name__)

LARGO_MINIMO_SECRETO = 32


@dataclass(frozen=True)
class SistemaSso:
    clave: str
    nombre: str
    url: str
    secreto: str = field(repr=False)

    @property
    def habilitado(self) -> bool:
        return _direccion_valida(self.url) and len(self.secreto) >= LARGO_MINIMO_SECRETO


def _direccion_valida(direccion: str) -> bool:
    """Exige HTTPS, salvo en la propia máquina para desarrollo."""
    try:
        url = urlsplit(direccion)
        local = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")
    except ValueError:
        return False
    if url.username or url.password or url.path or url.query or url.fragment:
        return False
    return bool(url.hostname) and (url.scheme == "https" or local)


def _todos() -> List[SistemaSso]:
    return [
        SistemaSso(
            clave="ticketera",
            nombre="Ticketera",
            url=settings.SSO_TICKETERA_URL.strip().rstrip("/"),
            secreto=settings.SSO_TICKETERA_SECRET.strip(),
        ),
    ]


def sistemas_habilitados() -> List[SistemaSso]:
    return [sistema for sistema in _todos() if sistema.habilitado]


def buscar_sistema(clave: str) -> Optional[SistemaSso]:
    return next((sistema for sistema in sistemas_habilitados() if sistema.clave == clave), None)


def avisar_configuracion_incompleta() -> None:
    """Deja constancia al arrancar si un sistema quedó a medio configurar, porque su acceso no se muestra."""
    for sistema in _todos():
        if (sistema.url or sistema.secreto) and not sistema.habilitado:
            logger.warning(
                "[SSO] '%s' está incompleto: necesita una dirección https sin ruta y un secreto de %s "
                "caracteres o más. El salto queda deshabilitado.",
                sistema.clave,
                LARGO_MINIMO_SECRETO,
            )
