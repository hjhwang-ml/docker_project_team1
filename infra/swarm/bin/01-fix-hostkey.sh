#!/bin/bash
# swarm-manager 의 SSH 호스트키를 재생성한다.
# 이유: harbor 를 복제해 만든 VM이라 호스트 개인키가 harbor 와 동일하다.
#       (지문 SHA256:vRpkWAKqgl1o1Kr+hkUREBnfyCFWyhHSzn0BSsl98VQ, 주석 root@harbor)
#       같은 개인키를 두 장비가 쓰면 한쪽 키가 유출될 때 다른 쪽도 사칭당한다.
# 주의: 실행 후 이 서버에 접속하던 모든 클라이언트가 "호스트키가 바뀌었다" 경고를 낸다.
#       각 클라이언트에서 ssh-keygen -R <주소> 로 옛 항목을 지워야 한다.
set -eu
[ "$(hostname)" = "swarm-manager" ] || { echo "swarm-manager 에서만 실행하세요. 현재: $(hostname)" >&2; exit 1; }
[ "$(id -u)" = "0" ] || { echo "sudo 로 실행하세요." >&2; exit 1; }

echo "=== 현재 호스트키 ==="
for f in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf "$f"; done

mkdir -p /root/ssh-hostkey-backup
cp -a /etc/ssh/ssh_host_*  /root/ssh-hostkey-backup/     # 되돌릴 수 있게 원본 보관
rm -f /etc/ssh/ssh_host_*_key /etc/ssh/ssh_host_*_key.pub
dpkg-reconfigure -f noninteractive openssh-server        # 새 키 생성 + sshd 재설정
systemctl restart ssh

echo; echo "=== 새 호스트키 ==="
for f in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf "$f"; done
echo
echo "다음 작업:"
echo "  1) 윈도우 PC / 다른 VM 에서:  ssh-keygen -R 192.168.0.210 ; ssh-keygen -R 192.168.56.10"
echo "  2) 다시 접속해 새 지문을 수락"
echo "  3) 백업 위치: /root/ssh-hostkey-backup"
