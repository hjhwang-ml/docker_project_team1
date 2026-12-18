#!/usr/bin/env bash
# 실서버(또는 시험용 빈 DB)에 덤프 복원 — export_data.sh 가 만든 폴더를 넣는다
#
# 사용: MARIADB_CTN=<MariaDB 컨테이너> MONGO_CTN=<Mongo 컨테이너> ./import_data.sh <덤프폴더>
#   컨테이너 이름을 안 주면 이름에 mariadb / mongo 가 들어간 실행 중 컨테이너를 하나씩 찾는다 (여러 개면 중단).
#   DB 계정은 각 컨테이너의 환경변수(MARIADB_USER/PASSWORD, MONGO_INITDB_ROOT_USERNAME/PASSWORD)를 쓴다.
#
# 하는 일 (기존 데이터를 덮어쓴다):
#   1) SHA256 확인  2) MariaDB scenespot 테이블 덮어쓰기  3) Mongo scenespot_raw·scenespot_search 지우고 복원
#   4) 덤프 때 개수(counts.txt)와 비교
# 그다음 할 일 (스크립트 밖): ES 인덱스(contents_v2, locations_v2)·별칭 만들기 → Monstache 재시작(Mongo 에서 ES 로 전체 복사)
#   → 백엔드 캐시(Valkey cache:*) 비우기. 자세한 순서는 docs/백엔드_연동_안내서.md 4장 / 수집 파트 README.
set -euo pipefail

DIR="${1:?덤프 폴더를 주세요}"
find_ctn() {   # $1: 이름 일부
  local ids; ids=$(docker ps --filter "name=$1" --format '{{.Names}}')
  [ "$(echo "$ids" | grep -c .)" = 1 ] || { echo "컨테이너 '$1' 를 하나로 못 찾음: [$ids] → ${2}_CTN 로 지정하세요" >&2; exit 1; }
  echo "$ids"
}
MARIADB_CTN="${MARIADB_CTN:-$(find_ctn mariadb MARIADB)}"
MONGO_CTN="${MONGO_CTN:-$(find_ctn mongo MONGO)}"
echo "대상: MariaDB=$MARIADB_CTN  Mongo=$MONGO_CTN  덤프=$DIR"

echo "[1/4] 파일 확인"
( cd "$DIR" && sha256sum -c SHA256SUMS )

echo "[2/4] MariaDB 복원"
gunzip -c "$DIR/mariadb_scenespot.sql.gz" |
  docker exec -i "$MARIADB_CTN" sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" --default-character-set=utf8mb4'

echo "[3/4] Mongo 복원 (scenespot_raw, scenespot_search 를 지우고 다시 넣음)"
for d in scenespot_raw scenespot_search; do
  docker exec -i "$MONGO_CTN" sh -c "
    if [ -n \"\${MONGO_INITDB_ROOT_USERNAME:-}\" ]; then
      set -- -u \"\$MONGO_INITDB_ROOT_USERNAME\" -p \"\$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin
    fi
    mongorestore \"\$@\" --archive --gzip --drop --nsInclude '$d.*' --quiet" < "$DIR/mongo_$d.archive.gz"
  echo "  $d 복원"
done

echo "[4/4] 개수 비교 (덤프 때 / 지금)"
bad=0
while read -r key want; do
  case "$key" in
    mariadb.*) got=$(docker exec "$MARIADB_CTN" sh -c "mariadb -u\"\$MARIADB_USER\" -p\"\$MARIADB_PASSWORD\" \"\$MARIADB_DATABASE\" -N -e 'SELECT COUNT(*) FROM \`${key#mariadb.}\`'") ;;
    mongo.*)   rest=${key#mongo.}; d=${rest%%.*}; c=${rest#*.}
               got=$(docker exec "$MONGO_CTN" sh -c "
                 if [ -n \"\${MONGO_INITDB_ROOT_USERNAME:-}\" ]; then
                   set -- -u \"\$MONGO_INITDB_ROOT_USERNAME\" -p \"\$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin
                 fi
                 mongosh \"\$@\" --quiet --eval 'print(db.getSiblingDB(\"$d\")[\"$c\"].countDocuments())'") ;;
    *) continue ;;
  esac
  if [ "$got" = "$want" ]; then echo "  OK   $key $got"; else echo "  DIFF $key 덤프 $want / 지금 $got"; bad=1; fi
done < "$DIR/counts.txt"
[ "$bad" = 0 ] && echo "복원 완료: 개수 모두 일치" || { echo "개수가 다른 항목이 있음 → 확인 필요"; exit 1; }
