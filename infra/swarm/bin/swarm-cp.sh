#!/bin/bash
# 파일 하나를 전 노드의 같은 경로로 복사한다.
#   사용: swarm-cp.sh <로컬파일 절대경로> [원격 디렉터리]
#   예:   swarm-cp.sh /home/kevin/harbor-ca.crt /home/kevin
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"

SRC="${1:-}"; DST="${2:-/home/kevin}"
[ -f "$SRC" ] || { echo "파일이 없습니다: $SRC" >&2; exit 2; }

echo "$NODES" | while read -r name addr; do
  [ -n "${name:-}" ] || continue
  case "$name" in \#*) continue ;; esac
  [ "$addr" = "local" ] && { printf '%-15s 건너뜀 (원본 위치)\n' "$name"; continue; }
  if scp -q -o BatchMode=yes -o ConnectTimeout=5 "$SRC" "$SSH_USER@$addr:$DST/"; then
    printf '%-15s OK  → %s:%s/%s\n' "$name" "$addr" "$DST" "$(basename "$SRC")"
  else
    printf '%-15s 실패\n' "$name"
  fi
done
