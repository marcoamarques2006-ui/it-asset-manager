"""
Testes da telemetria: /metrics expõe os golden signals que o dashboard do
Grafana consulta, e os logs saem em JSON com rota, status e latência.
"""
import json
import logging

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app


def _valor(metrics: str, prefixo: str) -> float:
    for linha in metrics.splitlines():
        if linha.startswith(prefixo):
            return float(linha.rsplit(" ", 1)[1])
    return 0.0


def test_metrics_expoe_golden_signals(client):
    client.get("/health")
    body = client.get("/metrics").text

    assert "http_requests_total" in body
    assert "http_request_duration_seconds_bucket" in body
    assert "http_requests_in_progress" in body
    assert "app_info{" in body
    assert "app_database_up 1.0" in body


def test_metrics_usa_template_da_rota_e_conta_status(client):
    antes = _valor(
        client.get("/metrics").text,
        'http_requests_total{method="GET",route="/api/v1/devices/{device_id}",status="404"}',
    )
    client.get("/api/v1/devices/00000000-0000-0000-0000-000000000000")
    depois = _valor(
        client.get("/metrics").text,
        'http_requests_total{method="GET",route="/api/v1/devices/{device_id}",status="404"}',
    )
    assert depois == antes + 1


def test_metrics_nao_conta_o_proprio_scrape(client):
    body = client.get("/metrics").text
    client.get("/metrics")
    assert 'route="/metrics"' not in body


def test_erro_inesperado_vira_500_json_e_conta_como_erro(db_session):
    class SessaoQuebrada:
        def __getattr__(self, _):
            raise OperationalError("SELECT", {}, Exception("banco fora do ar"))

    app.dependency_overrides[get_db] = lambda: SessaoQuebrada()
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            resp = c.get("/api/v1/devices")
            body = c.get("/metrics").text
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 500
    assert resp.json() == {"detail": "erro interno"}
    assert _valor(body, 'http_requests_total{method="GET",route="/api/v1/devices",status="500"}') >= 1


def test_log_de_request_em_json(client, capsys):
    logging.getLogger("itam").handlers[0].stream = __import__("sys").stdout
    client.get("/health", headers={"x-request-id": "teste-123"})
    linhas = [json.loads(linha) for linha in capsys.readouterr().out.splitlines() if linha.startswith("{")]
    log = next(item for item in linhas if item.get("request_id") == "teste-123")

    assert log["route"] == "/health"
    assert log["status"] == 200
    assert log["duration_ms"] >= 0
    assert log["level"] == "info"
