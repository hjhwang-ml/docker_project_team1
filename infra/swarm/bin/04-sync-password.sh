#!/bin/bash
# kevin 계정 비밀번호를 지정한 노드에 통일한다. (NOPASSWD sudo 가 이미 있어야 함)
#   사용: 04-sync-password.sh worker1
#         04-sync-password.sh --all
# 비밀번호는 화면에 찍히지 않고, 명령줄·셸 히스토리에도 남지 않는다 (stdin 전달).
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"

if [ "${1:-}" = "--all" ]; then
  TARGETS=$(echo "$NODES" | awk 'NF && $1 !~ /^#/ {print $1}' | tr '\n' ' ')
else
  TARGETS="$*"
fi
[ -n "${TARGETS// /}" ] || { echo "사용: $0 <노드…> | --all" >&2; exit 2; }

printf '새 비밀번호 (화면에 안 보임): '; read -rs P1; echo
printf '확인: ';                        read -rs P2; echo
[ "$P1" = "$P2" ] || { echo "두 값이 다릅니다." >&2; exit 2; }
[ -n "$P1" ]      || { echo "비었습니다." >&2; exit 2; }

for T in $TARGETS; do
  ADDR=$(echo "$NODES" | awk -v n="$T" '$1==n{print $2}')
  [ -n "$ADDR" ] || { echo "[$T] nodes.env 에 없음 — 건너뜀"; continue; }
  printf '%-15s ' "$T"
  if [ "$ADDR" = "local" ]; then
    printf 'kevin:%s\n' "$P1" | sudo -n chpasswd && echo "변경 완료" || echo "실패"
  else
    printf 'kevin:%s\n' "$P1" | ssh -o BatchMode=yes "$SSH_USER@$ADDR" 'sudo -n chpasswd' \
      && echo "변경 완료" || echo "실패"
  fi
  # chpasswd 는 "사용자:비밀번호" 를 stdin 으로 받는다. 호스트의 기본 해시 방식($6$ 등)을 그대로 쓴다.
done
unset P1 P2

echo; echo "===== 검증 (P = 사용 가능한 비밀번호 설정됨) ====="
for T in $TARGETS; do
  ADDR=$(echo "$NODES" | awk -v n="$T" '$1==n{print $2}')
  printf '%-15s ' "$T"
  if [ "$ADDR" = "local" ]; then sudo -n passwd -S kevin
  else ssh -o BatchMode=yes "$SSH_USER@$ADDR" 'sudo -n passwd -S kevin'; fi
done
