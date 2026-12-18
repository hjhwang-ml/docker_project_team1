#!/bin/bash
# swarm-manager 방화벽 정리 + 영구화 방식 전환.
#   사용: sudo 21-iptables-cleanup.sh            ← 무엇을 할지 보여주기만 함(기본)
#         sudo 21-iptables-cleanup.sh --apply    ← 실제 적용
#
# 하는 일
#   1) 반납 주소 192.168.0.220 DNAT 3줄 제거 (남의 IP로 가는 접속을 가로채던 규칙)
#   2) 1일차 유물인 DOCKER-USER 의 Harbor 8443 ACCEPT 2줄 제거 (카운터 0 = 무동작)
#   3) stats 8404 를 enp0s8(host-only) 외에는 패킷 단계에서 차단
#   4) 복원 방식을 iptables-persistent → systemd 유닛으로 교체 (원칙 7)
set -u
APPLY=no; [ "${1:-}" = "--apply" ] && APPLY=yes
[ "$(hostname)" = "swarm-manager" ] || { echo "swarm-manager 전용입니다. 현재: $(hostname)" >&2; exit 1; }
[ "$(id -u)" = "0" ] || { echo "sudo 로 실행하세요." >&2; exit 1; }
run() { if [ "$APPLY" = yes ]; then "$@"; else echo "  [미적용] $*"; fi; }

echo "=== 1. 반납 주소 192.168.0.220 규칙 제거 ==="
iptables-save | grep -E "192\.168\.0\.220|192\.168\.56\.50/32 -p tcp -m tcp --dport 8443 -j MASQUERADE" || echo "  (대상 없음)"
run iptables -t nat -D PREROUTING  -d 192.168.0.220/32 -p tcp -m tcp --dport 8443 -j DNAT --to-destination 192.168.56.50:8443
run iptables -t nat -D OUTPUT      -d 192.168.0.220/32 -p tcp -m tcp --dport 8443 -j DNAT --to-destination 192.168.56.50:8443
run iptables -t nat -D POSTROUTING -d 192.168.56.50/32 -p tcp -m tcp --dport 8443 -j MASQUERADE

echo; echo "=== 2. 1일차 유물 DOCKER-USER 규칙 제거 ==="
iptables -S DOCKER-USER | grep 8443 || echo "  (대상 없음)"
run iptables -D DOCKER-USER -s 192.168.56.50/32 -p tcp -m tcp --sport 8443 -j ACCEPT
run iptables -D DOCKER-USER -d 192.168.56.50/32 -p tcp -m tcp --dport 8443 -j ACCEPT

echo; echo "=== 3. 고정 규칙 스크립트 설치 ==="
if [ "$APPLY" = yes ]; then
cat > /usr/local/sbin/scenespot-fw.sh <<'FW'
#!/bin/sh
# SceneSpot 고정 방화벽 규칙. docker.service 기동 후 실행된다.
# 우리가 netfilter 에 직접 쓰는 것은 "제한(DROP)" 뿐이다.
# DNAT/MASQUERADE 는 Docker 가 --publish 와 브리지 생성에서 자동으로 만든다. 손대지 않는다.
set -u
D="iptables -w -D DOCKER-USER"   # -w : 다른 프로세스와 잠금 경합 시 대기
I="iptables -w -I DOCKER-USER"   # -I : 체인 맨 앞에 삽입 (DROP 은 앞에 있어야 의미가 있음)

# stats 8404 — PC-A host-only(enp0s8)에서만. HAProxy의 L7 ACL과 이중 방어.
# 먼저 지우고(없으면 무시) 다시 넣어 몇 번 실행해도 중복되지 않게 한다.
$D -i enp0s9     -o docker_gwbridge -p tcp --dport 8404 -j DROP 2>/dev/null
$D -i tailscale0 -o docker_gwbridge -p tcp --dport 8404 -j DROP 2>/dev/null
$I -i enp0s9     -o docker_gwbridge -p tcp --dport 8404 -j DROP   # LAN 차단
$I -i tailscale0 -o docker_gwbridge -p tcp --dport 8404 -j DROP   # Tailscale 차단
exit 0
FW
chmod 755 /usr/local/sbin/scenespot-fw.sh

cat > /etc/systemd/system/scenespot-fw.service <<'UNIT'
[Unit]
Description=SceneSpot custom iptables rules (DOCKER-USER)
After=docker.service
Requires=docker.service
# 순서가 핵심: dockerd 가 DOCKER-USER 체인을 만든 뒤에 우리 규칙을 얹어야 한다

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/scenespot-fw.sh

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now scenespot-fw.service
  systemctl --no-pager status scenespot-fw.service | head -5
else
  echo "  [미적용] /usr/local/sbin/scenespot-fw.sh 작성"
  echo "  [미적용] /etc/systemd/system/scenespot-fw.service 작성 + enable --now"
fi

echo; echo "=== 4. iptables-persistent 제거 (원칙 7) ==="
if [ -f /etc/iptables/rules.v4 ]; then
  echo "  현재 저장본: $(stat -c%s /etc/iptables/rules.v4) B"
  grep -qE "^:(DOCKER|ts-)" /etc/iptables/rules.v4 && echo "  → Docker/Tailscale 체인 포함(오염됨)"
fi
run cp -a /etc/iptables/rules.v4 /home/kevin/rules.v4.archive-$(date +%F)
run chown kevin:kevin /home/kevin/rules.v4.archive-$(date +%F)
run apt-get remove -y iptables-persistent netfilter-persistent
# 패키지만 제거한다. 현재 메모리의 규칙은 건드리지 않으므로 서비스는 끊기지 않는다.

echo; echo "=== 결과 ==="
if [ "$APPLY" = yes ]; then
  echo "--- DOCKER-USER ---"; iptables -S DOCKER-USER
  echo "--- .220 잔존 ---"; iptables-save | grep "192.168.0.220" || echo "  없음 (정상)"
  echo
  echo "검증하세요:"
  echo "  curl -s -o /dev/null -w '56.10:8404 → %{http_code} (200 기대)\\n' http://192.168.56.10:8404/stats"
  echo "  timeout 3 bash -c 'echo > /dev/tcp/192.168.0.210/8404' && echo '0.210:8404 열림(비정상)' || echo '0.210:8404 차단됨 OK'"
  echo "  curl -sk -o /dev/null -w '0.210:443 → %{http_code} (200 기대)\\n' https://192.168.0.210/"
  echo "  → 그리고 재부팅 후 같은 3줄을 다시 확인해야 완결입니다."
else
  echo "미적용 모드였습니다. 실제 적용: sudo $0 --apply"
fi
