import os
import sys
from logging.config import fileConfig

# Agregar directorio backend al path para resolver app.*
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import engine_from_config, pool
from alembic import context

from app.core.config import settings
from app.core.database import Base
# Importar modelos para que Base.metadata contenga todas las tablas
import app.features.socios.model
import app.features.prestamos.model
import app.features.cuotas_sociales.model
import app.features.cuotas_sociales.proyeccion_model
import app.features.motores.model
import app.features.lineas.model
import app.features.auditoria.model
import app.features.presentaciones_bapro.model
import app.features.presentaciones_bna.model
import app.features.empresas.model
import app.features.imputaciones.model
import app.features.respuestas_bancarias.model
import app.features.reportes_extra.catalinas_imputaciones_model
import app.features.reportes_extra.catalinas_rendiciones_model

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging without silencing uvicorn/FastAPI loggers.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_url():
    return settings.DATABASE_URL


def run_migrations_offline() -> None:
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
