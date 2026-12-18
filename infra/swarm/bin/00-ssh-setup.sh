#!/bin/bash
# kevin 사용자 SSH 키를 만들고 전 노드에 배포한다.
# 노드마다 비밀번호를 "한 번씩만" 입력하면, 이후 모든 스크립트가 무인 실행된다.
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"

KEY="$HOME/.ssh/id_ed25519"

# 1) 키 쌍 생성 (이미 있으면 건너뜀)
if [ -f "$KEY" ]; then
  echo "[건너뜀] 키가 이미 있습니다: $KEY"
else
  echo "[생성] ed25519 키 쌍"
  ssh-keygen -t ed25519 -f "$KEY" -N "" -C "kevin@swarm-manager"
  # -t ed25519 : 짧고 빠른 최신 방식 (RSA보다 권장)
  # -f 절대경로 : 개인키 경로. 공개키는 같은 이름 + .pub
  # -N ""      : 암구호 없음. 무인 자동화가 목적이므로 비움
  # -C         : 주석. 어느 장비의 키인지 식별용
fi
ssh-keygen -lf "$KEY.pub"

# 2) 자기 자신에게도 등록 (local 실행 경로와 ssh 경로를 통일)
mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys"; chmod 600 "$HOME/.ssh/authorized_keys"
grep -qxF "$(cat "$KEY.pub")" "$HOME/.ssh/authorized_keys" \
  || cat "$KEY.pub" >> "$HOME/.ssh/authorized_keys"

# 3) 원격 노드에 배포
echo "$NODES" | while read -r name addr; do
  [ -n "${name:-}" ] || continue
  [ "$addr" = "local" ] && continue
  case "$name" in \#*) continue ;; esac

  if ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_USER@$addr" true 2>/dev/null; then
    echo "[건너뜀] $name ($addr) — 이미 키로 접속됨"
    continue
  fi
  echo "--- $name ($addr) : kevin 비밀번호를 입력하세요 ---"
  ssh-copy-id -i "$KEY.pub" -o StrictHostKeyChecking=accept-new "$SSH_USER@$addr"
  # ssh-copy-id : 공개키를 원격 ~/.ssh/authorized_keys 에 추가 (권한까지 알아서 맞춤)
  # accept-new  : 처음 보는 호스트키는 자동 수락, 바뀐 키는 거부 (yes 보다 안전)
done

# 4) 검증 — 비밀번호 없이 전부 응답해야 성공
echo; echo "===== 무인 접속 검증 ====="
echo "$NODES" | while read -r name addr; do
  [ -n "${name:-}" ] || continue
  case "$name" in \#*) continue ;; esac
  if [ "$addr" = "local" ]; then printf '%-15s OK (로컬)\n' "$name"; continue; fi
  if out=$(ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_USER@$addr" hostname 2>&1); then
    printf '%-15s OK  → %s\n' "$name" "$out"
  else
    printf '%-15s 실패: %s\n' "$name" "$out"
  fi
done
