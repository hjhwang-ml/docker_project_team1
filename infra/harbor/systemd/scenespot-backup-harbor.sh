#!/bin/bash
# harbor 서버 백업: Harbor DB · 레지스트리 · 설정 + Gitea + SonarQube
# 2단계: ① 덤프류(harbor-db, harbor-config, gitea, sonarqube)는 로컬 /BACKUP/scenespot-harbor 에 먼저 저장
#        ② NFS(/NFSBACKUP = backup:/NFS/harbor)로 복사 — 밀린 파일까지 매번 모두 복사
#        레지스트리는 원본(/data/registry)이 이미 로컬이라 로컬 사본 없이 NFS 로 바로 스냅샷 (로컬에 또 두면 용량 2배)
#   backup 서버·NFS 가 멈춰도 ① 은 성공해 로컬에 남고, 레지스트리·NFS 복사만 실패로 기록 → 다음 실행 때 따라잡음
# 실행: scenespot-backup-harbor.timer 매일 03:30 / 수동: sudo systemctl start scenespot-backup-harbor.service
# 보관: 로컬 3일, NFS 덤프류 14일, 레지스트리 스냅샷 최근 7개
# 결과: /var/lib/scenespot-backup/*.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 12-15: 로컬 → NFS 2단계, NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup),
#        record() 실패 기록 버그 수정(실패 때 .prom 이 갱신되지 않던 문제), 덤프류 보관 기간 추가
set -uo pipefail                          # -u: 없는 변수 사용 시 오류 / pipefail: 파이프 중간 실패도 실패로 처리

LOCAL=/BACKUP/scenespot-harbor            # ① 로컬 (이 서버의 /BACKUP 파티션)
NFS=/NFSBACKUP                            # ② 원격 (backup:/NFS/harbor)
KEEP_LOCAL=3
KEEP_NFS=14
HOST=$(hostname)
TS=$(date +%F_%H%M)                       # 파일 이름용 시각 (예: 2026-12-15_0330)
STATE=/var/lib/scenespot-backup           # 결과 기록 폴더 (로컬)
mkdir -p "$STATE"
FAIL=0
NFS_OK=0

# 결과 기록(지표): 실패해도 기록하고, 마지막 성공 시각은 이전 값을 유지
record() {                                # $1=대상 $2=성공1/실패0 $3=크기(byte) $4=소요(초)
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
  } > "$f.tmp" && mv "$f.tmp" "$f"        # 임시 파일로 쓰고 이름 변경 → 수집기가 반쯤 쓴 파일을 읽지 않음
}

