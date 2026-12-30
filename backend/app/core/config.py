from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Microservicio Préstamos (Sistema Francés)"
    API_V1_STR: str = "/api/v1"
    HOST: str = "0.0.0.0"
    PORT: int = 8001
    SSO_SECRET: str = ""
    MASIVOS_BASE_URL: str = ""
    SSO_ISSUER: str = ""

    # Salto a la Ticketera. Vacío = deshabilitado. El secreto es propio: no reutilizar SSO_SECRET.
    SSO_TICKETERA_URL: str = ""
    SSO_TICKETERA_SECRET: str = ""
    
    # Integración con Monolito (CoopYa)
    COOPYA_BASE_URL: str = "https://app.coopya.com.ar"
    COOPYA_DEFAULT_TOKEN: str = ""
    COOPYA_DB_SERVER: str = "10.16.1.13"
    COOPYA_DB_NAME: str = "CoopYaProd"
    COOPYA_DB_USER: str = "CoopYaProd"
    COOPYA_DB_DOMAIN: str = ""
    COOPYA_DB_PASSWORD: str = "Yacoop*2025;"
    COOPYA_DB_ENABLED: bool = True
    # Integración bancaria aún pendiente de homologación SQL/CoopYa V2.
    # Habilitar únicamente en un entorno aislado de pruebas.
    RESPUESTAS_BANCARIAS_CONFIRMACION_ENABLED: bool = True

    # Integración con Base Legacy Oracle (Modo Thick) - Configurable por variables de entorno
    ORACLE_ENABLED: bool = False
    ORACLE_USER: str = ""
    ORACLE_PASSWORD: str = ""
    ORACLE_HOST: str = "127.0.0.1"
    ORACLE_PORT: int = 1521
    ORACLE_SERVICE: str = "orcl"
    ORACLE_DSN: Optional[str] = None
    ORACLE_CLIENT_LIB_DIR: Optional[str] = None
    ORACLE_TABLA_PERSONAS: str = "PRESTAPROD.PERSONA"

    # Conexión a la base de datos SQL Server
    DATABASE_URL: str = (
        "mssql+pyodbc://@(localdb)\\MSSQLLocalDB/PrestamosDB?"
        "driver=ODBC+Driver+17+for+SQL+Server&trusted_connection=yes"
    )

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")


settings = Settings()
