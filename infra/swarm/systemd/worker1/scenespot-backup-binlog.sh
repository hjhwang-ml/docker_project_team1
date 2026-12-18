#!/bin/bash
# SceneSpot MariaDB binlog 복사 (스웜, worker1 = master) → /NFSBACKUP/mariadb/binlog/<호스트>/ (= backup:/NFS/db/mariadb/binlog)
# 실행: scenespot-backup-binlog.timer 매시 15분 / 수동: sudo systemctl start scenespot-backup-binlog.service
# 용도: 매일 03:00 전체 덤프 이후 변경을 시점 복구할 때 이어 적용. 서버 보관(7일)과 같게 7일 보관
# 2단계 구조: binlog 원본이 이미 이 노드 로컬(/DATA/mariadb, MariaDB 가 7일 보관)에 있으므로 따로 로컬 사본을 만들지 않고 NFS 로만 복사
#             NFS 가 멈췄다 돌아오면 다음 실행 때 밀린 파일까지 복사됨
# 비밀번호 불필요: master 데이터 폴더(/DATA/mariadb, bind mount)의 binlog 파일을 호스트에서 바로 읽음
# 결과: /var/lib/scenespot-backup/binlog.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 12-15: NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup) 추가
set -uo pipefail

SRC=/DATA/mariadb
NFS=/NFSBACKUP
HOST=$(hostname)
DEST=$NFS/mariadb/binlog/$HOST
KEEP_DAYS=7
STATE=/var/lib/scenespot-backup
mkdir -p "$STATE"

record() {                                      # 백업 스크립트와 같은 형식
  local f="$STATE/$1.prom" now last
  now=$(date +%s)
  last=$(awk '/^scenespot_backup_last_success_timestamp_seconds/{print $2}' "$f" 2>/dev/null)
  [ "$2" = 1 ] && last=$now
  {
    echo "scenespot_backup_success{target=\"$1\",host=\"$HOST\"} $2"
    echo "scenespot_backup_size_bytes{target=\"$1\",host=\"$HOST\"} $3"
    echo "scenespot_backup_duration_seconds{target=\"$1\",host=\"$HOST\"} $4"
    echo "scenespot_backup_last_run_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $now"
    if [ -n "$last" ]; then echo "scenespot_backup_last_success_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $last"; fi
  } > "$f.tmp" && mv "$f.tmp" "$f"
}

note() {                                        # 시스템 로그 → Loki → 백업 알림 (모니터링 담당 요청 형식)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

fail() {                                        # $1=설명
  record binlog 0 0 $(( $(date +%s) - s )); note binlog fail "$1"; echo "[FAIL] binlog ($1)"; exit 1
}

s=$(date +%s)
# NFS 는 hard 마운트라 backup 서버가 없으면 끝없이 기다림 → 먼저 짧게 확인
timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 || fail "NFS no response"            # automount 를 깨워 마운트 시도
findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null || fail "NFS not mounted"   # 진짜 nfs4 인지 (아니면 로컬 디스크에 쌓임)
timeout -k 10 30 mkdir -p "$DEST"          || fail "mkdir failed"
# --size-only: binlog 는 뒤에만 덧붙는 파일 → 크기가 같으면 이미 복사된 것 (NFS 에서는 수정 시각이 안 맞아 시각 비교를 안 씀)
timeout -k 30 10m rsync -r --size-only --chmod=F640 \
  --include='*-bin.[0-9][0-9][0-9][0-9][0-9][0-9]' --include='*-bin.index' --exclude='*' \
  "$SRC"/ "$DEST"/                          || fail "rsync failed"
timeout -k 10 60 find "$DEST" -maxdepth 1 -name '*-bin.[0-9]*' -mtime +"$KEEP_DAYS" -delete
size=$(timeout -k 10 60 du -sb "$DEST" | cut -f1)
record binlog 1 "${size:-0}" $(( $(date +%s) - s )); note binlog success "nfs ${size:-0} bytes"; echo "[OK]   binlog  ${size:-0} bytes"
