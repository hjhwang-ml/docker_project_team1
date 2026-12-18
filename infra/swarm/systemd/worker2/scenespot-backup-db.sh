#!/bin/bash
# SceneSpot DB 백업 (스웜, worker2): MariaDB 전체(slave) + Mongo scenespot_raw(secondary)
# 2단계: ① 로컬 /BACKUP/scenespot 에 덤프(덤프하면서 gzip 압축)
#        ② NFS(/NFSBACKUP = backup:/NFS/db)로 복사 — 밀린 파일까지 매번 모두 복사
#   backup 서버·NFS 가 멈춰도 ① 은 성공해 로컬에 남고, ② 만 실패로 기록 → 다음 실행 때 따라잡음
# 실행: scenespot-backup-db.timer 매일 03:00 KST (04:00 수집·정제 전에 끝남) / 수동: sudo systemctl start scenespot-backup-db.service
# 계정: MariaDB bk (/etc/scenespot-backup/mariadb-bk.cnf), Mongo bk backup 역할 (/etc/scenespot-backup/mongo-bk.pw) — 둘 다 root 600
# 보관: 로컬 3일, NFS 14일
# 결과: /var/lib/scenespot-backup/{mariadb,mongo-raw,nfs-sync-db}.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 복구 기준: MariaDB 덤프 머리의 GTID 이후는 master binlog(/NFS/db/mariadb/binlog/worker1)로 이어 적용
# 12-13 스웜 전환: compose 이름·.env root 비밀번호 → 스웜 작업 이름·bk 계정 / Kafka 설정 백업 제외(DB 담당: 재생성 가능)
# 12-15: 로컬 → NFS 2단계, NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup) 추가
set -uo pipefail

MARIA_CNF=/etc/scenespot-backup/mariadb-bk.cnf
MONGO_PW=/etc/scenespot-backup/mongo-bk.pw
MARIA_PAT='^db_mariadb-slave\.'                 # 이 노드의 slave 컨테이너
MONGO_PAT='^db_mongo[0-9]\.'                    # 이 노드의 mongo 컨테이너 (mongodump 도구를 빌려 쓰기만 함)
MONGO_URI='mongodb://bk@mongo1:27017,mongo2:27017,mongo3:27017/?authSource=admin&replicaSet=rs0&readPreference=secondary'
MONGO_DB=scenespot_raw
LOCAL=/BACKUP/scenespot                         # ① 로컬 (이 노드의 /BACKUP 파티션)
NFS=/NFSBACKUP                                  # ② 원격 (backup 서버 /NFS/db)
KEEP_LOCAL=3
KEEP_NFS=14
HOST=$(hostname)
TS=$(date +%F_%H%M)
STATE=/var/lib/scenespot-backup
mkdir -p "$STATE"
FAIL=0

cname() { docker ps --format '{{.Names}}' | grep -E "$1" | head -1; }

