#!/usr/bin/env bash
# 51-stack-down.sh — 스웜 스택 8개를 순서대로 내림: 입구 → 앱 → MaxScale → DB → 모니터링
#   노드마다 그 스택의 컨테이너가 실제로 0개가 될 때까지 기다림 (DB 는 종료 유예 60초)
# 사용(매니저, kevin): bin/51-stack-down.sh              전부 (yes 확인)
#                      bin/51-stack-down.sh --keep-mon   모니터링 2개는 남김 (내리는 과정을 Grafana 로 볼 때)
#                      --yes 를 붙이면 확인 생략
# 데이터(/DATA bind mount)·secret·외부 망·노드 라벨은 그대로 남음
# 주의: 03:00·03:30 백업, 매시 15분 binlog, 04:00 수집 시각에 내려가 있으면 그 회차는 실패로 기록됨
# 12-16 변경: edge·db-monitor·mon-agent·monitoring 추가, worker4·매니저 컨테이너도 확인,
#            내리기 전에 sync-stack-images.py 로 service update 변경분 확인
# 12-17 변경: MaxScale 스택을 DB 바로 앞에 내림 (DB 가 먼저 내려가면 MaxScale 이 master 장애로 보고 승격을 시도함)
set -uo pipefail
MX_STACK=maxscale                      # MaxScale 스택 이름 (50 과 같게)
KEEP_MON=0; YES=0
for a in "$@"; do case "$a" in --keep-mon) KEEP_MON=1 ;; --yes) YES=1 ;; *) echo "모르는 옵션: $a"; exit 1 ;; esac; done
T0=$(date +%s)
log()  { echo "[$(date +%T)] $*"; }
took() { echo "$(( $(date +%s) - $1 ))s"; }

# 0. 팀원이 docker service update 로 바꾼 이미지 (내린 뒤에는 비교 대상이 사라짐)
[ -x ~/sync-stack-images.py ] || [ -f ~/sync-stack-images.py ] && python3 ~/sync-stack-images.py
if [ "$YES" != 1 ]; then
  read -rp "[update 반영] 이 있으면 중단 후 --apply 먼저. 스택을 내립니다 (사이트 중단, 데이터 유지). 계속하려면 yes: " a
  [ "$a" = yes ] || { echo "취소"; exit 1; }
fi

# 서비스가 사라지고, 매니저·워커 4대에서 그 스택 컨테이너가 0개가 될 때까지
wait_gone() {                          # $1=스택 $2=제한(초)
  local s=$1 limit=$2 t=0 left ip
  while :; do
    left=$(docker service ls -q --filter "label=com.docker.stack.namespace=$s" | wc -l)
    left=$(( left + $(docker ps -q --filter "label=com.docker.stack.namespace=$s" | wc -l) ))
    for ip in 211 212 213 219; do
      left=$(( left + $(ssh -o BatchMode=yes kevin@192.168.0.$ip "docker ps -q --filter label=com.docker.stack.namespace=$s" | wc -l) ))
    done
    [ "$left" -eq 0 ] && return 0
    [ "$t" -ge "$limit" ] && { log "FAIL $s 가 ${limit}s 안에 다 내려가지 않음 (남은 서비스·컨테이너 $left)"; return 1; }
    sleep 3; t=$((t+3))
  done
}

STACKS="edge app db-monitor data-app $MX_STACK db"
[ "$KEEP_MON" = 1 ] || STACKS="$STACKS mon-agent monitoring"
for s in $STACKS; do
  T=$(date +%s); log "$s 내리기"
  docker stack rm "$s" >/dev/null 2>&1
  wait_gone "$s" 180 || exit 1
  log "$s 내려감 ($(took $T))"
done
log "전부 내려감 (총 $(took $T0)). 남은 서비스:"
docker service ls --format '  {{.Name}} {{.Replicas}}'
