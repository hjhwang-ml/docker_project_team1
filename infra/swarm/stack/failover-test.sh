#!/bin/sh
# MariaDB 장애 전환 시험: 1번 중지 → 2번 승격 확인 → 1번 복구 → 1번을 다시 master로
set -u
mx() { ssh worker4 "docker exec \$(docker ps -qf name=maxscale_proxy) maxctrl $*"; }
col() { mx --tsv list servers | awk -F'\t' -v s="$1" -v c="$2" '$1==s {print $c}'; }  # c=5 상태, 6 GTID

echo "== 시작 $(date +%T)"; mx list servers

echo "== 1번 중지 $(date +%T)"
docker service scale db_mariadb-master=0
sleep 60

echo "== 60초 후 $(date +%T)"; mx list servers
case "$(col mariadb-slave 5)" in
  *Master*) echo "OK: 2번이 master로 승격됨" ;;
  *)        echo "경고: 2번이 승격되지 않음. 1번을 다시 올리고 종료"
            docker service scale db_mariadb-master=1
            exit 1 ;;
esac

echo "== 1번 복구 $(date +%T)"
docker service scale db_mariadb-master=1

i=0
while [ $i -lt 36 ]; do
  S=$(col mariadb 5); G1=$(col mariadb 6); G2=$(col mariadb-slave 6)
  echo "  $(date +%T) 1번=[$S] GTID $G1 / $G2"
  case "$S" in *Slave*Running*) [ "$G1" = "$G2" ] && break ;; esac
  sleep 5; i=$((i+1))
done
if [ $i -ge 36 ]; then
  echo "실패: 1번이 3분 안에 slave로 붙지 않음. switchover 하지 않음"
  mx list servers; exit 1
fi

if [ "${SKIP_SWITCHOVER:-0}" = "1" ]; then
  echo "== switchover 생략 (역할이 바뀐 채로 둠)"; mx list servers; exit 0
fi

echo "== 1번을 master로 되돌림 $(date +%T)"
mx call command mariadbmon switchover Monitor mariadb mariadb-slave

echo "== 결과 $(date +%T)"; mx list servers
