"""
Telemetria OpenTelemetry enviada ao Elastic via OTLP/HTTP.

Complementa (não substitui) o Prometheus/Loki/Grafana de observability.py:
  traces   -> uma span por request (FastAPIInstrumentor) + spans filhos
  métricas -> duração e contagem de requests (instrumentação HTTP)
  logs     -> os mesmos logs JSON do logger "itam", com trace_id/span_id,
              para correlacionar log e trace no Kibana (Observability)

Só liga se OTEL_EXPORTER_OTLP_ENDPOINT estiver definido; sem ele esta
função não faz nada. Endpoint e credenciais vêm de variáveis de ambiente
(.env em dev, secrets do GitHub em homologação/produção) — nada no código.
"""
import logging
from urllib.parse import unquote

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

# O scrape do Prometheus e o healthcheck do Docker não devem virar traces.
_URLS_IGNORADAS = "metrics,health"


def parse_headers(raw: str) -> dict[str, str]:
    """'Authorization=ApiKey abc==,x=y' -> {'Authorization': 'ApiKey abc==', 'x': 'y'}."""
    headers: dict[str, str] = {}
    for par in raw.split(","):
        chave, sep, valor = par.partition("=")
        if sep and chave.strip():
            headers[chave.strip()] = unquote(valor.strip())
    return headers


def setup_opentelemetry(
    app: FastAPI,
    *,
    endpoint: str,
    headers: str,
    service_name: str,
    version: str,
    env: str,
) -> bool:
    """Liga o envio ao Elastic. Retorna True se ligou, False se está desligado."""
    if not endpoint:
        return False

    base = endpoint.rstrip("/")
    auth = parse_headers(headers)
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.version": version,
            "deployment.environment.name": env,
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces", headers=auth))
    )
    trace.set_tracer_provider(tracer_provider)

    metrics.set_meter_provider(
        MeterProvider(
            resource=resource,
            metric_readers=[
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(endpoint=f"{base}/v1/metrics", headers=auth),
                    export_interval_millis=15_000,
                )
            ],
        )
    )

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{base}/v1/logs", headers=auth))
    )
    set_logger_provider(logger_provider)
    logging.getLogger("itam").addHandler(
        LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
    )

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=tracer_provider,
        meter_provider=metrics.get_meter_provider(),
        excluded_urls=_URLS_IGNORADAS,
    )
    logging.getLogger("itam").info(
        "OpenTelemetry ligado",
        extra={"extra_fields": {"otlp_endpoint_host": base.split("//")[-1].split("/")[0]}},
    )
    return True