# 결과 기록(지표): 실패해도 기록하고, 마지막 성공 시각은 이전 값을 유지
record() {                                      # $1=대상 $2=성공1/실패0 $3=크기 $4=소요(초)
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

# 결과 기록(로그): 시스템 로그 → Loki → 백업 성공/실패 알림 (모니터링 담당 요청 형식)
note() {                                        # $1=대상 $2=success|fail $3=설명(큰따옴표 쓰지 않기)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

run() {                                         # $1=대상 $2=함수 → 시간 측정 → 지표·로그 기록
  local t=$1 s size
  s=$(date +%s)
  if size=$($2); then
    record "$t" 1 "$size" $(( $(date +%s) - s )); note "$t" success "local ${size} bytes"; echo "[OK]   $t  ${size} bytes"
  else
    record "$t" 0 0 $(( $(date +%s) - s ));       note "$t" fail "dump failed";           echo "[FAIL] $t"; FAIL=1
  fi
}

mariadb() {
  local c f; c=$(cname "$MARIA_PAT"); [ -n "$c" ] || { echo "MariaDB slave 컨테이너 없음" >&2; return 1; }
  install -d -m 700 "$LOCAL/mariadb" || return 1
  f="$LOCAL/mariadb/mariadb_${HOST}_${TS}.sql.gz"
  # 접속 파일을 표준입력으로 넘김 (--defaults-extra-file 은 첫 옵션이어야 함)
  # --master-data=2 --gtid: 덤프 시점 GTID 를 주석으로 기록 / --dump-slave 는 bk 권한 밖이라 안 씀
  docker exec -i "$c" mariadb-dump --defaults-extra-file=/dev/stdin \
    --single-transaction --master-data=2 --gtid --routines --triggers --events --all-databases \
    < "$MARIA_CNF" | gzip > "$f.part" || { rm -f "$f.part"; return 1; }
  zcat "$f.part" | tail -1 | grep -q 'Dump completed' || { echo "덤프가 끝까지 안 됨" >&2; rm -f "$f.part"; return 1; }
  mv "$f.part" "$f" && stat -c %s "$f"
}

mongo_raw() {
  local c f; c=$(cname "$MONGO_PAT"); [ -n "$c" ] || { echo "Mongo 컨테이너 없음" >&2; return 1; }
  install -d -m 700 "$LOCAL/mongo" || return 1
  f="$LOCAL/mongo/mongo-raw_${HOST}_${TS}.archive.gz"
  # 비밀번호는 표준입력 → 컨테이너 안 임시 설정 파일(600)로만 전달, 끝나면 삭제
  # 레플리카셋 주소 + readPreference=secondary → primary 가 바뀌어도 secondary 에서 받음
  docker exec -i -e URI="$MONGO_URI" -e DB="$MONGO_DB" "$c" sh -c '
    umask 077; IFS= read -r PW; printf "password: \"%s\"\n" "$PW" > /tmp/.mdump.yaml; unset PW
    mongodump --quiet --config /tmp/.mdump.yaml --uri "$URI" --db "$DB" --archive --gzip
    rc=$?; rm -f /tmp/.mdump.yaml; exit $rc' < "$MONGO_PW" > "$f.part" && [ -s "$f.part" ] || { rm -f "$f.part"; return 1; }
  mv "$f.part" "$f" && stat -c %s "$f"
}

# ② 로컬 → NFS 복사. NFS 는 hard 마운트라 backup 서버가 없으면 끝없이 기다리므로 모든 접근에 시간 제한
#    --ignore-existing: 덤프 파일은 이름에 시각이 있어 한 번 만들면 안 바뀜 → NFS 에 이미 있으면 건너뜀(밀린 것만 복사)
#    시각(-t)은 옮기지 않음: binlog 스크립트와 같은 이유(NFS root_squash 에서 수정 시각이 안 맞음) → NFS 14일은 복사 시각 기준(덤프와 몇 분 차이)
#    rsync 는 임시 이름으로 받은 뒤 이름을 바꾸므로 중간에 끊겨도 반쯤 받은 파일이 정식 이름으로 남지 않음
sync_nfs() {
  local s d size
  s=$(date +%s)
  # ls: automount(x-systemd.automount) 를 깨워 실제 마운트를 시도 / findmnt: 진짜 nfs4 가 붙었는지 확인
  #   (NFS 가 안 붙은 빈 폴더에 복사하면 worker2 자기 디스크에 쌓이므로 반드시 확인. findmnt 는 /proc 만 읽어 멈추지 않음)
  if ! timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 || ! findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null; then
    record nfs-sync-db 0 0 $(( $(date +%s) - s )); note nfs-sync-db fail "NFS no response or not mounted"; echo "[FAIL] nfs-sync-db (NFS 응답 없음 또는 안 붙음, 로컬 백업은 남아 있음)"; FAIL=1; return
  fi
  for d in mariadb mongo; do
    [ -d "$LOCAL/$d" ] || continue
    if ! timeout -k 10 30 mkdir -p "$NFS/$d" || \
       ! timeout -k 30 20m rsync -r --ignore-existing --chmod=F640 --exclude='*.part' "$LOCAL/$d/" "$NFS/$d/"; then
      record nfs-sync-db 0 0 $(( $(date +%s) - s )); note nfs-sync-db fail "rsync $d failed"; echo "[FAIL] nfs-sync-db ($d 복사 실패)"; FAIL=1; return
    fi
  done
  size=$(timeout -k 10 60 du -sb "$NFS/mariadb" "$NFS/mongo" 2>/dev/null | awk '{s+=$1} END {print s+0}')
  record nfs-sync-db 1 "$size" $(( $(date +%s) - s )); note nfs-sync-db success "nfs ${size} bytes"; echo "[OK]   nfs-sync-db  ${size} bytes"
  # NFS 보관 정리 (복사가 성공했을 때만)
  timeout -k 10 120 find "$NFS/mariadb" -maxdepth 1 -name 'mariadb_*.sql.gz' -mtime +"$KEEP_NFS" -delete
  timeout -k 10 120 find "$NFS/mongo" -maxdepth 1 -name 'mongo-raw_*.archive.gz' -mtime +"$KEEP_NFS" -delete
}

run mariadb mariadb
run mongo-raw mongo_raw
sync_nfs
# 로컬 보관 정리 (NFS 복사 성공 여부와 관계없이 3일. 그 사이 NFS 가 돌아오면 sync_nfs 가 밀린 것을 복사)
find "$LOCAL/mariadb" -maxdepth 1 -name 'mariadb_*.sql.gz' -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
find "$LOCAL/mongo" -maxdepth 1 -name 'mongo-raw_*.archive.gz' -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
find "$LOCAL" -name '*.part' -mtime +1 -delete 2>/dev/null   # 전원이 꺼지는 등으로 남은 반쪽 파일
exit $FAIL
