# IT Asset Manager

[![CI](https://github.com/marcoamarques2006-ui/it-asset-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/marcoamarques2006-ui/it-asset-manager/actions/workflows/ci.yml)
[![Deploy](https://github.com/marcoamarques2006-ui/it-asset-manager/actions/workflows/deploy.yml/badge.svg)](https://github.com/marcoamarques2006-ui/it-asset-manager/actions/workflows/deploy.yml)

Sistema de gerenciamento de ativos de TI (inventário de equipamentos e
softwares), construído com práticas de **DevSecOps**: todo commit passa
por testes e por análise de segurança automatizada antes de virar uma
imagem versionada, e a aplicação em execução é observável por métricas,
logs e um dashboard no Grafana.

Produção do frontend: **https://it-asset-manager-rose.vercel.app**

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Arquitetura da solução](#2-arquitetura-da-solução)
3. [Pipeline DevSecOps](#3-pipeline-devsecops)
4. [Observabilidade e telemetria](#4-observabilidade-e-telemetria)
5. [Execução local](#5-execução-local)
6. [Deploy, versionamento e rollback](#6-deploy-versionamento-e-rollback)
7. [Análise de riscos](#7-análise-de-riscos)
8. [Post-mortem: deploy da v0.1.2 com credencial de banco inválida](#8-post-mortem-deploy-da-v012-com-credencial-de-banco-inválida)
9. [Live demo](#9-live-demo)
10. [Estrutura do código](#10-estrutura-do-código)
11. [Contribuindo](#11-contribuindo)

---

## 1. Visão geral

| Camada | Tecnologia |
|---|---|
| API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Banco | PostgreSQL 16 (API em container) e Supabase (Postgres gerenciado + Auth + RLS) |
| Frontend | TanStack Start, React 19, Tailwind v4, shadcn/ui, hospedado na Vercel |
| Contêineres | Docker multi-stage (imagem sem root), Docker Compose |
| CI/CD | GitHub Actions, GHCR (registry), GitHub Releases, environments `homologacao` e `producao` |
| Segurança | Semgrep, Bandit, SonarQube (opcional), pip-audit, Trivy (fs, image, segredos, misconfig), SBOM CycloneDX |
| Observabilidade | prometheus-client, logs JSON, Prometheus, Loki, Grafana Alloy, Grafana |

Funcionalidades da API: CRUD de dispositivos (`/api/v1/devices`), base do
módulo de softwares, `GET /health` (versão + estado do banco) e
`GET /metrics` (telemetria). Documentação interativa em `/docs`.

## 2. Arquitetura da solução

```mermaid
flowchart LR
    subgraph Usuarios["Usuários"]
        U["Navegador"]
    end

    subgraph Cloud["Produção do app"]
        V["Vercel<br/>Frontend React"]
        S[("Supabase<br/>Postgres + Auth + RLS")]
    end

    subgraph Runtime["API em contêiner (homologação / produção / demo)"]
        API["FastAPI<br/>it-asset-manager-api"]
        DB[("PostgreSQL 16")]
        API -->|SQLAlchemy| DB
    end

    subgraph Obs["Observabilidade"]
        P["Prometheus"]
        A["Grafana Alloy"]
        L["Loki"]
        G["Grafana<br/>dashboard golden signals"]
        P --> G
        L --> G
        A --> L
    end

    subgraph GH["GitHub"]
        R["Repositório"]
        CI["Actions: CI DevSecOps"]
        CD["Actions: Deploy"]
        REG[("GHCR<br/>imagens versionadas")]
        SEC["Aba Security<br/>SARIF"]
        R --> CI --> CD
        CI --> SEC
        CD --> REG
    end

    U --> V
    V --> S
    U -.-> API
    P -->|"scrape GET /metrics (5s)"| API
    A -->|"logs JSON (stdout)"| API
    REG -->|"imagem X.Y.Z"| Runtime
    CD -->|"Vercel deploy / supabase db push"| Cloud
```

**Componentes**

- **API (FastAPI)** em camadas por módulo: `router` (HTTP) → `service`
  (regras de negócio) → `repository` (persistência) → `model` (ORM). A
  telemetria fica num único ponto: [`app/core/observability.py`](backend/app/core/observability.py).
- **Imagem de contêiner** multi-stage ([`backend/Dockerfile`](backend/Dockerfile)):
  o estágio `runtime` publicado não tem compilador nem libs de teste, roda
  com o usuário `app` (uid 10001), tem `HEALTHCHECK` e aplica as correções
  de segurança do sistema base.
- **Ambientes**: `docker-compose.yml` (dev, hot reload),
  `deploy/docker-compose.yml` (homologação/produção, só a imagem do GHCR) e
  `docker-compose.observability.yml` (overlay com a stack de observabilidade).
- **Frontend + Supabase**: produção real do app. A tela de Ativos já fala
  com o Supabase (login obrigatório, RLS em todas as tabelas). Detalhes em
  [Frontend e Supabase](#frontend-e-supabase).

## 3. Pipeline DevSecOps

### Diagrama

```mermaid
flowchart LR
    C(["Commit / PR"]) --> CI

    subgraph CI["CI (.github/workflows/ci.yml): PR e push na main"]
        direction TB
        T1["Backend<br/>build + compose + pytest<br/>+ checagem de /metrics"]
        T2["Frontend<br/>typecheck + lint + Vitest"]
        S1["SAST<br/>Semgrep + Bandit"]
        S2["SonarQube<br/>(se SONAR_TOKEN)"]
        D1["Dependências<br/>pip-audit + Trivy fs<br/>CVEs, segredos, misconfig"]
        K1["Contêiner<br/>build runtime + Trivy image<br/>+ SBOM CycloneDX"]
    end

    CI -->|"todos verdes na main<br/>(workflow_run)"| GATE{"Gate"}
    CI -. "SARIF" .-> SEC["Aba Security"]
    GATE -->|"CI vermelho"| X(["Nada é publicado"])
    GATE --> CD

    subgraph CD["Deploy (.github/workflows/deploy.yml)"]
        direction TB
        V["Versão SemVer<br/>(título do PR)"] --> IMG["Imagem no GHCR<br/>+ GitHub Release"]
        IMG --> H["Homologação<br/>smoke test + /metrics"]
        H --> PR["Produção<br/>smoke test + /metrics"]
        H -. "falhou" .-> RB["Rollback automático"]
        PR -. "falhou" .-> RB
        FE["Frontend → Vercel"]
        SB["Migrations → Supabase"]
    end

    PR --> DASH(["Grafana: versão nova,<br/>latência, erros, tráfego, recursos"])
```

### Etapas e critérios de bloqueio

| Etapa | Ferramenta | O que verifica | Bloqueia quando |
|---|---|---|---|
| Testes do backend | pytest em contêiner (Postgres real) | 25 testes: CRUD, `/health`, telemetria | qualquer teste falha |
| Testes do frontend | tsc, ESLint, Vitest | tipos, lint e testes de componente | qualquer erro |
| SAST | **Semgrep** (`p/python`, `p/typescript`, `p/react`, `p/dockerfile`, `p/secrets`) | padrões inseguros no código e segredos | achado de severidade **ERROR** |
| SAST Python | **Bandit** | `eval`, SQL montado em string, `subprocess` inseguro etc. | achado de severidade média ou alta |
| Qualidade + SAST | **SonarQube** (SonarCloud) | bugs, vulnerabilidades, code smells, hotspots | opcional: roda se o secret `SONAR_TOKEN` existir |
| Dependências | **pip-audit** | CVEs nos pacotes Python (base OSV/PyPI) | qualquer vulnerabilidade conhecida |
| Dependências + repo | **Trivy fs** | CVEs nos lockfiles (`requirements.txt`, `bun.lock`, `package-lock.json`), segredos commitados e misconfig do Dockerfile | HIGH/CRITICAL **com correção disponível** |
| Contêiner | **Trivy image** | CVEs do sistema operacional e dos pacotes da imagem de produção | HIGH/CRITICAL com correção disponível |
| SBOM | Trivy (CycloneDX) | inventário de componentes da imagem | não bloqueia; vira artefato `sbom-itam-api` |
| Gate de deploy | `workflow_run` | o Deploy só começa se o CI inteiro passou na `main` | CI vermelho |
| Smoke test | `deploy/deploy.sh` | `/health` na versão nova, CRUD real, dado anterior preservado, `/metrics` com a versão certa | falha → rollback automático |

Onde ver os resultados:

- **Resumo de cada execução** (Actions → CI → execução): tabela do Trivy e
  lista de achados do Semgrep.
- **Aba Security → Code scanning**: SARIF do Semgrep, Bandit, Trivy fs e
  Trivy image, com o arquivo e a linha de cada achado.
- **Artefatos da execução**: `sbom-itam-api` (CycloneDX JSON).

Decisões importantes:

- **Versões das ferramentas fixadas** (Trivy `0.65.0`, Semgrep `1.188.0`,
  Bandit `1.9.4`, pip-audit `2.10.1`). Ferramenta de segurança também é
  cadeia de suprimentos: em 2026 houve um ataque que sequestrou tags de
  versão de uma action de scanner popular. Por isso o Trivy roda pela
  imagem oficial com versão fixa, e não por action com tag móvel.
- **"Com correção disponível"** (`--ignore-unfixed`): o pipeline barra o
  que o time consegue resolver atualizando uma dependência. CVEs sem
  correção continuam visíveis no SARIF para acompanhamento.
- **Exceções explícitas**: um risco aceito entra no [`.trivyignore`](.trivyignore)
  com justificativa, responsável e data de revisão. Hoje a lista está vazia.
- O pipeline já se pagou na primeira execução: o pip-audit encontrou
  **16 CVEs** no Python (starlette 0.38.6 e python-dotenv 1.0.1) e o Trivy
  barrou **10 CVEs no frontend** (3 CRITICAL, entre elas um XSS refletido no
  `@tanstack/react-start` e execução de código no `seroval`). Todas foram
  corrigidas neste mesmo PR, atualizando as dependências.

### Ativando o SonarQube (opcional)

1. Entre em <https://sonarcloud.io> com o GitHub e importe o repositório
   (organização `marcoamarques2006-ui`, chave
   `marcoamarques2006-ui_it-asset-manager`, já configuradas em
   [`sonar-project.properties`](sonar-project.properties)).
2. Em *Administration → Analysis Method*, desligue a *Automatic Analysis*.
3. Gere um token e salve como secret do repositório: `gh secret set SONAR_TOKEN`.
4. Para usar um SonarQube próprio em vez do SonarCloud, crie também a
   variável `SONAR_HOST_URL`.

## 4. Observabilidade e telemetria

### O que a API emite

**Métricas** em `GET /metrics` (formato Prometheus), cobrindo os quatro
*golden signals*:

| Sinal | Métrica | Exemplo de consulta (PromQL) |
|---|---|---|
| Latência | `http_request_duration_seconds` (histograma por método e rota) | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))` |
| Tráfego | `http_requests_total{method, route, status}` | `sum by (route) (rate(http_requests_total[1m]))` |
| Erros | `http_requests_total{status=~"5.."}` | `sum(rate(http_requests_total{status=~"5.."}[1m])) / sum(rate(http_requests_total[1m])) * 100` |
| Saturação / recursos | `process_cpu_seconds_total`, `process_resident_memory_bytes`, `process_open_fds`, `http_requests_in_progress` | `rate(process_cpu_seconds_total[1m]) * 100` |
| Contexto | `app_info{version, env}`, `app_database_up` | qual versão está no ar e se o banco responde |

A rota entra pelo template (`/api/v1/devices/{device_id}`), nunca pelo ID
real, para não explodir o número de séries.

**Logs estruturados**: uma linha JSON por requisição em stdout, com
`request_id` (também devolvido no header `x-request-id`), método, rota,
status, `duration_ms` e versão. Erros 5xx saem com nível `error` e stack
trace. Exemplo:

```json
{"ts": "2026-12-09T00:01:36.891+00:00", "level": "info", "logger": "itam", "msg": "GET /api/v1/devices 200", "request_id": "34a655e4abda419f", "method": "GET", "path": "/api/v1/devices", "route": "/api/v1/devices", "status": 200, "duration_ms": 1.6, "client": "172.18.0.1", "version": "0.2.0"}
```

### Stack

| Serviço | Papel | Endereço |
|---|---|---|
| Prometheus | coleta `api:8000/metrics` a cada 5 s, retenção de 7 dias | <http://localhost:9090> |
| Grafana Alloy | lê os logs dos contêineres pelo Docker e envia ao Loki (substitui o Promtail, que chegou ao fim do suporte) | interno |
| Loki | armazena e indexa os logs | interno |
| Grafana | datasources e dashboard provisionados como código | <http://localhost:3001> |

Configuração em [`observability/`](observability/) e
[`docker-compose.observability.yml`](docker-compose.observability.yml).
Nada é configurado à mão: subir a stack já traz o dashboard pronto.

### Dashboard "IT Asset Manager - API"

| Linha | Painéis |
|---|---|
| Visão geral | versão no ar, estado do banco, req/s, taxa de erros 5xx, latência p95, memória |
| Golden signals | tráfego por rota, taxa de erros 4xx/5xx, latência p50/p95/p99, latência p95 por rota, respostas por status, requisições em andamento |
| Consumo de recursos | CPU, memória (RSS e virtual), descritores de arquivo abertos |
| Logs (Loki) | erros e avisos da API; todas as requisições formatadas com status, rota, latência e `request_id` |

Uma anotação roxa marca no gráfico o momento em que uma **versão nova**
entra no ar, o que liga o deploy aos efeitos dele nas métricas.

### OpenTelemetry → Elastic

Além do Prometheus/Loki, a API envia **traces, métricas e logs** via
OpenTelemetry (protocolo OTLP/HTTP) para o ambiente Elastic da disciplina.
Código em [`backend/app/core/tracing.py`](backend/app/core/tracing.py).

| Sinal | Origem | No Elastic (Kibana → Observability) |
|---|---|---|
| Traces | uma span por requisição (`opentelemetry-instrumentation-fastapi`) | APM → Services → `itam-api` → Transactions |
| Métricas | duração e contagem de requisições HTTP | APM / Metrics |
| Logs | os mesmos logs JSON do logger `itam`, com `trace_id` e `span_id` | Logs → Stream (clique no log para abrir o trace) |

O envio é **opcional e desligado por padrão**: só liga quando
`OTEL_EXPORTER_OTLP_ENDPOINT` está definido, então CI e testes não enviam nada.

| Variável | Descrição |
|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | URL OTLP do Elastic (dados da Aula 16) |
| `OTEL_EXPORTER_OTLP_HEADERS` | `Authorization=ApiKey <chave>` ou `Authorization=Bearer <token>` |
| `OTEL_SERVICE_NAME` | nome do serviço no Elastic (padrão `itam-api`) |

Em dev vão no `.env` (que não é commitado). Em homologação/produção são
**secrets do environment** do GitHub (`OTEL_EXPORTER_OTLP_ENDPOINT` e
`OTEL_EXPORTER_OTLP_HEADERS`), repassados por `deploy-ambiente.yml` →
`deploy.sh` → `deploy/docker-compose.yml`. Nenhuma credencial no código.

Para testar: preencha as variáveis no `.env`, rode `make up`, gere tráfego
(`make trafego`) e procure o serviço `itam-api` no Kibana. Os testes em
[`test_tracing.py`](backend/app/tests/test_tracing.py) cobrem o parse do
header e o modo desligado.

## 5. Execução local

**Pré-requisitos:** Docker com Docker Compose v2, `make` e `curl`.

```bash
cp .env.example .env
# preencha POSTGRES_PASSWORD, SECRET_KEY e GRAFANA_ADMIN_PASSWORD
```

| Objetivo | Comando | Resultado |
|---|---|---|
| Ambiente de desenvolvimento completo | `make up` | Postgres, migrations, API em <http://localhost:8000> (`/docs`), frontend em <http://localhost:3000> |
| API + observabilidade | `make obs` | o mesmo backend + Prometheus, Loki, Alloy e Grafana em <http://localhost:3001> (usuário `admin`) |
| Popular o dashboard | `make trafego` (`DURACAO=120 RPS=5`) | listagens, criações, edições e erros 404/409/422 |
| Simular um incidente | `make falha-banco` e depois `make recupera-banco` | CRUDs passam a responder 500, `/health` 503, taxa de erros sobe no dashboard |
| Rodar a imagem publicada pelo pipeline | `make demo VERSAO=0.2.0` (ou `latest`) | imagem do GHCR + observabilidade, como em produção |
| Derrubar | `make obs-down` / `make demo-down` | |
| Testes do backend | `make test` | pytest dentro do contêiner |
| Testes do frontend | `docker compose exec frontend bun run test` | Vitest |
| Segurança local | `make seguranca` | Bandit, pip-audit e Trivy com as mesmas versões do CI |
| Nova migration | `make revision msg="descrição"` e `make migrate` | Alembic |

Observações:

- O `.env` nunca é commitado e o `.env.example` não tem nenhuma senha. No CI
  as senhas são geradas a cada execução, e em homologação/produção vêm dos
  secrets de cada environment.
- Na primeira vez, o contêiner do frontend roda `bun install` antes de subir
  e leva alguns minutos sem progresso visível (`docker compose logs -f frontend`).
- `make demo` e `make up` usam a mesma porta 8000: rode um de cada vez. Se a
  imagem do GHCR estiver privada, faça `docker login ghcr.io` antes.

## 6. Deploy, versionamento e rollback

A cada merge na `main`, depois que o CI passa:

- **Frontend → Vercel** (`vercel build` + `vercel deploy --prebuilt --prod`;
  a integração automática Vercel↔GitHub foi desligada de propósito para o
  deploy só acontecer depois dos testes).
- **Supabase** → `supabase db push` aplica as migrations pendentes.
- **API** → versão SemVer calculada pelo título do PR (`feat` = MINOR,
  `feat!`/`BREAKING CHANGE` = MAJOR, demais = PATCH), imagem
  `ghcr.io/marcoamarques2006-ui/it-asset-manager-api:X.Y.Z`, release `vX.Y.Z`,
  deploy em **homologação** e depois em **produção** (ambientes simulados no
  runner) com smoke test e **rollback automático**.

Rollback manual: *Actions → Rollback → Run workflow*
(`gh workflow run rollback.yml -f ambiente=producao -f versao=0.1.1`).

Secrets usados: `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`,
`SUPABASE_ACCESS_TOKEN`, `SUPABASE_DB_PASSWORD`, `POSTGRES_PASSWORD` e
`SECRET_KEY` (por environment) e, opcionalmente, `SONAR_TOKEN`.

Detalhes de Dockerfile, compose, segredos, versionamento, rollback e as
evidências das execuções reais estão em [docs/devops.md](docs/devops.md).

## 7. Análise de riscos

Probabilidade (P) e impacto (I) em escala Baixo / Médio / Alto.

| # | Risco | P | I | Mitigação implementada | Risco residual / próximo passo |
|---|---|---|---|---|---|
| R1 | Dependência com CVE conhecida chegar em produção | Alta | Alto | pip-audit + Trivy fs + Trivy image barram HIGH/CRITICAL com correção; 26 CVEs reais (16 no Python, 10 no frontend) já corrigidas | CVEs sem correção só são monitoradas. Ativar Dependabot para PRs automáticos de atualização |
| R2 | Segredo commitado no repositório | Média | Alto | Trivy (scanner de segredos) e Semgrep `p/secrets` no CI; `.env` no `.gitignore`; `.env.example` sem senhas; secrets por environment | A chave `anon` do Supabase está no frontend por desenho (é pública e protegida por RLS). Ativar *push protection* do GitHub |
| R3 | Código vulnerável (injeção, desserialização etc.) | Média | Alto | Semgrep e Bandit em todo PR; SQL só via ORM; validação de entrada com Pydantic | Regras genéricas geram falso negativo. Ativar o SonarQube com quality gate |
| R4 | Imagem de contêiner insegura | Média | Alto | multi-stage sem compilador, usuário sem root, `apt-get upgrade` no build, Trivy image, SBOM | Fixar a imagem base por digest e assinar a imagem (cosign) |
| R5 | Comprometimento da cadeia de suprimentos do CI | Baixa | Alto | versões fixas das ferramentas, Trivy via imagem oficial versionada, `permissions` mínimas por job, `GITHUB_TOKEN` efêmero | Fixar as actions por SHA de commit |
| R6 | Deploy quebrado derrubar produção | Média | Alto | homologação antes de produção, smoke test com escrita real, rollback automático em ~2 s (validado na v0.1.2) | O rollback volta a aplicação, não o schema: migrations seguem o padrão *expand/contract* |
| R7 | Falha passar despercebida em produção | Média | Médio | métricas dos golden signals, logs com `request_id`, dashboard com taxa de erros e estado do banco | Criar alertas no Grafana (ex.: erro 5xx > 5% por 2 min) com notificação |
| R8 | `/metrics` expor informação interna | Baixa | Baixo | só métricas técnicas, sem dados de usuário; Loki sem porta publicada | Em produção real, restringir `/metrics` à rede interna ou proxy |
| R9 | Banco indisponível | Baixa | Alto | `pool_pre_ping`, `/health` 503, painel "Banco de dados", erro 500 em JSON sem vazar stack | Backups e réplica gerenciados (Supabase) na arquitetura alvo |

## 8. Post-mortem: deploy da v0.1.2 com credencial de banco inválida

Formato *blameless*: o foco é o sistema, não as pessoas. Incidente
provocado de propósito em 04/11/2026 para validar o rollback; o registro
completo, com os logs, está em [docs/devops.md](docs/devops.md#simulação-documentada-de-rollback-v012).

**Resumo.** A v0.1.2 da API foi implantada em produção com uma credencial de
banco incorreta (simulando um secret rotacionado errado). A API subiu, mas
não alcançava o banco. O smoke test detectou a falha e o pipeline voltou
sozinho para a v0.1.1.

**Impacto.** Nenhum dado perdido. A janela em que a v0.1.2 ficou no ar sem
banco foi de cerca de **66 s** (tempo de espera do smoke test). A volta
levou **2 s**. Usuários reais não foram afetados (ambiente simulado).

**Linha do tempo (UTC)**

| Hora | Evento |
|---|---|
| 02:23:33 | Deploy em produção começa; o ambiente atual (v0.1.1) é reconstruído |
| 02:23:50 | v0.1.1 saudável; dado de controle gravado no banco |
| 02:23:50 | v0.1.2 sobe com `DATABASE_URL` apontando para uma senha errada |
| 02:24:56 | Smoke test desiste: `/health` respondeu **503** `database: unreachable` por 60 s |
| 02:24:56 | Rollback automático inicia |
| 02:24:58 | v0.1.1 de volta, `/health` 200 e dado de controle preservado; tag `:producao` não foi movida |

**Causa raiz.** O deploy aceitava qualquer valor de `DATABASE_URL`, sem
validar a credencial antes de trocar a versão em uso.

**O que funcionou**

- `/health` testando o banco de verdade (não só "processo vivo").
- Smoke test com escrita e leitura reais e checagem de um dado gravado antes.
- Estado do ambiente guardado no registry (tag `:producao`), que não mudou.

**O que não funcionou ou faltava**

- A detecção dependia só do smoke test: depois de um deploy bem-sucedido, a
  mesma falha não teria sido percebida automaticamente.
- Não havia como ver a taxa de erros nem qual versão estava no ar sem abrir
  os logs do runner.
- A janela de 66 s é longa para uma falha que já é visível no primeiro
  `/health`.

**Ações**

| Ação | Status |
|---|---|
| Expor `app_database_up` e `app_info{version}` e mostrar no dashboard | Feito nesta entrega |
| Métricas de taxa de erros 5xx e logs JSON com `request_id` | Feito nesta entrega |
| Deploy só depois do CI completo, incluindo os scans de segurança | Feito nesta entrega |
| Checar `/metrics` com a versão certa após cada deploy | Feito nesta entrega |
| Alerta no Grafana para `app_database_up == 0` e erro 5xx > 5% | Próximo passo |
| Falhar o smoke test logo no primeiro 503 do banco, sem esperar 60 s | Próximo passo |

## 9. Live demo

Roteiro completo, com falas e plano B, em [docs/live-demo.md](docs/live-demo.md).
Resumo do fluxo demonstrado:

```
Commit → CI (testes + SAST + Trivy) → merge → Deploy (GHCR + homologação + produção) → Grafana
```

1. `make obs` e `make trafego` antes de começar: dashboard já com dados.
2. Alteração pequena e visível no código (ex.: um campo novo no `/health`),
   PR com título `feat: ...`.
3. Mostrar o CI rodando: testes, SAST, dependências e contêiner.
4. Merge → o Deploy dispara sozinho e publica a versão nova no GHCR.
5. `make demo VERSAO=<nova>`: o painel "Versão no ar" muda e a anotação
   roxa aparece no gráfico.
6. `make falha-banco`: a taxa de erros sobe e os logs de erro aparecem;
   `make recupera-banco` e o sistema volta.

## 10. Estrutura do código

```
.
├── backend/
│   ├── Dockerfile                 # multi-stage: builder, dev, runtime (publicado)
│   ├── app/
│   │   ├── main.py                # monta a app, routers, /health
│   │   ├── config.py              # única fonte de variáveis de ambiente
│   │   ├── database.py            # engine/sessão/Base do SQLAlchemy
│   │   ├── core/
│   │   │   ├── observability.py   # métricas Prometheus, logs JSON, /metrics
│   │   │   ├── exceptions.py      # erros de domínio
│   │   │   └── types.py           # GUID portátil (Postgres/SQLite)
│   │   ├── modules/
│   │   │   ├── devices/           # módulo de referência completo
│   │   │   ├── software/
│   │   │   └── maintenance/
│   │   └── tests/
│   └── migrations/                # Alembic
├── frontend/                      # TanStack Start + React (Vercel)
├── supabase/                      # schema, RLS e config do Supabase
├── observability/
│   ├── prometheus/prometheus.yml
│   ├── alloy/config.alloy
│   └── grafana/                   # datasources e dashboard como código
├── deploy/                        # compose e script de deploy/rollback
├── scripts/                       # versão SemVer, gerador de tráfego
├── .github/workflows/             # ci, deploy, deploy-ambiente, rollback, pr-title-lint
├── docker-compose.yml             # dev
├── docker-compose.observability.yml
└── docs/                          # devops.md, live-demo.md
```

Princípios da API: módulos autocontidos (um módulo nunca importa o ORM de
outro), camadas com responsabilidade única, endpoints idempotentes,
escrita atômica (um `commit` por operação), configuração centralizada e
testes isolados (cada teste num banco em memória descartável).

### Frontend e Supabase

`frontend/` é o projeto "Servia ITSM" (TanStack Start + React 19 +
Tailwind v4 + shadcn/ui). A tela **Ativos** (`/ativos`) já usa o Supabase
via `supabase-js`, com login obrigatório em todo o app e RLS em todas as
tabelas. As demais rotas ainda são telas de referência visual.

O projeto está migrando aos poucos para Supabase + Vercel. O FastAPI
continua existindo e coberto pelo CI até a troca ser validada em todas as
telas. Para usar o CLI do Supabase:

```bash
npm install            # Supabase CLI (devDependency na raiz)
npx supabase login
npx supabase db push
```

## 11. Contribuindo

Trunk-based, Conventional Commits, PR com squash e checks obrigatórios:
ver [CONTRIBUTING.md](CONTRIBUTING.md).
