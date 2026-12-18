#!/usr/bin/env bash
# SceneSpot 일일 OTT 갱신 (스웜): collector job → 30초 대기 → refiner job
# 실행: systemd scenespot-daily-ott.service (타이머: 매일 04:00 KST)
#   수동: sudo systemctl start scenespot-daily-ott.service
# 정의: /home/kevin/stack/jobs/job-collector.yml, job-refiner.yml (원본: Gitea data/swarm/)
# 결과: /var/lib/scenespot-backup/daily_ott.prom (모니터링 25시간 알림용)
# 로그: journalctl -u scenespot-daily-ott / job 로그: /var/log/scenespot/daily_ott_*.log (14일 보관)
set -uo pipefail

JOBDIR=/home/kevin/stack/jobs
PROM_DIR=/var/lib/scenespot-backup
PROM=$PROM_DIR/daily_ott.prom
LOGDIR=/var/log/scenespot
POLL=15
TS=$(date +%F_%H%M)
START=$(date +%s)

log() { echo "[$(date '+%F %T')] $*"; }

# 결과 파일: 성공 여부, 마지막 실행·성공 시각, 걸린 시간 (.part 로 쓰고 이름 바꿔 반쯤 쓴 파일이 읽히지 않게)
write_prom() {
  local ok=$1 now last_ok
  now=$(date +%s)
  last_ok=$(awk '/^scenespot_daily_ott_last_success_timestamp /{print $2}' "$PROM" 2>/dev/null)
  [ "$ok" = 1 ] && last_ok=$now
  mkdir -p "$PROM_DIR"
  {
    echo "# TYPE scenespot_daily_ott_success gauge"
    echo "scenespot_daily_ott_success $ok"
    echo "# TYPE scenespot_daily_ott_last_run_timestamp gauge"
    echo "scenespot_daily_ott_last_run_timestamp $now"
    echo "# TYPE scenespot_daily_ott_last_success_timestamp gauge"
    echo "scenespot_daily_ott_last_success_timestamp ${last_ok:-0}"
    echo "# TYPE scenespot_daily_ott_duration_seconds gauge"
    echo "scenespot_daily_ott_duration_seconds $(( now - START ))"
  } > "$PROM.part" && mv "$PROM.part" "$PROM"
}

# job 로그 저장 (docker service logs 는 멈출 수 있어 30초 제한)
save_logs() {
  local stack=$1 svc
  for svc in $(docker stack services "$stack" --format '{{.Name}}' 2>/dev/null); do
    timeout 30 docker service logs --raw --timestamps "$svc" > "$LOGDIR/daily_ott_${TS}_${svc}.log" 2>&1
  done
}

# 스택 정리 후 사라질 때까지 대기 (최대 60초)
remove_stack() {
  local stack=$1 i
  docker stack rm "$stack" >/dev/null 2>&1 || true
  for i in $(seq 1 30); do
    docker stack ls --format '{{.Name}}' | grep -qx "$stack" || return 0
    sleep 2
  done
  log "WARN $stack 정리가 60초 안에 끝나지 않음"
}

# job 하나 실행: 배포 → 상태 확인 반복 → Complete 면 성공 / 실패·제한시간 초과면 실패 → 로그 저장 → 정리
run_job() {
  local stack=$1 file=$2 limit=$3 waited=0 state=""
  [ -f "$file" ] || { log "FAIL $file 없음"; return 1; }
  remove_stack "$stack"                                   # 지난번 것이 남아 있으면 먼저 정리
  log "START $stack ($file, 제한 ${limit}s)"
  if ! docker stack deploy -c "$file" --with-registry-auth "$stack" >/dev/null; then
    log "FAIL $stack 배포 실패"; return 1
  fi
  while :; do
    state=$(docker stack ps "$stack" --format '{{.CurrentState}}' 2>/dev/null | head -1 | awk '{print $1}')
    case "$state" in
      Complete)
        log "DONE $stack (${waited}s)"; save_logs "$stack"; remove_stack "$stack"; return 0 ;;
      Failed|Rejected|Shutdown|Orphaned)
        log "FAIL $stack 상태 $state"
        docker stack ps "$stack" --no-trunc --format '{{.Node}} {{.CurrentState}} {{.Error}}' 2>/dev/null | head -3
        save_logs "$stack"; remove_stack "$stack"; return 1 ;;
    esac
    if [ "$waited" -ge "$limit" ]; then
      log "FAIL $stack 제한시간 ${limit}s 초과 (마지막 상태 ${state:-없음})"
      save_logs "$stack"; remove_stack "$stack"; return 1
    fi
    sleep "$POLL"; waited=$(( waited + POLL ))
  done
}

# 스크립트가 어떤 이유로 끝나도 job 이 남지 않게
trap 'docker stack rm job-collector job-refiner >/dev/null 2>&1 || true' EXIT

mkdir -p "$LOGDIR"
find "$LOGDIR" -name 'daily_ott_*.log' -mtime +14 -delete 2>/dev/null

if ! run_job job-collector "$JOBDIR/job-collector.yml" 3600; then
  log "collector 실패 → refiner 실행 안 함"; write_prom 0; exit 1
fi
log "30초 대기 (Kafka → Connect → Mongo 반영)"
sleep 30
if ! run_job job-refiner "$JOBDIR/job-refiner.yml" 1800; then
  write_prom 0; exit 1
fi
write_prom 1
log "ALL DONE ($(( $(date +%s) - START ))s)"
