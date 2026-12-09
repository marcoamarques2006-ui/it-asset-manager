#!/usr/bin/env bash
# Gera tráfego realista na API para popular o dashboard do Grafana:
# listagens, criação/consulta/edição de devices e alguns erros de cliente
# (404, 409, 422). Os 5xx aparecem de verdade quando o banco cai
# (make falha-banco), não são simulados aqui.
#
# Uso: scripts/gerar-trafego.sh [duracao_s=120] [req_por_s=5]
#      API_URL=http://localhost:8000 (default)
set -uo pipefail

DURACAO=${1:-120}
RPS=${2:-5}
URL=${API_URL:-http://localhost:8000}
PAUSA=$(awk "BEGIN { print 1 / $RPS }")
FIM=$(( $(date +%s) + DURACAO ))
total=0
ids=()

req() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$@"; }

echo "Gerando ~${RPS} req/s em $URL por ${DURACAO}s (Ctrl+C para parar)"
while (( $(date +%s) < FIM )); do
  sorteio=$(( RANDOM % 100 ))
  if (( sorteio < 40 )); then
    req "$URL/api/v1/devices" >/dev/null
  elif (( sorteio < 55 )); then
    serial="LOAD-$(date +%s)-$RANDOM"
    id=$(curl -s --max-time 5 -X POST "$URL/api/v1/devices" -H 'Content-Type: application/json' \
      -d "{\"hostname\":\"carga-$RANDOM\",\"tipo\":\"notebook\",\"serial_number\":\"$serial\"}" \
      | sed -n 's/.*"id":"\([^"]*\)".*/\1/p')
    [[ -n "$id" ]] && ids+=("$id")
  elif (( sorteio < 75 )) && (( ${#ids[@]} > 0 )); then
    req "$URL/api/v1/devices/${ids[RANDOM % ${#ids[@]}]}" >/dev/null
  elif (( sorteio < 85 )) && (( ${#ids[@]} > 0 )); then
    req -X PATCH "$URL/api/v1/devices/${ids[RANDOM % ${#ids[@]}]}" \
      -H 'Content-Type: application/json' -d '{"hostname":"editado"}' >/dev/null
  elif (( sorteio < 90 )); then
    req "$URL/api/v1/devices/00000000-0000-0000-0000-000000000000" >/dev/null   # 404
  elif (( sorteio < 95 )); then
    req -X POST "$URL/api/v1/devices" -H 'Content-Type: application/json' -d '{"hostname":""}' >/dev/null   # 422
  else
    req "$URL/health" >/dev/null
  fi
  total=$((total + 1))
  (( total % 50 == 0 )) && echo "  $total requisições enviadas"
  sleep "$PAUSA"
done
echo "Pronto: $total requisições."
