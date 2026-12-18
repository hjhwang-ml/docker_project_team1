#!/usr/bin/env bash
# 50-stack-up.sh — 스웜 스택 8개를 순서대로 올림: 모니터링 → DB → MaxScale → 앱 → 입구
#   각 단계가 준비될 때까지 기다림(레플리카 충족 + DB 응답·복제 + 사이트 health) + 단계별 걸린 시간
# 사용(매니저, kevin): bin/50-stack-up.sh
# 12-16 변경: 7개 전부 (monitoring·mon-agent·db-monitor·edge 추가, haproxy 는 이제 edge 스택),
#            스택마다 그 폴더로 이동(상대 경로 설정 파일), 외부 망 확인 선행,
#            MariaDB 비밀번호를 명령줄(-p) 대신 환경변수(MYSQL_PWD)로
# 12-17 변경: MaxScale(MariaDB 자동 승격 프록시) 스택 추가 — DB 준비 확인 뒤, data-app 앞에 올림
#            (DB 가 준비되기 전에 뜨면 master 정보를 못 읽음 · secret maxscale_cnf_v2 가 먼저 있어야 함)
#            주의: 자동 승격 뒤 switchover 로 되돌리지 않았다면 slave_ok(worker2) 가 실패함 → 원래 구조 확인
set -uo pipefail
S=/home/kevin/stack
MX_DIR=$S; MX_FILE=maxscale-stack.yml; MX_STACK=maxscale   # MaxScale 스택 위치·파일·이름 (docker stack ls 와 맞출 것)
T0=$(date +%s)
log()  { echo "[$(date +%T)] $*"; }
took() { echo "$(( $(date +%s) - $1 ))s"; }

# 0. 바닥 확인: 외부 망이 없으면 재구축 상황 → 49 로
for n in frontend backend monitoring; do
  docker network inspect "$n" >/dev/null 2>&1 || { log "FAIL 망 $n 없음 → bin/49-deploy-all.sh 로 바닥부터"; exit 1; }
done
docker secret inspect maxscale_cnf_v2 >/dev/null 2>&1 || { log "FAIL secret maxscale_cnf_v2 없음 → DB 담당에게 생성 요청"; exit 1; }
[ -f "$MX_DIR/$MX_FILE" ] || { log "FAIL $MX_DIR/$MX_FILE 없음"; exit 1; }

# 스택의 모든 서비스가 레플리카 충족(예: 2/2)인지. 서비스가 하나도 없으면 아직 준비 안 된 것으로 봄
wait_replicas() {                      # $1=스택 $2=제한(초)
  local s=$1 limit=$2 t=0 n bad
  while :; do
    n=$(docker service ls -q --filter "label=com.docker.stack.namespace=$s" | wc -l)
    bad=$(docker service ls --filter "label=com.docker.stack.namespace=$s" --format '{{.Name}} {{.Replicas}}' \
          | awk '{split($2,a,"/"); if (a[1]!=a[2]+0 || a[2]+0==0) print $1" "$2}')
    [ "$n" -gt 0 ] && [ -z "$bad" ] && return 0
    [ "$t" -ge "$limit" ] && { log "FAIL $s 준비 안 됨: ${bad:-서비스 없음} → docker service ps --no-trunc"; return 1; }
    sleep 5; t=$((t+5))
  done
}

# 명령이 성공할 때까지 반복
wait_cmd() {                           # $1=설명 $2=제한(초) $3...=명령
  local d=$1 limit=$2 t=0; shift 2
  until "$@" >/dev/null 2>&1; do
    [ "$t" -ge "$limit" ] && { log "FAIL $d"; return 1; }
    sleep 5; t=$((t+5))
  done
  log "OK   $d"
}

mariadb_ok() { ssh kevin@192.168.0.211 'C=$(docker ps -q -f name=db_mariadb-master); [ -n "$C" ] && docker exec $C sh -c "MYSQL_PWD=\"\$(cat /run/secrets/mariadb_root_pw_v1)\" mariadb-admin -uroot ping"'; }
slave_ok()   { [ "$(ssh kevin@192.168.0.212 'C=$(docker ps -q -f name=db_mariadb-slave); [ -n "$C" ] && docker exec $C sh -c "MYSQL_PWD=\"\$(cat /run/secrets/mariadb_root_pw_v1)\" mariadb -uroot -e \"SHOW SLAVE STATUS\\G\""' | grep -cE 'Slave_(IO|SQL)_Running: Yes')" = 2 ]; }
mongo_ok()   { ssh kevin@192.168.0.211 'C=$(docker ps -q -f name=db_mongo1); [ -n "$C" ] && docker exec $C sh -c "mongosh --quiet -u root -p \"\$(cat /run/secrets/mongo_root_pw_v1)\" --authenticationDatabase admin --eval \"quit(rs.status().members.filter(m => m.health == 1).length == 3 ? 0 : 1)\""'; }
edge_ok()    { for s in content search user; do [ "$(curl -sk -o /dev/null -w '%{http_code}' https://192.168.0.210/api/health/$s)" = 200 ] || return 1; done; }

# 폴더로 이동해 배포 → 레플리카 충족까지 대기
up() {                                 # $1=폴더 $2=파일 $3=스택 $4=제한(초)
  local T; T=$(date +%s); log "$3 올리기 ($2)"
  cd "$1" || { log "FAIL 폴더 없음 $1"; exit 1; }
  docker stack deploy -c "$2" "$3" --with-registry-auth >/dev/null || { log "FAIL $3 배포 명령"; exit 1; }
  wait_replicas "$3" "$4" || exit 1
  log "$3 준비 ($(took $T))"
}

up "$S/monitoring"            central-stack.yml    monitoring 300   # 1/8 중앙 모니터링 (worker4)
up "$S/monitoring"            monitoring-stack.yml mon-agent  180   # 2/8 노드 수집기
up "$S"                       db-stack.yml         db         300   # 3/8 DB
wait_cmd "MariaDB master 응답" 120 mariadb_ok || exit 1
wait_cmd "slave 복제 Yes/Yes" 120 slave_ok || exit 1
wait_cmd "Mongo 3대 정상" 180 mongo_ok || exit 1
up "$MX_DIR"                   "$MX_FILE"           "$MX_STACK"   120   # 4/8 MaxScale (DB 준비 뒤)
up "$S"                       data-app-stack.yml   data-app   180   # 5/8 kafka-connect, monstache
up "$S/monitoring/db-monitor" db-monitor.yml       db-monitor 180   # 6/8 DB 감시
up "$S"                       app-stack.yml        app        240   # 7/8 valkey + 백엔드 3 + front
up "$S"                       haproxy-stack.yml    edge       120   # 8/8 입구
wait_cmd "HAProxy → front → 백엔드 → MaxScale·DB (/api/health 3개 200)" 120 edge_ok || exit 1

log "전부 올라옴 (총 $(took $T0))"
docker service ls --format '  {{.Name}} {{.Replicas}} {{.Image}}' | sort
