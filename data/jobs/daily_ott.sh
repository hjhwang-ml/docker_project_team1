#!/usr/bin/env bash
# 매일 OTT 갱신: 수집기 providers → 정제기 (Monstache 가 ES 에 자동 반영)
# 등록: crontab  "0 4 * * * $HOME/p4-compose/jobs/daily_ott.sh"   (서버 시간대 KST 기준)
# 로그: ~/logs/scenespot/daily_ott.log  (5,000줄 넘으면 뒤쪽만 남김)
set -uo pipefail

COMPOSE_DIR="$HOME/p4-compose"
LOG_DIR="$HOME/logs/scenespot"
LOG="$LOG_DIR/daily_ott.log"
LOCK="/tmp/scenespot_daily_ott.lock"
mkdir -p "$LOG_DIR"

log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }

# 이전 실행이 아직 돌고 있으면 건너뛴다 (겹치면 같은 작품을 두 번 정제)
exec 9>"$LOCK"
if ! flock -n 9; then
  log "SKIP 이전 작업이 아직 실행 중"
  exit 0
fi

cd "$COMPOSE_DIR" || { log "FAIL $COMPOSE_DIR 없음"; exit 1; }
run() { docker compose -f compose.jobs.yml run --rm --pull never -T "$@" </dev/null >> "$LOG" 2>&1; }

log "START collector providers"
if ! run collector providers; then
  log "FAIL collector providers → 정제기 실행 안 함"
  exit 1
fi
log "START refiner"
if ! run refiner; then
  log "FAIL refiner"
  exit 1
fi
log "DONE"

# 로그가 너무 커지지 않게 (sudo 없이 logrotate 대신)
if [ "$(wc -l < "$LOG")" -gt 5000 ]; then
  tail -n 3000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi

