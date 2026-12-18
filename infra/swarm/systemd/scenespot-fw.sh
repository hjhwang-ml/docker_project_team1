#!/bin/sh
# SceneSpot 고정 방화벽 규칙 (노드 5대 공통). docker.service 기동 후 실행된다.
# 우리가 netfilter 에 직접 쓰는 것은 "제한(DROP)" 뿐이다.
# DNAT/MASQUERADE 는 Docker 가 ports 게시와 브리지 생성에서 자동으로 만든다. 손대지 않는다.
# 먼저 지우고 다시 넣어 몇 번 실행해도 결과가 같다.
set -u
IPT="iptables -w"            # -w : 다른 프로세스와 잠금 경합 시 대기

# ① 통과 패킷 기본 차단 — 서버가 라우터 역할을 하지 않게
#    (도커 통신은 DOCKER-FORWARD, Tailscale 통신은 ts-forward 가 따로 허용)
$IPT -P FORWARD DROP

# ② stats 8404 — LAN·Tailscale 에서 차단 (HAProxy 의 L7 ACL 과 이중 방어)
#    HAProxy 는 매니저에만 있지만 규칙은 공통으로 둬도 영향 없음
for IF in enp0s9 tailscale0; do
  while $IPT -D DOCKER-USER -i $IF -o docker_gwbridge -p tcp --dport 8404 -j DROP 2>/dev/null; do :; done
  $IPT -I DOCKER-USER -i $IF -o docker_gwbridge -p tcp --dport 8404 -j DROP
done

# ③ 스웜 포트 — 클러스터 노드 5대에서 온 것만 받음
#    2377/tcp 관리(Raft), 7946/tcp·udp 노드 탐색, 4789/udp 오버레이(VXLAN)
NODES="192.168.0.210 192.168.0.211 192.168.0.212 192.168.0.213 192.168.0.219"
C=SS-SWARM
while $IPT -D INPUT -p tcp -m multiport --dports 2377,7946 -j $C 2>/dev/null; do :; done
while $IPT -D INPUT -p udp -m multiport --dports 7946,4789 -j $C 2>/dev/null; do :; done
$IPT -N $C 2>/dev/null       # 이미 있으면 무시
$IPT -F $C                   # 안의 규칙을 비우고 새로 채움
$IPT -A $C -i lo -j RETURN   # 자기 자신
for N in $NODES; do $IPT -A $C -s $N -j RETURN; done
$IPT -A $C -j DROP           # 그 밖의 출발지는 버림
$IPT -I INPUT -p tcp -m multiport --dports 2377,7946 -j $C
$IPT -I INPUT -p udp -m multiport --dports 7946,4789 -j $C

# ④ Prometheus 9090·Loki 3100 (worker4, host 모드 게시) — 노드 5대에서 온 새 연결만 받음 (12-16)
#    노드 수집기(host 망)가 192.168.0.219 로 보냄. Grafana 는 monitoring 오버레이로 직접 가므로 영향 없음
C2=SS-MON
while $IPT -D DOCKER-USER -o docker_gwbridge -p tcp -m multiport --dports 9090,3100 -m conntrack --ctstate NEW -j $C2 2>/dev/null; do :; done
$IPT -N $C2 2>/dev/null
$IPT -F $C2
for N in $NODES 192.168.0.214 192.168.0.215; do $IPT -A $C2 -s $N -j RETURN; done   # + backup·harbor 의 systemd Alloy
$IPT -A $C2 -j DROP
$IPT -I DOCKER-USER -o docker_gwbridge -p tcp -m multiport --dports 9090,3100 -m conntrack --ctstate NEW -j $C2
exit 0