# 결과 기록(로그): 시스템 로그 → Loki → 백업 성공/실패 알림 (모니터링 담당 요청 형식)
note() {                                  # $1=대상 $2=success|fail $3=설명(큰따옴표 쓰지 않기)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

run() {                                   # $1=대상 이름, $2=실행할 함수 → 시간 재고 지표·로그 기록
  local t=$1 s size
  s=$(date +%s)
  if size=$($2); then
    record "$t" 1 "$size" $(( $(date +%s) - s )); note "$t" success "${size} bytes"; echo "[OK]   $t  ${size} bytes"
  else
    record "$t" 0 0 $(( $(date +%s) - s ));       note "$t" fail "backup failed";  echo "[FAIL] $t"; FAIL=1
  fi
}

# ── ① 로컬 덤프 (폴더는 root 만 접근: 설정 묶음에 Harbor 비밀키가 들어 있음) ──
harbor_db() {                             # Harbor DB(PostgreSQL) 전체 덤프 → 압축
  install -d -m 700 "$LOCAL/db" || return 1
  local f="$LOCAL/db/harbor-db_${HOST}_${TS}.sql.gz"
  docker exec harbor-db pg_dumpall -U postgres | gzip > "$f.part" && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

config() {                                # harbor.yml + 내부 비밀키 묶음
  install -d -m 700 "$LOCAL/config" || return 1
  local f="$LOCAL/config/harbor-config_${HOST}_${TS}.tar.gz"
  tar czf "$f.part" -C / home/kevin/harbor/harbor/harbor.yml data/secret && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

gitea() {                                 # 저장소·sqlite DB·설정·첨부를 한 파일로
  install -d -m 700 "$LOCAL/gitea" || return 1
  local f="$LOCAL/gitea/gitea_${HOST}_${TS}.tar.gz"
  docker exec -u git gitea gitea dump -c /data/gitea/conf/app.ini --type tar.gz --file - > "$f.part" \
    && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }     # -s: 0바이트면 실패로 처리
}

sonarqube() {                             # SonarQube DB(PostgreSQL) 덤프 (-Fc: 압축된 custom 형식, pg_restore로 복원)
  install -d -m 700 "$LOCAL/sonarqube" || return 1
  local f="$LOCAL/sonarqube/sonarqube-db_${HOST}_${TS}.dump"
  docker exec sonar-db pg_dump -U sonar -d sonar -Fc > "$f.part" \
    && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

# ── NFS 확인: hard 마운트라 backup 서버가 없으면 끝없이 기다리므로 짧게 먼저 확인 ──
#    ls: automount 를 깨워 실제 마운트 시도 / findmnt: 진짜 nfs4 가 붙었는지 (안 붙은 빈 폴더면 harbor 자기 디스크에 쌓임)
check_nfs() {
  timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 && findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null
}

# ── 레지스트리: 원본이 로컬이라 NFS 로 바로 날짜별 스냅샷 (안 바뀐 파일은 하드링크 → 공간은 새 레이어만큼만) ──
registry() {
  [ "$NFS_OK" = 1 ] || { echo "NFS 응답 없음 또는 안 붙음" >&2; return 1; }
  local base="$NFS/registry" new="$NFS/registry/$TS" prev
  timeout -k 10 120 sh -c 'rm -rf "$1"/*.part' _ "$base" || return 1   # 지난번 실패로 남은 반쪽 스냅샷 정리
  prev=$(timeout -k 10 60 sh -c 'ls -1d "$1"/20*[0-9] 2>/dev/null' _ "$base" | sort | tail -n 1)   # 가장 최근 완성 스냅샷 (목록 조회도 시간 제한 안에서)
  [ -n "$prev" ] || prev="$base/current"                         # 첫 실행은 기존 미러를 기준으로
  timeout -k 30 25m rsync -rl -c --link-dest="$prev" /data/registry/ "$new.part/" >&2 \
    && timeout -k 10 60 mv "$new.part" "$new" \
    && { timeout -k 10 300 sh -c 'ls -1d "$1"/20*[0-9] | sort | head -n -7 | xargs -r rm -rf' _ "$base"; } \
    && timeout -k 10 300 du -sb "$new" | cut -f1                   # 출력 = 이번 스냅샷 크기(byte)
}

# ── ② 로컬 덤프류 → NFS 복사 ──
#    --ignore-existing: 덤프 파일은 이름에 시각이 있어 한 번 만들면 안 바뀜 → NFS 에 이미 있으면 건너뜀(밀린 것만 복사)
#    시각(-t)은 옮기지 않음 (NFS root_squash 에서 수정 시각이 안 맞음) → NFS 14일은 복사 시각 기준
sync_nfs() {
  local s d size
  s=$(date +%s)
  if [ "$NFS_OK" != 1 ]; then
    record nfs-sync-harbor 0 0 0; note nfs-sync-harbor fail "NFS no response or not mounted"
    echo "[FAIL] nfs-sync-harbor (NFS 응답 없음 또는 안 붙음, 로컬 백업은 남아 있음)"; FAIL=1; return
  fi
  for d in db config gitea sonarqube; do
    [ -d "$LOCAL/$d" ] || continue
    if ! timeout -k 10 30 mkdir -p "$NFS/$d" || \
       ! timeout -k 30 20m rsync -r --ignore-existing --chmod=F640 --exclude='*.part' "$LOCAL/$d/" "$NFS/$d/"; then
      record nfs-sync-harbor 0 0 $(( $(date +%s) - s )); note nfs-sync-harbor fail "rsync $d failed"
      echo "[FAIL] nfs-sync-harbor ($d 복사 실패)"; FAIL=1; return
    fi
  done
  size=$(timeout -k 10 60 du -sb "$NFS/db" "$NFS/config" "$NFS/gitea" "$NFS/sonarqube" 2>/dev/null | awk '{s+=$1} END {print s+0}')
  record nfs-sync-harbor 1 "$size" $(( $(date +%s) - s )); note nfs-sync-harbor success "nfs ${size} bytes"
  echo "[OK]   nfs-sync-harbor  ${size} bytes"
  # NFS 보관 정리 (복사가 성공했을 때만, 덤프류 14일)
  for d in db config gitea sonarqube; do
    timeout -k 10 120 find "$NFS/$d" -maxdepth 1 -type f -mtime +"$KEEP_NFS" -delete
  done
}

run harbor-db harbor_db
run harbor-config config
run gitea gitea
run sonarqube sonarqube
if check_nfs; then NFS_OK=1; fi
run harbor-registry registry
sync_nfs
# 로컬 보관 정리 (3일. 그 사이 NFS 가 돌아오면 sync_nfs 가 밀린 것을 복사) + 전원 차단 등으로 남은 반쪽 파일
for d in db config gitea sonarqube; do
  find "$LOCAL/$d" -maxdepth 1 -type f -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
done
find "$LOCAL" -name '*.part' -mtime +1 -delete 2>/dev/null
exit $FAIL                                # 하나라도 실패하면 1 → systemd가 실패로 기록
