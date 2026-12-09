#!/bin/bash
# Harbor VM 방화벽 (iptables)
# 위치: /usr/local/sbin/harbor-fw.sh   실행: systemd harbor-fw.service (docker 뒤)
#
# 근거
# - 학원 대역(0.x)과 VM 내부 대역(56.x, 57.x)에서만 접속을 받는다.
# - Harbor 포트(80, 8443)와 SonarQube(9000)는 도커가 연 포트라서 INPUT이 아니라 DOCKER-USER 체인에서 막아야 한다.
#   도커가 DNAT 한 뒤라 원래 목적지 포트를 보려고 --ctorigdstport 를 쓴다.
# - 체인을 따로 만들어(-N) 매번 비우고(-F) 다시 채우므로 여러 번 실행해도 규칙이 중복되지 않는다.
set -e
ALLOW="192.168.0.0/24 192.168.56.0/24 192.168.57.0/24"
DOCKER_NET="10.90.0.0/16"   # Harbor VM 도커 대역 (/etc/docker/daemon.json 과 같아야 함)
PORTS="80 8443 9000"

iptables -N HARBOR-IN 2>/dev/null || iptables -F HARBOR-IN
iptables -C INPUT -j HARBOR-IN 2>/dev/null || iptables -I INPUT 1 -j HARBOR-IN
iptables -A HARBOR-IN -i lo -j ACCEPT
iptables -A HARBOR-IN -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A HARBOR-IN -p icmp -j ACCEPT
iptables -A HARBOR-IN -s $DOCKER_NET -j ACCEPT
for n in $ALLOW; do
  iptables -A HARBOR-IN -s $n -p tcp --dport 22 -j ACCEPT
done
iptables -A HARBOR-IN -j DROP

iptables -N HARBOR-DOCKER 2>/dev/null || iptables -F HARBOR-DOCKER
iptables -C DOCKER-USER -j HARBOR-DOCKER 2>/dev/null || iptables -I DOCKER-USER 1 -j HARBOR-DOCKER
iptables -A HARBOR-DOCKER -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A HARBOR-DOCKER -s $DOCKER_NET -j RETURN
for p in $PORTS; do
  for n in $ALLOW; do
    iptables -A HARBOR-DOCKER -s $n -p tcp -m conntrack --ctorigdstport $p -j RETURN
  done
  iptables -A HARBOR-DOCKER -p tcp -m conntrack --ctorigdstport $p -j DROP
done
iptables -A HARBOR-DOCKER -j RETURN
