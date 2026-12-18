#!/usr/bin/env bash
# 스웜에 덤프 복원 — export_data.sh 가 만든 폴더를 넣는다
#
# 사용(worker1 에서): ./import_data_swarm.sh <덤프폴더>
#   mariadb-master 와 mongo1 이 둘 다 worker1 에 있어서 한 노드에서 둘 다 복원한다.
#   컨테이너: 이름에 db_mariadb-master / db_mongo1 이 들어간 이 노드의 실행 중 컨테이너 (하나씩 찾는다)
#   비밀번호: 컨테이너 안 secret 파일(/run/secrets/...)에서 읽는다 → 화면·로그·환경변수에 나오지 않는다
#     MariaDB = app 계정(mariadb_password_v1), Mongo = root(mongo_root_pw_v1)
#
# 하는 일 (기존 데이터를 덮어쓴다):
#   1) SHA256 확인  2) MariaDB scenespot 테이블 덮어쓰기  3) Mongo scenespot_raw·scenespot_search 지우고 복원
#   4) 덤프 때 개수(counts.txt)와 비교
# 복제: master 에 넣으면 slave 로, PRIMARY 에 넣으면 SECONDARY 로 자동 복제된다 (slave·secondary 는 아래 안내대로 따로 확인)
# 그다음(스크립트 밖): ES 는 옮기지 않는다(Monstache 가 Mongo 에서 채움) → 백엔드 캐시(Valkey cache:*) 비우기
# 덤프에는 회원 비밀번호 해시가 들어 있다 → 끝나면 이 노드의 덤프 폴더를 반드시 지운다
set -euo pipefail

DIR="${1:?덤프 폴더를 주세요}"
find_ctn() {   # $1: 이름 일부
  local ids; ids=$(docker ps --filter "name=$1" --format '{{.Names}}')
  [ "$(echo "$ids" | grep -c .)" = 1 ] || { echo "컨테이너 '$1' 를 이 노드에서 하나로 못 찾음: [$ids]" >&2; exit 1; }
  echo "$ids"
}
MARIADB_CTN="$(find_ctn db_mariadb-master)"
MONGO_CTN="$(find_ctn db_mongo1)"
echo "대상: MariaDB=$MARIADB_CTN  Mongo=$MONGO_CTN  덤프=$DIR"

echo "[1/4] 파일 확인"
( cd "$DIR" && sha256sum -c SHA256SUMS )

echo "[2/4] MariaDB 복원"
gunzip -c "$DIR/mariadb_scenespot.sql.gz" |
  docker exec -i "$MARIADB_CTN" sh -c 'mariadb -uapp -p"$(cat /run/secrets/mariadb_password_v1)" --default-character-set=utf8mb4'

echo "[3/4] Mongo 복원 (scenespot_raw, scenespot_search 를 지우고 다시 넣음)"
for d in scenespot_raw scenespot_search; do
  docker exec -i "$MONGO_CTN" sh -c "mongorestore -u root -p \"\$(cat /run/secrets/mongo_root_pw_v1)\" --authenticationDatabase admin --archive --gzip --drop --nsInclude '$d.*' --quiet" < "$DIR/mongo_$d.archive.gz"
  echo "  $d 복원"
done

echo "[4/4] 개수 비교 (덤프 때 / 지금)"
bad=0
while read -r key want; do
  case "$key" in
    mariadb.*) got=$(docker exec "$MARIADB_CTN" sh -c "mariadb -uapp -p\"\$(cat /run/secrets/mariadb_password_v1)\" scenespot -N -e 'SELECT COUNT(*) FROM \`${key#mariadb.}\`'") ;;
    mongo.*)   rest=${key#mongo.}; d=${rest%%.*}; c=${rest#*.}
               got=$(docker exec "$MONGO_CTN" sh -c "mongosh -u root -p \"\$(cat /run/secrets/mongo_root_pw_v1)\" --authenticationDatabase admin --quiet --eval 'print(db.getSiblingDB(\"$d\")[\"$c\"].countDocuments())'") ;;
    *) continue ;;
  esac
  if [ "$got" = "$want" ]; then echo "  OK   $key $got"; else echo "  DIFF $key 덤프 $want / 지금 $got"; bad=1; fi
done < "$DIR/counts.txt"
[ "$bad" = 0 ] && echo "복원 완료: 개수 모두 일치" || { echo "개수가 다른 항목이 있음 → 확인 필요"; exit 1; }

echo
echo "다음 확인 (이 스크립트 밖):"
echo "  worker2 탭: slave 에도 같은 개수가 들어왔는지 (SELECT COUNT(*) FROM scenespot.content 등)"
echo "  worker2 탭: mongo2(SECONDARY) 에도 반영됐는지"
echo "  끝나면 덤프 폴더 삭제: rm -rf $DIR"
