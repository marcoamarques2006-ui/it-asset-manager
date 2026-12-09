.PHONY: up down logs test migrate revision shell obs obs-down trafego falha-banco recupera-banco demo demo-down seguranca

OBS = docker compose -f docker-compose.yml -f docker-compose.observability.yml
# Imagem versionada do GHCR + observabilidade (o mesmo artefato que o CD implanta).
IMAGE ?= ghcr.io/marcoamarques2006-ui/it-asset-manager-api
VERSAO ?= latest
DEMO = docker compose -p itam-demo --project-directory . --env-file .env \
	-f deploy/docker-compose.yml -f docker-compose.observability.yml

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f api

test:
	docker compose exec api pytest -v

migrate:
	docker compose exec api alembic upgrade head

# uso: make revision msg="cria tabela devices"
revision:
	docker compose exec api alembic revision --autogenerate -m "$(msg)"

shell:
	docker compose exec api bash

# --- Observabilidade -------------------------------------------------------
# Dev (código local, hot reload) + Prometheus/Loki/Alloy/Grafana.
# Grafana em http://localhost:3001
obs:
	$(OBS) up -d --build db migrate api prometheus loki alloy grafana

obs-down:
	$(OBS) down

# uso: make trafego [DURACAO=120] [RPS=5]
trafego:
	bash scripts/gerar-trafego.sh $(or $(DURACAO),120) $(or $(RPS),5)

# Derruba o banco: os CRUDs passam a responder 500 e o /health 503
# (taxa de erros sobe no dashboard). recupera-banco volta ao normal.
falha-banco:
	docker compose stop db

recupera-banco:
	docker compose start db

# --- Demo com a imagem publicada pelo pipeline ------------------------------
# uso: make demo [VERSAO=0.2.0]   (default: latest)
# Precisa de POSTGRES_PASSWORD, SECRET_KEY e GRAFANA_ADMIN_PASSWORD no .env.
demo:
	IMAGE=$(IMAGE) APP_VERSION=$(VERSAO) AMBIENTE=demo $(DEMO) pull api migrate
	IMAGE=$(IMAGE) APP_VERSION=$(VERSAO) AMBIENTE=demo $(DEMO) up -d
	@echo "API: http://localhost:8000  |  Grafana: http://localhost:3001"

demo-down:
	IMAGE=$(IMAGE) APP_VERSION=x AMBIENTE=demo $(DEMO) down -v

# --- Segurança local (mesmas ferramentas do CI) ------------------------------
seguranca:
	pip install -q bandit==1.9.4 pip-audit==2.10.1
	bandit -r backend/app -x backend/app/tests -ll
	pip-audit -r backend/requirements.txt
	docker run --rm -v "$$PWD:/src" -w /src aquasec/trivy:0.65.0 fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL .
