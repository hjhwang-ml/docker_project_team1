#!/usr/bin/env bash
# test 서버 데이터 내보내기 → 실서버로 옮길 덤프 (수집 파트)
#   MariaDB scenespot (예전 샘플 백엔드 테이블 7개 제외) + MongoDB scenespot_raw, scenespot_search
#   ES 는 옮기지 않는다: 실서버에서 인덱스를 만들고 Monstache 가 Mongo scenespot_search 에서 다시 채운다.
#
# 사용: ~/p4-compose/jobs/export_data.sh [출력폴더]
#   기본 출력: ~/backup/scenespot/dump-YYYYMMDD-HHMM/
# 주의: 덤프에는 회원(app_users, 비밀번호 해시)·찜 기록이 들어 있다. GitHub·공유 폴더에 올리지 않는다.
set -euo pipefail

OUT="${1:-$HOME/backup/scenespot/dump-$(date +%Y%m%d-%H%M)}"
MARIADB_CTN="${MARIADB_CTN:-p4-mariadb-1}"
MONGO_CTN="${MONGO_CTN:-p4-mongo-1}"

# 예전 샘플 백엔드가 쓰던 테이블: 지금 서비스는 쓰지 않으므로 실서버로 옮기지 않는다
#   (우리 스키마 19개는 data/schema/mariadb_schema.sql. click_events 는 우리 스키마에도 있어서 옮긴다)
SAMPLE_TABLES="contents locations users favorites visits content_genres content_locations"

mkdir -p "$OUT"
chmod 700 "$OUT"

# 수집·정제 작업(cron)이 도는 중이면 끝날 때까지 기다린다 (같은 잠금)
exec 9>/tmp/scenespot_daily_ott.lock
flock -w 3600 9 || { echo "수집·정제 작업이 1시간 넘게 안 끝남 → 중단"; exit 1; }

IGNORE=""
NOT_IN=""
for t in $SAMPLE_TABLES; do
  IGNORE="$IGNORE --ignore-table=scenespot.$t"
  NOT_IN="$NOT_IN${NOT_IN:+,}\"$t\""
done

echo "[1/3] MariaDB → $OUT/mariadb_scenespot.sql.gz (제외: $SAMPLE_TABLES)"
docker exec -e IGNORE="$IGNORE" "$MARIADB_CTN" sh -c 'mariadb-dump -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" --single-transaction --quick \
    --triggers --hex-blob --default-character-set=utf8mb4 $IGNORE --databases "$MARIADB_DATABASE"' | gzip > "$OUT/mariadb_scenespot.sql.gz"

for d in scenespot_raw scenespot_search; do
  echo "[2/3] MongoDB $d → $OUT/mongo_$d.archive.gz"
  docker exec "$MONGO_CTN" sh -c "mongodump -u \"\$MONGO_INITDB_ROOT_USERNAME\" -p \"\$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin \
      --db $d --archive --gzip --quiet" > "$OUT/mongo_$d.archive.gz"
done

echo "[3/3] 개수 기록 → $OUT/counts.txt (복원 후 비교용)"
{
  echo "# exported_at $(date '+%F %T %Z') from $(hostname)"
  docker exec -e NOT_IN="$NOT_IN" "$MARIADB_CTN" sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE" -N -e "
    SELECT CONCAT(\"mariadb.\", table_name) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = \"BASE TABLE\"
      AND table_name NOT IN ($NOT_IN) ORDER BY 1"' |
  while read -r t; do
    n=$(docker exec "$MARIADB_CTN" sh -c "mariadb -u\"\$MARIADB_USER\" -p\"\$MARIADB_PASSWORD\" \"\$MARIADB_DATABASE\" -N -e 'SELECT COUNT(*) FROM \`${t#mariadb.}\`'")
    echo "$t $n"
  done
  docker exec "$MONGO_CTN" sh -c 'mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --quiet --eval "
    for (const d of [\"scenespot_raw\", \"scenespot_search\"]) for (const c of db.getSiblingDB(d).getCollectionNames().sort())
      print(\"mongo.\" + d + \".\" + c, db.getSiblingDB(d)[c].countDocuments());"'
} > "$OUT/counts.txt"

( cd "$OUT" && sha256sum mariadb_scenespot.sql.gz mongo_scenespot_raw.archive.gz mongo_scenespot_search.archive.gz > SHA256SUMS )
chmod 600 "$OUT"/*
ls -lh "$OUT"
echo "완료: $OUT"
