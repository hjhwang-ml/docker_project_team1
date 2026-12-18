#!/usr/bin/env bash
# 노드 라벨을 deploy.env 의 NODE_ROLES 대로 맞춘다.
#
# 왜 필요한가:
#   모든 서비스가 --constraint 'node.labels.role == ...' 로 배치된다.
#   라벨이 없으면 서비스가 "배치할 노드가 없다"며 영원히 Pending 에 머문다.
#   클러스터를 다시 만들면 라벨은 사라지므로 서비스보다 먼저 복원해야 한다.
#
# 사용:
#   bin/39-node-labels.sh          현재 상태만 보여준다 (아무것도 안 바꾼다)
#   bin/39-node-labels.sh --apply  실제로 적용한다
set -euo pipefail
cd "$(dirname "$0")/.."
. bin/deploy.env

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

docker node ls >/dev/null 2>&1 || { echo "스웜 매니저에서 실행하세요."; exit 1; }

echo "=== 노드 라벨 ==="
printf '%-15s %-10s %-10s %s\n' "노드" "현재" "목표" "동작"
echo "$NODE_ROLES" | while read -r line; do
  [ -n "${line:-}" ] || continue
  host="${line%%=*}"; want="${line##*=}"

  if ! docker node inspect "$host" >/dev/null 2>&1; then
    printf '%-15s %-10s %-10s %s\n' "$host" "-" "$want" "노드 없음 — 건너뜀"
    continue
  fi

  now="$(docker node inspect "$host" --format '{{index .Spec.Labels "role"}}')"
  now="${now:--}"

  if [ "$now" = "$want" ]; then
    printf '%-15s %-10s %-10s %s\n' "$host" "$now" "$want" "일치"
  elif [ "$APPLY" = "1" ]; then
    docker node update --label-add "role=$want" "$host" >/dev/null
    printf '%-15s %-10s %-10s %s\n' "$host" "$now" "$want" "적용함"
  else
    printf '%-15s %-10s %-10s %s\n' "$host" "$now" "$want" "변경 필요 (--apply)"
  fi
done

echo
echo "=== DB 고정 라벨 ==="
printf '%-15s %-16s %-8s %-8s %s\n' "노드" "라벨" "현재" "목표" "동작"
echo "${NODE_DB_LABELS:-}" | while read -r host kv; do
  [ -n "${host:-}" ] || continue
  key="${kv%%=*}"; want="${kv#*=}"
  if ! docker node inspect "$host" >/dev/null 2>&1; then
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "-" "$want" "노드 없음 — 건너뜀"
    continue
  fi
  now="$(docker node inspect "$host" --format "{{index .Spec.Labels \"$key\"}}")"
  now="${now:--}"
  if [ "$now" = "$want" ]; then
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "일치"
  elif [ "$APPLY" = "1" ]; then
    docker node update --label-add "$key=$want" "$host" >/dev/null
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "적용함"
  else
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "변경 필요 (--apply)"
  fi
done
echo
echo "=== 적용 후 상태 ==="
docker node ls --format 'table {{.Hostname}}\t{{.Status}}\t{{.ManagerStatus}}'
for line in $NODE_ROLES; do
  host="${line%%=*}"
  docker node inspect "$host" >/dev/null 2>&1 || continue
  printf '  %-15s %s\n' "$host" "$(docker node inspect "$host" --format '{{range $k,$v := .Spec.Labels}}{{$k}}={{$v}} {{end}}')"
done
