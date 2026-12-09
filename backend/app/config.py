"""
Configuração central da aplicação.

Único ponto de leitura de variáveis de ambiente — nenhum outro módulo
deve chamar os.environ diretamente. Isso mantém o acoplamento com o
ambiente de execução concentrado em um único lugar.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_debug: bool = True
    secret_key: str = "change-me"
    # Versão SemVer da imagem; vem do build (ARG APP_VERSION no Dockerfile).
    app_version: str = "dev"

    database_url: str

    # OpenTelemetry -> Elastic. Desligado por padrão: só liga quando o
    # endpoint é informado (CI e testes rodam sem enviar nada).
    otel_exporter_otlp_endpoint: str = ""
    # Formato "chave=valor,chave2=valor2". Contém credencial: vem de
    # secret/.env, nunca do código. Ex.: Authorization=ApiKey xxxx
    otel_exporter_otlp_headers: str = ""
    otel_service_name: str = "itam-api"


@lru_cache
def get_settings() -> Settings:
    """Cacheado: evita reler/reparsear variáveis de ambiente a cada request."""
    return Settings()
