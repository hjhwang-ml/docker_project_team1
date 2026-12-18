#!/bin/bash
# 백업 복구 리허설 (worker2 에서 root 로 실행)
#   최신 로컬 덤프(MariaDB 전체, Mongo scenespot_raw)를 "망 없는 임시 컨테이너"에 복원 → 행·문서 수 출력 → 임시 컨테이너 삭제
#   운영 DB·스웜 서비스·망·데이터 폴더는 건드리지 않음 (--network none, 익명 볼륨은 끝날 때 같이 삭제)
#   출력 형식은 52-data-snapshot.sh 와 같음 → 매니저에서 스냅숏과 diff
# 실행(매니저): ssh kevin@192.168.0.212 'sudo bash ~/53-restore-test.sh' > ~/r1216-restore.txt
set -uo pipefail

# 스웜은 이미지를 태그가 아니라 다이제스트로 받아 두므로 태그 이름으로는 로컬에서 못 찾음
# → 지금 이 노드에서 돌고 있는 컨테이너의 이미지 ID 를 그대로 씀 (운영과 완전히 같은 이미지, 하버 접속 불필요)
img_of() { docker inspect -f '{{.Image}}' "$(docker ps -q -f name="$1" | head -1)" 2>/dev/null; }
IMG_M=$(img_of db_mariadb-slave)
IMG_G=$(img_of db_mongo)
[ -n "$IMG_M" ] && [ -n "$IMG_G" ] || { echo "운영 컨테이너 이미지 ID 를 못 찾음" >&2; exit 1; }
DIR=${1:-/BACKUP/scenespot}
M=$(ls -t "$DIR"/mariadb/mariadb_*.sql.gz 2>/dev/null | head -1)
G=$(ls -t "$DIR"/mongo/mongo-raw_*.archive.gz 2>/dev/null | head -1)
[ -n "$M" ] && [ -n "$G" ] || { echo "덤프 파일 없음" >&2; exit 1; }
echo "복원 대상: $M" >&2
echo "복원 대상: $G" >&2

cleanup() { docker rm -fv rt-mariadb rt-mongo >/dev/null 2>&1; }   # -v: 익명 볼륨까지 삭제
trap cleanup EXIT
cleanup                                            # 지난 시험의 잔여물 제거

# ───── MariaDB ─────
# 망이 없는 임시 컨테이너라 root 비밀번호 없이 띄움 (밖에서 접속할 길이 없음, 끝나면 삭제)
docker run -d --name rt-mariadb --network none --memory 768m \
  -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 "$IMG_M" >/dev/null || { echo "MariaDB 임시 컨테이너 실패" >&2; exit 1; }
# 이미지 시작 스크립트는 초기화용 서버를 한 번 띄웠다 내린 뒤 진짜 서버를 띄움 → 초기화 완료 문구 뒤에 응답 확인
ok=0
for i in $(seq 90); do
  # grep -q 는 찾자마자 끝나 docker logs 가 SIGPIPE 로 실패 처리됨(pipefail) → grep -c 로 끝까지 읽음
  if [ "$(docker logs rt-mariadb 2>&1 | grep -c 'init process done')" -ge 1 ] \
     && docker exec rt-mariadb mariadb-admin ping --silent >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || { echo "MariaDB 임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-mariadb >&2; exit 1; }

s=$(date +%s)
echo "## MariaDB (master) 테이블별 행 수"
# 덤프 복원과 행 수 세기를 한 접속에서 실행 (덤프가 mysql.* 계정 표까지 덮어쓰므로 접속을 새로 열지 않음)
{ zcat "$M"; cat <<'SQL'
SET SESSION group_concat_max_len = 100000;
SELECT GROUP_CONCAT(CONCAT('SELECT ''', table_name, ''', COUNT(*) FROM scenespot.`', table_name, '`') ORDER BY table_name SEPARATOR ' UNION ALL ')
  INTO @q FROM information_schema.tables WHERE table_schema = 'scenespot';
PREPARE s FROM @q;
EXECUTE s;
SQL
} | docker exec -i rt-mariadb mariadb -uroot -N || { echo "MariaDB 복원 실패" >&2; exit 1; }
echo "MariaDB 복원+집계 $(( $(date +%s) - s ))초" >&2

# ───── Mongo ─────
# 이미지 기본 실행은 레플리카셋·keyfile·인증을 켜므로, mongod 를 직접 실행해 단독·인증 없음·자기 자신(127.0.0.1)만 열고 띄움
docker run -d --name rt-mongo --network none --memory 768m \
  --entrypoint mongod "$IMG_G" --bind_ip 127.0.0.1 --wiredTigerCacheSizeGB 0.25 >/dev/null || { echo "Mongo 임시 컨테이너 실패" >&2; exit 1; }
ok=0
for i in $(seq 60); do
  [ "$(docker exec rt-mongo mongosh --quiet --eval 'db.runCommand({ping: 1}).ok' 2>/dev/null)" = 1 ] && { ok=1; break; }
  sleep 2
done
[ "$ok" = 1 ] || { echo "Mongo 임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-mongo >&2; exit 1; }

s=$(date +%s)
# --archive 뒤에 파일 이름이 없으면 표준입력에서 읽음. --gzip: 아카이브 전체가 gzip 으로 감싸져 있음
docker exec -i rt-mongo mongorestore --quiet --archive --gzip < "$G" || { echo "Mongo 복원 실패" >&2; exit 1; }
echo "## Mongo 컬렉션별 문서 수"
docker exec rt-mongo mongosh --quiet --eval 'const x = db.getSiblingDB("scenespot_raw"); x.getCollectionNames().sort().forEach(c => print("scenespot_raw." + c + " " + x[c].countDocuments()))'
echo "Mongo 복원+집계 $(( $(date +%s) - s ))초" >&2
