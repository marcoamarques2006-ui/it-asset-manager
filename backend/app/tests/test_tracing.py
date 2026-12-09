"""Testes da integração OpenTelemetry -> Elastic (sem rede)."""
from fastapi import FastAPI

from app.core.tracing import parse_headers, setup_opentelemetry


def test_parse_headers_preserva_igual_no_valor():
    assert parse_headers("Authorization=ApiKey abc==,x-env=hml") == {
        "Authorization": "ApiKey abc==",
        "x-env": "hml",
    }


def test_parse_headers_decodifica_url_encoding():
    assert parse_headers("Authorization=Bearer%20tok") == {"Authorization": "Bearer tok"}


def test_parse_headers_vazio():
    assert parse_headers("") == {}


def test_sem_endpoint_fica_desligado():
    ligou = setup_opentelemetry(
        FastAPI(), endpoint="", headers="", service_name="t", version="0", env="test"
    )
    assert ligou is False
