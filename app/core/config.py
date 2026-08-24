from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "MINAT"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    APP_DESCRIPTION: str = "Motor Integrado de Negocios y Automatización Tributaria"
    APP_VERSION: str = "0.1.0"

    DATABASE_URL: str = "sqlite:///./data/minat.db"

    SUNAT_ENV: str = "beta"
    SUNAT_RUC: str = ""
    SUNAT_USER: str = ""
    SUNAT_PASSWORD: str = ""

    CERTIFICATE_PATH: str = ""
    CERTIFICATE_PASSWORD: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
