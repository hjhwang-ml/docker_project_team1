#!/usr/bin/env bash
# 테스트 서버에서 스키마(안)와 샘플 데이터를 넣는다. 여러 번 실행해도 결과가 같다(멱등).
#   사용: bash ~/docker_project_team1/dev/db/load_sample.sh   (compose 폴더 기본값 ~/p4-compose)
#         COMPOSE_DIR=/다른/경로 bash load_sample.sh
# 각 DB 컨테이너 안의 클라이언트(mariadb, mongosh, curl)를 쓰므로 서버에 따로 설치할 것이 없다.
# 비밀번호도 컨테이너에 이미 있는 환경변수를 쓰므로 명령줄·기록에 남지 않는다.
set -euo pipefail
DB_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${COMPOSE_DIR:-$HOME/p4-compose}"
dc() { docker compose exec -T "$@"; }

echo "== MariaDB: 스키마 + 샘플"
for f in "$DB_DIR"/mariadb/01_schema.sql "$DB_DIR"/mariadb/03_ui_columns.sql "$DB_DIR"/mariadb/02_sample.sql; do
  dc mariadb sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' < "$f"
done
dc mariadb sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE" -e "
  SELECT (SELECT COUNT(*) FROM contents) contents, (SELECT COUNT(*) FROM locations) locations,
         (SELECT COUNT(*) FROM content_locations) links"'

echo "== MongoDB: raw_contents, raw_locations 샘플"
dc mongo sh -c 'mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" \
  --authenticationDatabase admin "mongodb://localhost:27017/?directConnection=true"' < "$DB_DIR/mongo/sample.js"

echo "== Elasticsearch: 인덱스(별칭 contents, locations) + 샘플"
# Monstache가 붙으면 Mongo → ES 동기화는 Monstache가 한다. 그 전까지 검색을 시험하려고 직접 넣는다.
es() { dc elasticsearch sh -c "curl -s -u \"elastic:\$ELASTIC_PASSWORD\" -H 'Content-Type: application/$1' $2"; }
for idx in contents_v1 locations_v1; do
  out=$(es json "-X PUT localhost:9200/$idx --data-binary @-" < "$DB_DIR/es/$idx.json")
  case "$out" in
    *acknowledged\":true*) echo "  $idx 생성" ;;
    *resource_already_exists*) echo "  $idx 이미 있음" ;;
    *) echo "  $idx 실패: $out"; exit 1 ;;
  esac
done
out=$(es x-ndjson "-X POST 'localhost:9200/_bulk?refresh=true' --data-binary @-" < "$DB_DIR/es/sample.ndjson")
case "$out" in *\"errors\":false*) echo "  bulk 완료" ;; *) echo "  bulk 오류: ${out:0:400}"; exit 1 ;; esac
es json "'localhost:9200/_cat/aliases/contents,locations?v'" < /dev/null

echo "== 앱 캐시 비우기 (예전 결과가 남지 않게)"
dc valkey sh -c 'valkey-cli -a "$VALKEY_PASSWORD" --no-auth-warning --scan --pattern "cache:*" | xargs -r valkey-cli -a "$VALKEY_PASSWORD" --no-auth-warning del' || true
echo "완료"
