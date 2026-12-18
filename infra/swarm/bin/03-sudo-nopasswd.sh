#!/bin/bash
# kevin 에게 sudo NOPASSWD 를 부여한다. Swarm 경로를 쓰므로 비밀번호가 전혀 필요 없다.
#   사용: 03-sudo-nopasswd.sh <노드…>        예) 03-sudo-nopasswd.sh worker1
#         03-sudo-nopasswd.sh --all          전 노드
#         03-sudo-nopasswd.sh --undo <노드…> 되돌리기
#
# 근거: kevin 은 이미 모든 노드에서 docker 그룹이다. docker 그룹은 호스트 경로를
#       컨테이너에 마운트할 수 있으므로 사실상 root 와 동등하다.
#       따라서 sudo 비밀번호는 보안 경계가 아니라 자동화를 막는 마찰일 뿐이다.
#       (되돌리려면 --undo. 파일 한 장만 지우면 원상복구된다.)
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"

SUDOFILE="90-scenespot-kevin"
IMG="nginx:1.28-alpine"     # 각 노드에 이미 있는 이미지 → 레지스트리 접근 불필요
UNDO=no

case "${1:-}" in
  --undo) UNDO=yes; shift ;;
esac
if [ "${1:-}" = "--all" ]; then
  TARGETS=$(echo "$NODES" | awk 'NF && $1 !~ /^#/ {print $1}' | tr '\n' ' ')
else
  TARGETS="$*"
fi
[ -n "${TARGETS// /}" ] || { echo "사용: $0 [--undo] <노드…> | --all" >&2; exit 2; }

for T in $TARGETS; do
  docker node inspect "$T" >/dev/null 2>&1 || { echo "[$T] Swarm 노드가 아님 — 건너뜀"; continue; }
  SVC="sudofix-$$-$T"

  if [ "$UNDO" = yes ]; then
    REMOTE="rm -f /sd/$SUDOFILE && echo REMOVED || echo 'NOTHING TO REMOVE'"
    echo "[$T] NOPASSWD 제거"
  else
    REMOTE="printf 'kevin ALL=(ALL) NOPASSWD:ALL\n' > /sd/$SUDOFILE
chmod 0440 /sd/$SUDOFILE
chown 0:0 /sd/$SUDOFILE
# sudo 는 소유자가 root 가 아니거나 권한이 느슨하면 파일을 거부한다
echo INSTALLED; cat /sd/$SUDOFILE"
    echo "[$T] NOPASSWD 설치"
  fi

  docker service create --detach --quiet \
    `# detach 없으면 1회용 태스크가 수렴하지 않아 CLI 가 멈춘다` \
    --name "$SVC" \
    --constraint "node.hostname == $T" \
    --restart-condition none \
    --mount type=bind,src=/etc/sudoers.d,dst=/sd \
    `# sudoers.d 디렉터리 하나만 마운트. 루트 전체를 붙이지 않는다` \
    --limit-memory 32M \
    "$IMG" sh -c "set -e; $REMOTE" >/dev/null 2>&1 || { echo "  서비스 생성 실패"; continue; }

  for i in $(seq 1 30); do
    st=$(docker service ps "$SVC" --format '{{.CurrentState}}' 2>/dev/null | head -1)
    case "$st" in Complete*|Failed*|Shutdown*|Rejected*) break ;; esac
    sleep 1
  done
  docker service logs "$SVC" 2>&1 | sed 's/^.*| /  /' | head -5
  docker service rm "$SVC" >/dev/null 2>&1
done

echo; echo "===== 검증 (sudo -n = 비밀번호 없이 시도) ====="
echo "$NODES" | while read -r name addr; do
  [ -n "${name:-}" ] || continue
  case "$name" in \#*) continue ;; esac
  echo " $TARGETS " | grep -q " $name " || continue
  printf '%-15s ' "$name"
  if [ "$addr" = "local" ]; then
    sudo -n true 2>/dev/null && echo "sudo 무인 OK" || echo "비밀번호 필요"
  else
    ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_USER@$addr" 'sudo -n true' 2>/dev/null \
      && echo "sudo 무인 OK" || echo "비밀번호 필요"
  fi
done
