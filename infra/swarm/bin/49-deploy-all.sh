#!/usr/bin/env bash
# 전체를 순서대로 복원한다. 의존성 때문에 순서를 바꾸면 실패한다.
#
#   ① 노드 라벨    서비스의 배치 제약이 라벨을 쓴다. 없으면 영원히 Pending
#   ② 네트워크     서비스가 붙을 망이 먼저 있어야 한다
#   ③ secret/config 서비스 생성 시점에 이미 존재해야 한다
#   ④ 스택 7개     bin/50-stack-up.sh (모니터링 → DB → 앱 → 입구, 단계마다 준비 확인)
#
# 12-16 변경: 42~44(docker service create 로 be-*·front·haproxy 를 스택 밖에 만들던 방식)를
#            빼고 스택 배포(50)로 바꿈. 지금 구성은 전부 스택이라, 42~44 를 돌리면
#            스택 서비스와 같은 별칭(be-user 등)의 서비스가 하나 더 생기고 haproxy 는 80/443 충돌.
#            42~44 는 bin/obsolete-1210/ 으로 옮김.
#
# 이 스크립트가 못 하는 것:
#   · 스웜 자체를 만드는 것 (docker swarm init / join). 토큰이 매번 새로 나온다
#   · secret 의 "값". 41 스크립트가 --from 디렉터리에서 읽거나 사람에게 묻는다
#   · DB 데이터. 그건 백업에서 복원한다
#
# 사용:
#   bin/49-deploy-all.sh                      무엇을 할지만 보여준다 (아무것도 안 바꿈)
#   bin/49-deploy-all.sh --apply              실제로 복원한다
#   bin/49-deploy-all.sh --apply --from ~/restore   비밀값을 디렉터리에서 읽는다
set -euo pipefail
cd "$(dirname "$0")/.."

APPLY=""; FROM=()
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY="--apply" ;;
    --from)  shift; FROM=(--from "${1:-}") ;;
    *) echo "모르는 옵션: $1"; exit 1 ;;
  esac
  shift
done

docker node ls >/dev/null 2>&1 || {
  cat <<'TXT'
스웜이 없습니다. 먼저 클러스터를 만들어야 합니다.

  [swarm-manager]
    docker swarm init --advertise-addr 192.168.0.210 \
      --default-addr-pool 10.200.0.0/20 --default-addr-pool-mask-length 24
    docker swarm join-token worker        ← 여기서 나온 명령을 각 워커에서 실행

  [worker1 / worker2 / worker3 / worker4]
    docker swarm join --token <토큰> --advertise-addr 192.168.0.21x 192.168.0.210:2377

  주의: 두 PC 를 잇는 망은 LAN(192.168.0.0/24) 하나뿐이다 (host-only 56·57 은 PC 마다 따로).
        그래서 advertise·join 모두 LAN 주소. 주소 풀을 빼먹으면 ingress 가 10.0.0.0/24 로 생긴다.
TXT
  exit 1
}

step() { echo; echo "##################### $1 #####################"; }

step "① 노드 라벨"
bash bin/39-node-labels.sh $APPLY

step "② 오버레이 네트워크"
bash bin/40-deploy-networks.sh $APPLY

step "③ secret / config"
bash bin/41-deploy-secrets.sh $APPLY "${FROM[@]}"

step "④ 스택 7개 (bin/50-stack-up.sh)"
if [ -n "$APPLY" ]; then
  bash bin/50-stack-up.sh || { echo "스택 배포 실패 — 위 FAIL 줄 확인"; exit 1; }
else
  echo "  --apply 때 실행: monitoring → mon-agent → db → data-app → db-monitor → app → edge"
  echo "  주의: DB 데이터(/DATA)는 백업에서 먼저 복원해 둔다 (빈 폴더면 빈 DB 로 뜸)"
fi

step "전체 상태"
docker service ls

cat <<'TXT'

=== 복원 후 확인 ===
  curl -sk -o /dev/null -w 'SPA       → %{http_code}  (200 기대)\n' https://192.168.0.210/
  curl -sk            -w 'config.js : %{http_code}\n' -o /dev/null https://192.168.0.210/config.js
  curl -sk -o /dev/null -w '없는 API  → %{http_code}  (404 기대)\n' https://192.168.0.210/api/nope
  curl -sk https://192.168.0.210/api/health/content; echo
      ↑ DB 가 없으면 503 + 저장소별 fail 이 정상. 502 면 프론트→백엔드가 끊긴 것

  분산 확인:
  for i in $(seq 1 60); do curl -sk -o /dev/null https://192.168.0.210/api/docs/content; done
  docker service logs app_be-content --since 2m --no-task-ids 2>&1 \
    | grep -oE 'app_be-content\.[0-9]+' | sort | uniq -c
TXT
