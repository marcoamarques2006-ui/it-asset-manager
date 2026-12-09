# Roteiro da live demo

Objetivo: mostrar, ao vivo, uma alteração no código percorrendo o pipeline
inteiro e aparecendo no dashboard:

```
Commit → CI (testes + SAST + scans) → merge → Deploy (GHCR + homologação + produção) → Grafana
```

Tempo total estimado: **12 a 15 minutos**. O CI leva cerca de 4 min e o
Deploy cerca de 5 min, então as etapas abaixo usam esse tempo de espera
para mostrar o resto.

## Antes da apresentação (30 min antes)

1. `.env` preenchido (`POSTGRES_PASSWORD`, `SECRET_KEY`, `GRAFANA_ADMIN_PASSWORD`).
2. `docker login ghcr.io` (se a imagem estiver privada).
3. `make demo VERSAO=latest` → abra <http://localhost:3001> e entre como `admin`.
4. Em outro terminal: `make trafego DURACAO=1800 RPS=5` (deixa tráfego rodando).
5. Abas abertas no navegador:
   - Grafana: dashboard **IT Asset Manager - API**, intervalo *Last 15 minutes*;
   - GitHub: aba **Actions**;
   - GitHub: aba **Security → Code scanning**;
   - Swagger: <http://localhost:8000/docs>.
6. Branch da demo já criada e sem alterações: `git checkout -b feat/demo-ao-vivo`.
7. Anote a versão atual (painel "Versão no ar"). Com um PR `feat:` ela vai
   para a próxima MINOR (ex.: `0.3.0` → `0.4.0`).

## Durante (falas sugeridas por pessoa)

| # | Quem | O que fazer | O que falar |
|---|---|---|---|
| 1 | Pessoa 1 | Mostrar o diagrama de arquitetura e do pipeline no README | Visão geral: API em contêiner, frontend na Vercel, Supabase, stack de observabilidade |
| 2 | Pessoa 2 | No Grafana, passar pelas linhas do dashboard | Os 4 golden signals: latência, tráfego, erros e saturação/recursos. Versão no ar e banco OK |
| 3 | Pessoa 3 | Fazer a alteração ao vivo (abaixo), commit, push e abrir o PR | Título em Conventional Commits define a versão |
| 4 | Pessoa 3 | Aba Actions: abrir o CI rodando | 6 jobs em paralelo: testes, SAST, SonarQube, dependências, contêiner |
| 5 | Pessoa 4 | Enquanto o CI roda: mostrar um resumo de execução anterior (tabela do Trivy) e a aba Security | O pipeline já pegou 16 CVEs no Python e 10 no frontend (3 críticas), corrigidas antes desta entrega |
| 6 | Pessoa 4 | CI verde → *Squash and merge* | Merge na main dispara o Deploy só porque o CI passou (gate `workflow_run`) |
| 7 | Pessoa 1 | Aba Actions: Deploy rodando | Versão SemVer → imagem no GHCR + release → homologação → produção, com smoke test e rollback automático |
| 8 | Pessoa 2 | Deploy verde → `make demo VERSAO=<nova>` | Sobe exatamente o artefato publicado pelo pipeline |
| 9 | Pessoa 2 | Grafana: painel "Versão no ar" muda e a anotação roxa aparece | Liga o deploy aos dados. Latência e erros continuam normais = deploy saudável |
| 10 | Pessoa 3 | `make falha-banco` (no compose de dev) **ou** `docker compose -p itam-demo stop db` | Simula o incidente do post-mortem: 5xx sobe, banco "FORA", logs de erro no Loki com `request_id` |
| 11 | Pessoa 3 | `docker compose -p itam-demo start db` | Recuperação visível em segundos |
| 12 | Pessoa 4 | Fechar com a análise de riscos e as ações do post-mortem | Próximos passos: alertas, cosign, actions por SHA |

### A alteração ao vivo

Pequena, segura e visível no `/health` e no Swagger. Em
`backend/app/main.py`, no retorno de sucesso do `health_check`:

```python
    return {"status": "ok", "database": "ok", "version": settings.app_version, "ambiente": settings.app_env}
```

```bash
git add backend/app/main.py
git commit -m "feat(health): informa o ambiente no /health"
git push -u origin feat/demo-ao-vivo
gh pr create --fill --title "feat(health): informa o ambiente no /health"
```

Depois do deploy: `curl localhost:8000/health` mostra o campo novo e a
versão nova.

## Plano B

| Problema | O que fazer |
|---|---|
| CI ou Deploy demorando demais | Mostrar a execução de ensaio feita antes (deixe o link aberto) e seguir o roteiro |
| Internet instável | `make obs` (build local) em vez de `make demo`; a alteração aparece igual no `/health` e no dashboard |
| Grafana sem dados | Conferir <http://localhost:9090/targets> (alvo `itam-api` deve estar UP) e se o `make trafego` está rodando |
| Painel de logs vazio | `docker compose logs alloy`: o Alloy precisa do `/var/run/docker.sock` |
| Porta 8000 ocupada | `make obs-down` / `make demo-down` e subir de novo |

## Ensaio (faça pelo menos uma vez)

Rode o roteiro inteiro com uma alteração descartável. Além de cronometrar,
isso deixa uma execução verde de referência para o plano B.
