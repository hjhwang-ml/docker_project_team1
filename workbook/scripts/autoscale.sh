#!/usr/bin/env bash
# be-content 의 container 수를 응답 시간에 맞춰 늘리고 줄임. Swarm manager 에서 실행
# 출력만: bash autoscale.sh        실제로 변경: RUN=1 bash autoscale.sh
SVC=${SVC:-app_be-content}        # 대상 service
MIN=${MIN:-2} MAX=${MAX:-3}       # 최소, 최대 container 수
URL=${URL:-https://192.168.0.210/api/v1/contents/popular}
UP_MS=${UP_MS:-200}               # 응답 시간이 이 값을 넘으면 느린 것으로 판단 (ms)
UP_N=${UP_N:-3}                   # 연속 3번 느리면 scale out
DOWN_N=${DOWN_N:-6}               # 연속 6번 빠르고 요청도 적으면 scale in
DOWN_RPS=${DOWN_RPS:-5}           # 1초 요청 수가 이 값보다 적으면 한가한 것으로 판단
INTERVAL=${INTERVAL:-5}           # 확인 간격 (초)
COOLDOWN=${COOLDOWN:-60}          # 변경한 뒤 기다리는 시간 (초)
PROM=${PROM:-http://192.168.0.219:9090}
QUERY='sum(rate(haproxy_frontend_http_requests_total{proxy="fe_https"}[1m]))'

# 5번 요청한 응답 시간의 중앙값 (ms). 한 번이라도 200 이 아니면 빈 값
latency() {
  local i r out=
  for i in 1 2 3 4 5; do
    r=$(curl -sk -o /dev/null -m 5 -w '%{http_code} %{time_appconnect} %{time_total}' "$URL") || return 1
    [ "${r%% *}" = 200 ] || return 1
    out+="$(awk '{printf "%d", ($3 - $2) * 1000}' <<<"$r")"$'\n'
  done
  sort -n <<<"${out%$'\n'}" | sed -n 3p
}
# 전체 사이트의 1초 요청 수. Prometheus 가 응답하지 않으면 빈 값
rps() {
  curl -s -m 3 -G "$PROM/api/v1/query" --data-urlencode "query=$QUERY" |
    sed -nE 's/.*"value":\[[^,]*,"([0-9.e+-]+)"\].*/\1/p' | awk '{printf "%d", $1 + 0.5}'
}
replicas() { docker service inspect -f '{{.Spec.Mode.Replicated.Replicas}}' "$SVC"; }
scale() {
  echo "$(date +%T) >>> $1: $n -> $2 ($3)"
  if [ "${RUN:-0}" = 1 ]; then docker service scale -d "$SVC=$2" >/dev/null || echo "$(date +%T) 변경 실패"
  else echo "$(date +%T)     출력만 함. 실제로 변경하려면 RUN=1"; fi
  slow=0 fast=0 hold=$((SECONDS + COOLDOWN))
}

n=$(replicas) || { echo "service 를 찾을 수 없음: $SVC"; exit 1; }
echo "시작 $(date '+%F %T %z')"
echo "대상 $SVC, 지금 $n 개, 범위 $MIN ~ $MAX, 기준 $UP_MS ms, RUN=${RUN:-0}. 멈추려면 Ctrl + C"
slow=0 fast=0 hold=0
while :; do
  n=$(replicas); ms=$(latency); q=$(rps)
  if [ -z "$ms" ]; then slow=0 fast=0                                   # 장애는 container 수로 해결하지 않음
  elif [ "$ms" -gt "$UP_MS" ]; then slow=$((slow + 1)) fast=0
  elif [ -n "$q" ] && [ "$q" -lt "$DOWN_RPS" ]; then fast=$((fast + 1)) slow=0
  else slow=0 fast=0; fi
  echo "$(date +%T) container=$n 응답=${ms:-실패}ms 요청=${q:-모름}/s 느림=$slow 한가함=$fast"
  if [ $SECONDS -ge $hold ]; then
    if [ $slow -ge "$UP_N" ] && [ "$n" -lt "$MAX" ]; then scale "scale out" $((n + 1)) "응답 ${ms}ms"
    elif [ $fast -ge "$DOWN_N" ] && [ "$n" -gt "$MIN" ]; then scale "scale in" $((n - 1)) "요청 ${q}/s"; fi
  fi
  sleep "$INTERVAL"
done
