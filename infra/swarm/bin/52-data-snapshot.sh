#!/usr/bin/env bash
# 데이터 개수 스냅숏: 내리기 전·올린 뒤 비교로 "데이터 유지"를 확인
# 사용: bin/52-data-snapshot.sh > /tmp/before.txt  →  (내리기·올리기)  →  bin/52-data-snapshot.sh > /tmp/after.txt  →  diff
set -uo pipefail

echo "## MariaDB (master) 테이블별 행 수"
# 1단계: 테이블 목록으로 "SELECT '테이블', COUNT(*) FROM 테이블 UNION ALL ..." 쿼리를 만들고 2단계: 그 쿼리를 실행
Q=$(ssh kevin@192.168.0.211 'docker exec -i $(docker ps -q -f name=db_mariadb-master) sh -c "mariadb -uroot -p\"\$(cat /run/secrets/mariadb_root_pw_v1)\" -N scenespot"' 2>/dev/null <<'SQL'
SET SESSION group_concat_max_len = 100000;
SELECT CONCAT(GROUP_CONCAT(CONCAT('SELECT ''', table_name, ''', COUNT(*) FROM `', table_name, '`') ORDER BY table_name SEPARATOR ' UNION ALL '), ';')
FROM information_schema.tables WHERE table_schema = 'scenespot';
SQL
)
echo "$Q" | ssh kevin@192.168.0.211 'docker exec -i $(docker ps -q -f name=db_mariadb-master) sh -c "mariadb -uroot -p\"\$(cat /run/secrets/mariadb_root_pw_v1)\" -N scenespot"' 2>/dev/null

echo "## Mongo 컬렉션별 문서 수"
ssh kevin@192.168.0.211 'docker exec -i $(docker ps -q -f name=db_mongo1) sh -c "mongosh --quiet -u root -p \"\$(cat /run/secrets/mongo_root_pw_v1)\" --authenticationDatabase admin"' 2>/dev/null <<'JS' | grep -v '>'
for (const d of ["scenespot_raw", "scenespot_search"]) { const x = db.getSiblingDB(d); x.getCollectionNames().sort().forEach(c => print(d + "." + c + " " + x[c].countDocuments())); }
JS

echo "## Elasticsearch 인덱스 문서 수"
ssh kevin@192.168.0.213 'docker exec $(docker ps -q -f name=db_elasticsearch) sh -c "curl -s -u elastic:\$(cat /run/secrets/elastic_password_v1) \"localhost:9200/_cat/indices?h=index,docs.count&s=index\""' 2>/dev/null
