#!/bin/bash
# 전 노드에 같은 명령을 실행한다.
#   사용: swarm-all.sh [-s] [-a] [-n 노드[,노드…]] '명령문'
#     -s          sudo 로 실행 (각 노드의 NOPASSWD 전제)
#     -a          스웜 5대 + 스웜 밖 3대(backup·test·harbor) 전부
#     -n 목록     일부 노드만 (예: -n worker1,mon). 생략하면 스웜 5대
#     명령문      홑따옴표로 감쌀 것. 여러 줄도 가능
#   예: swarm-all.sh 'hostname; docker --version'
#       swarm-all.sh -s 'iptables -S DOCKER-USER'
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"     # 스크립트 위치의 상위 = /home/kevin/scenespot
. "$DIR/nodes.env"                           # 노드 목록 읽기

USE_SUDO=no; ONLY=""; TARGET_LIST="$NODES"
while getopts "san:" o; do
  case "$o" in
    s) USE_SUDO=yes ;;                       # -s : sudo 모드
    a) TARGET_LIST="$ALL_NODES" ;;           # -a : 스웜 밖 노드까지
    n) ONLY="$OPTARG" ;;                     # -n : 대상 제한
    *) echo "사용: $0 [-s] [-a] [-n 노드,노드] '명령문'" >&2; exit 2 ;;
  esac
done
# -n 으로 스웜 밖 노드를 지목하면 -a 없이도 찾을 수 있게 한다
if [ -n "$ONLY" ]; then TARGET_LIST="$ALL_NODES"; fi
shift $((OPTIND-1))                          # 옵션을 걷어내고 남은 것이 명령문
CMD="${1:-}"
[ -n "$CMD" ] || { echo "명령문이 없습니다." >&2; exit 2; }

# sudo 는 NOPASSWD 전제(03-sudo-nopasswd.sh)로 -n(무인)만 쓴다.
# 과거에 비밀번호를 stdin 첫 줄로 보내던 방식은 위험했다:
#   NOPASSWD 가 걸린 노드에서는 sudo 가 그 줄을 읽지 않고 그대로 bash 로 흘러가
#   비밀번호가 명령으로 실행되며 화면에 그대로 찍힌다. 그래서 제거했다.
RUNNER="bash -s"
if [ "$USE_SUDO" = yes ]; then
  RUNNER="sudo -n bash -s"
  if ! sudo -n true 2>/dev/null; then
    echo "이 노드에서 sudo 무인 실행이 안 됩니다. 먼저: bin/03-sudo-nopasswd.sh --all" >&2
    exit 1
  fi
fi

FAIL=0
echo "$TARGET_LIST" | while read -r name addr; do
  [ -n "${name:-}" ] || continue                                   # 빈 줄 건너뛰기
  case "$name" in \#*) continue ;; esac                            # 주석 건너뛰기
  if [ -n "$ONLY" ] && ! echo ",$ONLY," | grep -q ",$name,"; then continue; fi

  printf '\n\033[1;36m===== %s (%s) =====\033[0m\n' "$name" "$addr"
  {
    printf 'set -u\n'
    printf '%s\n' "$CMD"
  } | if [ "$addr" = "local" ]; then
        eval "$RUNNER"                                             # 자기 자신은 ssh 없이
      else
        ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_USER@$addr" "$RUNNER"
      fi
  rc=$?
  [ $rc -eq 0 ] || { printf '\033[1;31m  ↑ %s 실패 (종료코드 %s)\033[0m\n' "$name" "$rc"; FAIL=1; }
done
exit 0
