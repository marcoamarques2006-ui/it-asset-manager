"""
Telemetria da API: logs estruturados (JSON) e métricas Prometheus.

- Logs: uma linha JSON por request em stdout (método, rota, status,
  latência, request_id). O Promtail lê os logs dos containers e envia
  para o Loki; no Grafana dá pra filtrar por qualquer campo.
- Métricas: GET /metrics no formato Prometheus. Cobre os quatro "golden
  signals" usados no dashboard do Grafana:
    latência  -> http_request_duration_seconds (histograma)
    tráfego   -> http_requests_total
    erros     -> http_requests_total{status=~"5.."} / total
    saturação -> http_requests_in_progress + process_* (CPU, memória, fds)

A rota é registrada pelo template (/api/v1/devices/{device_id}), nunca
pelo path real, para não explodir a cardinalidade das séries.
"""
import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

# Rotas que não entram nas métricas de tráfego (o próprio scrape do
# Prometheus a cada 5s distorceria a taxa de requisições).
_IGNORADAS = {"/metrics"}

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total de requisições HTTP recebidas",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Latência das requisições HTTP em segundos",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
HTTP_IN_PROGRESS = Gauge(
    "http_requests_in_progress",
    "Requisições HTTP sendo processadas agora",
)
APP_INFO = Gauge(
    "app_info",
    "Versão e ambiente da API em execução (valor sempre 1)",
    ["version", "env"],
)
DATABASE_UP = Gauge(
    "app_database_up",
    "1 se o último /health alcançou o banco, 0 se não",
)

logger = logging.getLogger("itam")


class JsonFormatter(logging.Formatter):
    """Formata cada log como um objeto JSON de uma linha."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        payload.update(getattr(record, "extra_fields", {}))
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
    # O access log do uvicorn duplicaria o nosso (que já tem latência e rota).
    logging.getLogger("uvicorn.access").disabled = True


def _route_template(request: Request) -> str:
    """
    /api/v1/devices/3f2a... -> /api/v1/devices/{device_id}. Reconstrói o
    template trocando cada segmento que é um path param pelo nome dele
    (funciona com routers incluídos com prefixo, em qualquer versão do
    FastAPI). Sem rota casada (404 de URL inexistente) -> "unmatched".
    """
    if request.scope.get("route") is None:
        return "unmatched"
    valores = {str(v): k for k, v in request.scope.get("path_params", {}).items()}
    segmentos = request.scope.get("path", "").split("/")
    return "/".join(f"{{{valores[s]}}}" if s in valores else s for s in segmentos)


def setup_observability(app: FastAPI, version: str, env: str) -> None:
    configure_logging()
    APP_INFO.labels(version=version, env=env).set(1)

    @app.middleware("http")
    async def telemetry(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        inicio = time.perf_counter()
        status = 500
        HTTP_IN_PROGRESS.inc()
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = request_id
            return response
        finally:
            HTTP_IN_PROGRESS.dec()
            duracao = time.perf_counter() - inicio
            route = _route_template(request)
            if route not in _IGNORADAS:
                HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
                HTTP_LATENCY.labels(request.method, route).observe(duracao)
                nivel = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
                logger.log(
                    nivel,
                    f"{request.method} {request.url.path} {status}",
                    extra={
                        "extra_fields": {
                            "request_id": request_id,
                            "method": request.method,
                            "path": request.url.path,
                            "route": route,
                            "status": status,
                            "duration_ms": round(duracao * 1000, 2),
                            "client": request.client.host if request.client else None,
                            "version": version,
                        }
                    },
                )

    @app.exception_handler(Exception)
    async def erro_inesperado(request: Request, exc: Exception):
        # Ex.: banco fora do ar no meio de um CRUD. Loga o stack trace e
        # devolve 500 em JSON (o middleware acima conta como erro).
        logger.error(
            "erro não tratado",
            exc_info=exc,
            extra={"extra_fields": {"path": request.url.path, "error": type(exc).__name__}},
        )
        return JSONResponse(status_code=500, content={"detail": "erro interno"})

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
