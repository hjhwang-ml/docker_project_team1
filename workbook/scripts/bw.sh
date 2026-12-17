#!/usr/bin/env bash
# be-content container 마다 보내는 속도를 제한. worker1 ~ 4 에서 모두 실행: sudo bash bw.sh 130kbit
# 새로 생긴 container 도 2초 안에 같은 값으로 제한. Ctrl + C 를 누르면 모두 해제
RATE=${1:?속도를 입력. 예: 130kbit}; SVC=${SVC:-app_be-content}
each() { # $1 = add 또는 del
  local c p d
  for c in $(docker ps -q --filter "label=com.docker.swarm.service.name=$SVC"); do
    p=$(docker inspect -f '{{.State.Pid}}' "$c") || continue
    d=$(nsenter -t "$p" -n ip -br -4 addr | awk '/ 10\.200\.1\./{sub(/@.*/,"",$1); print $1; exit}')
    [ -n "$d" ] || { echo "$c: 10.200.1.x 주소를 찾지 못함"; continue; }
    if [ "$1" = del ]; then nsenter -t "$p" -n tc qdisc del dev "$d" root 2>/dev/null
      echo "$(date +%T) 해제 $c: $(nsenter -t "$p" -n tc qdisc show dev "$d")"
    elif ! nsenter -t "$p" -n tc qdisc show dev "$d" | grep -q tbf; then
      nsenter -t "$p" -n tc qdisc replace dev "$d" root tbf rate "$RATE" burst 10kb latency 400ms
      echo "$(date +%T) 제한 $c: $(nsenter -t "$p" -n tc qdisc show dev "$d")"
    fi
  done
}
trap 'each del; exit' INT TERM HUP
echo "제한 시작: $RATE. 멈추고 해제하려면 Ctrl + C"
while :; do each add; sleep 2; done
