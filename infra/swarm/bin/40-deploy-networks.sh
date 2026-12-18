#!/usr/bin/env bash
# 오버레이 네트워크 3개를 만든다. 이미 있으면 설정이 같은지 대조만 한다.
#
# 설계 의도:
#   frontend   HAProxy ↔ 프론트 ↔ 백엔드가 만나는 망
#   backend    백엔드 ↔ DB. internal=true 라 외부로 나갈 수 없다
#   monitoring 메트릭 수집 전용. attachable=true 라 스웜 서비스가 아닌
#              일반 컨테이너(팀장님의 Prometheus 등)도 붙을 수 있다
#   ingress    스웜이 자동 생성하므로 여기서 만들지 않는다
#
# 중요: internal 과 subnet 은 만든 뒤 바꿀 수 없다.
#       바꾸려면 네트워크를 지우고 그 망을 쓰는 서비스를 전부 다시 만들어야 한다.
#
# 사용:
#   bin/40-deploy-networks.sh          현재 상태만 보여준다
#   bin/40-deploy-networks.sh --apply  없는 것만 만든다
set -euo pipefail
cd "$(dirname "$0")/.."
. bin/deploy.env

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

docker node ls >/dev/null 2>&1 || { echo "스웜 매니저에서 실행하세요."; exit 1; }

# 이름|서브넷|internal|attachable
SPEC="
$NET_FRONTEND|$SUBNET_FRONTEND|false|false
$NET_BACKEND|$SUBNET_BACKEND|true|false
$NET_MONITORING|$SUBNET_MONITORING|false|false
tools|10.200.4.0/24|true|false
"

echo "$SPEC" | while IFS='|' read -r name subnet internal attachable; do
  [ -n "${name:-}" ] || continue

  if docker network inspect "$name" >/dev/null 2>&1; then
    cur_subnet="$(docker network inspect "$name" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')"
    cur_internal="$(docker network inspect "$name" --format '{{.Internal}}')"
    cur_attach="$(docker network inspect "$name" --format '{{.Attachable}}')"

    if [ "$cur_subnet" = "$subnet" ] && [ "$cur_internal" = "$internal" ] && [ "$cur_attach" = "$attachable" ]; then
      printf '%-12s 있음 — 설정 일치\n' "$name"
    else
      printf '%-12s **불일치** 현재 subnet=%s internal=%s attachable=%s\n' \
             "$name" "$cur_subnet" "$cur_internal" "$cur_attach"
      printf '%-12s          목표 subnet=%s internal=%s attachable=%s\n' \
             "" "$subnet" "$internal" "$attachable"
      echo "             → 바꾸려면 네트워크를 지우고 쓰는 서비스를 전부 재생성해야 한다"
    fi
    continue
  fi

  if [ "$APPLY" = "1" ]; then
    opts="--driver overlay --subnet $subnet"
    [ "$internal"   = "true" ] && opts="$opts --internal"
    [ "$attachable" = "true" ] && opts="$opts --attachable"
    # shellcheck disable=SC2086
    docker network create $opts "$name" >/dev/null
    printf '%-12s 생성함 (%s internal=%s attachable=%s)\n' "$name" "$subnet" "$internal" "$attachable"
  else
    printf '%-12s 없음 — 생성 필요 (--apply)\n' "$name"
  fi
done

echo
echo "=== 현재 오버레이 ==="
for n in $NET_FRONTEND $NET_BACKEND $NET_MONITORING ingress; do
  docker network inspect "$n" >/dev/null 2>&1 || { printf '  %-12s (없음)\n' "$n"; continue; }
  printf '  %-12s subnet=%-16s internal=%-6s attachable=%s\n' "$n" \
    "$(docker network inspect "$n" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')" \
    "$(docker network inspect "$n" --format '{{.Internal}}')" \
    "$(docker network inspect "$n" --format '{{.Attachable}}')"
done
