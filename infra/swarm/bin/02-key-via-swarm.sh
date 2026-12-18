#!/bin/bash
# SSH 비밀번호를 모르는 노드에 Swarm 경로로 공개키를 설치한다.
#   사용: 02-key-via-swarm.sh <노드이름>        예) 02-key-via-swarm.sh worker1
#
# 원리: 매니저는 이미 그 노드에 컨테이너를 띄울 권한이 있다.
#       노드의 /home/kevin/.ssh 를 bind mount 한 1회용 태스크를 올려
#       authorized_keys 에 공개키 한 줄을 덧붙인다.
#       SSH 비밀번호가 필요 없고, 노드 콘솔에 직접 갈 필요도 없다.
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"

TARGET="${1:-}"
[ -n "$TARGET" ] || { echo "사용: $0 <노드이름>" >&2; exit 2; }
PUB="$HOME/.ssh/id_ed25519.pub"
[ -f "$PUB" ] || { echo "공개키가 없습니다: $PUB  (먼저 00-ssh-setup.sh)" >&2; exit 1; }

docker node inspect "$TARGET" >/dev/null 2>&1 || { echo "Swarm 노드가 아닙니다: $TARGET" >&2; exit 1; }
STATE=$(docker node inspect "$TARGET" --format '{{.Status.State}}')
[ "$STATE" = "ready" ] || { echo "$TARGET 상태가 ready 가 아닙니다: $STATE" >&2; exit 1; }

KEY=$(cat "$PUB")
UID_K=1000; GID_K=1000          # 모든 VM 의 kevin 계정 uid/gid (swarm-manager 에서 확인됨)
IMG="nginx:1.28-alpine"         # 그 노드에 이미 받아져 있는 이미지 → 레지스트리 접근 불필요
SVC="keyinstall-$$"             # $$ = 현재 PID. 이름 충돌 방지

echo "[$TARGET] 1회용 태스크로 공개키 설치"
docker service create --detach --quiet \
  `# --detach 필수. 없으면 CLI 가 서비스 수렴을 기다리는데,` \
  `# restart-condition none 인 1회용 태스크는 Complete 로 끝나 영원히 수렴하지 않는다` \
  --name "$SVC" \
  --constraint "node.hostname == $TARGET" \
  `# ↑ 반드시 그 노드에서만 실행` \
  --restart-condition none \
  `# ↑ 한 번 돌고 끝. 실패해도 재시작하지 않음` \
  --mount type=bind,src=/home/kevin/.ssh,dst=/kssh \
  `# ↑ 노드(호스트)의 .ssh 디렉터리를 컨테이너 안 /kssh 로 연결` \
  --limit-memory 32M \
  "$IMG" \
  sh -c "
set -e
mkdir -p /kssh
touch /kssh/authorized_keys
grep -qxF '$KEY' /kssh/authorized_keys || echo '$KEY' >> /kssh/authorized_keys
# grep -q 조용히, -x 줄 전체 일치, -F 정규식 아닌 문자열 그대로 → 중복 추가 방지
chmod 700 /kssh
chmod 600 /kssh/authorized_keys
chown -R $UID_K:$GID_K /kssh
# sshd 는 소유자/권한이 느슨하면 authorized_keys 를 무시한다
echo INSTALLED
wc -l < /kssh/authorized_keys
" >/dev/null 2>&1

echo "  태스크 완료 대기…"
for i in $(seq 1 30); do
  st=$(docker service ps "$SVC" --format '{{.CurrentState}}' 2>/dev/null | head -1)
  case "$st" in Complete*|Failed*|Shutdown*|Rejected*) break ;; esac
  sleep 1
done
echo "  상태: ${st:-불명}"
echo "--- 태스크 로그 ---"
docker service logs "$SVC" 2>&1 | sed 's/^/  /' | head -20
docker service rm "$SVC" >/dev/null 2>&1

# 검증
echo
ADDR=$(echo "$NODES" | awk -v n="$TARGET" '$1==n{print $2}')
if [ -n "$ADDR" ] && [ "$ADDR" != "local" ]; then
  if out=$(ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_USER@$ADDR" hostname 2>&1); then
    echo "검증 OK → $out (비밀번호 없이 접속됨)"
  else
    echo "검증 실패: $out"
    echo "  확인해볼 것: 노드의 sshd_config 에 PubkeyAuthentication no 또는 AllowUsers 제한이 있는지"
  fi
fi
