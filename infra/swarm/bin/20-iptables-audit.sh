#!/bin/bash
# 전 노드 방화벽 현황을 읽기만 한다. 아무것도 바꾸지 않는다.
# 목적: 1일차 정적 라우팅 유물(.220/.221), 저장본 오염, DOCKER-USER 상태 확인
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
exec "$DIR/bin/swarm-all.sh" -s '
echo "--- 반납 주소(.220/.221) 유물 ---"
iptables-save 2>/dev/null | grep -E "192\.168\.0\.(220|221)" || echo "  없음 (정상)"

echo "--- DOCKER-USER (우리 규칙 자리) ---"
iptables -S DOCKER-USER 2>/dev/null | grep -v "^-N" || echo "  체인 없음"

echo "--- 게시 포트 DNAT ---"
iptables -t nat -S DOCKER 2>/dev/null | grep DNAT || echo "  없음"

echo "--- MASQUERADE ---"
iptables -t nat -S POSTROUTING 2>/dev/null | grep MASQUERADE || echo "  없음"

echo "--- 저장본(iptables-persistent) ---"
if [ -f /etc/iptables/rules.v4 ]; then
  echo "  rules.v4 존재 ($(stat -c%s /etc/iptables/rules.v4) B, $(stat -c%y /etc/iptables/rules.v4 | cut -d. -f1))"
  grep -qE "^:(DOCKER|ts-)" /etc/iptables/rules.v4 \
    && echo "  ** 오염: Docker/Tailscale 체인이 저장돼 있음 (원칙 7 위반) **" \
    || echo "  내용 깨끗"
else
  echo "  없음 (systemd 방식이거나 미설치)"
fi

echo "--- 우리 방화벽 유닛 ---"
systemctl is-enabled scenespot-fw.service 2>/dev/null || echo "  미설치"

echo "--- 브리지 대역 ---"
printf "  docker0        : %s\n" "$(ip -4 -br addr show docker0 2>/dev/null | tr -s " " | cut -d" " -f3)"
printf "  docker_gwbridge: %s\n" "$(ip -4 -br addr show docker_gwbridge 2>/dev/null | tr -s " " | cut -d" " -f3)"
'
