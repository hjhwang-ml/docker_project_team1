#!/bin/bash
# 시점 복구(PITR) 리허설 (worker2 에서 root 로 실행)
#   ① 최신 로컬 MariaDB 덤프를 "망 없는 임시 컨테이너"에 복원
#   ② 덤프 머리의 GTID(gtid_slave_pos) 다음부터 master binlog 사본(NFS)을 이어서 적용
#   ③ 테이블별 행 수 출력 → 매니저에서 운영 스냅숏(52)과 diff
#   운영 DB·스웜 서비스·망·데이터 폴더는 건드리지 않음 (끝나면 임시 컨테이너·익명 볼륨 삭제)
# 실행(매니저): ssh kevin@192.168.0.212 'sudo bash ~/54-pitr-test.sh' > ~/r1216-pitr.txt
set -uo pipefail

# 스웜은 이미지를 다이제스트로 받아 두므로 운영 컨테이너의 이미지 ID 를 그대로 씀
IMG_M=$(docker inspect -f '{{.Image}}' "$(docker ps -q -f name=db_mariadb-slave | head -1)" 2>/dev/null)
[ -n "$IMG_M" ] || { echo "운영 slave 컨테이너 이미지 ID 를 못 찾음" >&2; exit 1; }
M=$(ls -t /BACKUP/scenespot/mariadb/mariadb_*.sql.gz 2>/dev/null | head -1)
BL=/NFSBACKUP/mariadb/binlog/worker1             # master(worker1) binlog 사본 (backup:/NFS/db)
[ -n "$M" ] || { echo "덤프 파일 없음" >&2; exit 1; }
ls "$BL"/mysql-bin.0* >/dev/null 2>&1 || { echo "binlog 사본 없음: $BL" >&2; exit 1; }

# 덤프에 주석으로 적힌 GTID 위치 (예: -- SET GLOBAL gtid_slave_pos='0-1-1234';)
#   덤프 안에는 mysql.gtid_slave_pos 표, 도움말 표(help_topic) 본문에도 같은 글자가 있으므로
#   "줄 맨 앞"이 SET GLOBAL(주석이면 -- SET GLOBAL)인 줄만 집고, 값이 도메인-서버-번호 형식일 때만 받음
GTID=$(zcat "$M" | grep -m1 -E "^(-- )?SET GLOBAL gtid_slave_pos=" | sed -nE "s/.*gtid_slave_pos='([0-9]+-[0-9]+-[0-9]+)'.*/\1/p")
[ -n "$GTID" ] || { echo "덤프에서 GTID 를 못 찾음" >&2; exit 1; }
echo "덤프: $M" >&2
echo "덤프 시점 GTID: $GTID → 이 다음 트랜잭션부터 binlog 적용" >&2

cleanup() { docker rm -fv rt-pitr >/dev/null 2>&1; }
trap cleanup EXIT
cleanup

docker run -d --name rt-pitr --network none --memory 768m \
  -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 "$IMG_M" >/dev/null || { echo "임시 컨테이너 실패" >&2; exit 1; }
ok=0
for i in $(seq 90); do
  # grep -q 는 pipefail 에서 SIGPIPE 로 실패 처리될 수 있어 grep -c 사용
  if [ "$(docker logs rt-pitr 2>&1 | grep -c 'init process done')" -ge 1 ] \
     && docker exec rt-pitr mariadb-admin ping --silent >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || { echo "임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-pitr >&2; exit 1; }

# binlog 사본을 임시 컨테이너 안으로 복사 (NFS 원본은 읽기만)
docker exec -u root rt-pitr mkdir -p /tmp/bl
docker cp "$BL"/. rt-pitr:/tmp/bl/ >/dev/null || { echo "binlog 복사 실패" >&2; exit 1; }
echo "적용할 binlog: $(docker exec rt-pitr sh -c 'ls /tmp/bl/mysql-bin.0* | xargs -n1 basename | tr "\n" " "')" >&2

s=$(date +%s)
echo "## MariaDB (master) 테이블별 행 수"
# 덤프 복원 → binlog 적용 → 행 수 세기를 한 접속에서 실행
#   (덤프가 mysql.* 계정 표까지 덮어쓰므로 접속을 새로 열지 않음)
#   binlog 는 파일 순서대로 모두 넘기고, --start-position=GTID 가 덤프 이후 트랜잭션만 골라냄
{ zcat "$M"
  docker exec -u root rt-pitr sh -c "mariadb-binlog --start-position='$GTID' /tmp/bl/mysql-bin.0*"
  cat <<'SQL'
SET SESSION group_concat_max_len = 100000;
SELECT GROUP_CONCAT(CONCAT('SELECT ''', table_name, ''', COUNT(*) FROM scenespot.`', table_name, '`') ORDER BY table_name SEPARATOR ' UNION ALL ')
  INTO @q FROM information_schema.tables WHERE table_schema = 'scenespot';
PREPARE s FROM @q;
EXECUTE s;
SQL
} | docker exec -i rt-pitr mariadb -uroot -N || { echo "복원·적용 실패" >&2; exit 1; }
echo "덤프 복원 + binlog 적용 + 집계 $(( $(date +%s) - s ))초" >&2
