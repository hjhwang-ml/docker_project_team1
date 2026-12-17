# SceneSpot 인프라 따라하기 워크북 (2일차 ~ 12-17)

> 작성: 나라 (인프라 담당) · 2026-12-17 기준
> 2일차(12-08)부터 오늘까지 작업보고서에 남긴 명령을 실행 순서대로 모았습니다. 위에서부터 그대로 따라 치면 지금 구성이 만들어지도록 정리했습니다.
> 1일차(정적 라우팅)는 2일차에 갈아엎었으므로 넣지 않았습니다.

---

## 0. 읽기 전에

### 0-1. 표기

- 명령 블록 위의 **[서버 이름]** 이 명령을 치는 서버입니다. 블록 첫 줄 `# 접속:` 은 그 서버에 들어가는 방법입니다.
- `<…>` 는 직접 바꿔 넣는 자리입니다. 예: `<토큰>`, `<계정>`.
- **(대체됨)** 표시가 붙은 단계는 나중 일차에서 다른 방식으로 바뀐 것입니다. 지금 구성만 만들려면 건너뛰고, 바뀐 일차의 단계를 따르면 됩니다. 과정을 보여 주려고 남겨 두었습니다.
- **(확인 필요)** 는 보고서에 명령 원문이 없어서 표준 절차로 적은 곳입니다. 서버에 있는 실제 파일과 다를 수 있으니 실행 전에 비교하세요.
- 스크립트 원문은 부록에 그대로 붙였습니다. 본문에서는 "부록 A-3" 처럼 가리킵니다.

### 0-2. 비밀값 규칙 (꼭 지킬 것)

- 비밀번호·키·토큰은 **명령줄에 쓰지 않습니다.** `ps` 나 셸 기록에 남습니다. 아래 셋 중 하나로 넘깁니다.
  - `read -rs PW` 로 화면에 안 보이게 입력 → 표준입력으로 넘기고 → `unset PW`
  - 컨테이너 안에서는 `export MYSQL_PWD="$(cat /run/secrets/…)"`
  - root 600 파일 (`/etc/scenespot-backup/*.cnf`)
- 실제 값은 팀 Notion 공지에만 있습니다. 이 문서·Gitea·스택 파일에는 자리표시자만 둡니다 (예: `__KAKAO_JS_KEY__`).
- Gitea push 뒤에는 `git credential-cache exit` 로 메모리의 비밀번호를 지웁니다.

### 0-3. 서버 표 (최종)

| PC | 서버 | host-only (enp0s8) | LAN (enp0s9) | 스웜 | 노드 라벨 |
|---|---|---|---|---|---|
| A | swarm-manager | 192.168.56.10 | 192.168.0.210 | manager | role=edge |
| A | worker1 | 192.168.56.21 | 192.168.0.211 | worker | role=app, app=true, db.mariadb=master, db.mongo=1, db.kafka=1 |
| A | harbor | 192.168.56.50 | 192.168.0.215 | 제외 | — (Harbor·Gitea·SonarQube, compose) |
| A | backup | 192.168.56.60 | 192.168.0.214 | 제외 | — (NFS 서버, Docker 없음) |
| B | worker2 | 192.168.57.22 | 192.168.0.212 | worker | role=app, app=true, db.mariadb=slave, db.mongo=2, db.kafka=2 |
| B | worker3 | 192.168.57.23 | 192.168.0.213 | worker | role=data, app=true, db.es=1, db.mongo=3, db.kafka=3 |
| B | worker4 (처음 이름 mon) | 192.168.57.30 | 192.168.0.219 | worker | role=mon, app=true |
| B | test | — | 192.168.0.217 | 제외 | — (compose 비교용, 발표 제외) |

- 노드 이름 `mon` 은 12-15 무렵부터 `worker4` 로 바뀌었습니다. 바꾼 절차는 보고서에 없습니다 **(확인 필요)**. 아래 2일차 명령의 `mon` 은 지금이라면 `worker4` 로 읽으세요.
- NIC 세 장: enp0s3 = VirtualBox NAT(인터넷 출구, 10.0.2.15 → 10.0.2.2), enp0s8 = host-only(같은 PC 안), enp0s9 = 브리지 LAN(두 PC를 잇는 유일한 길, 스웜 통신 전부).

### 0-4. 전체 순서 한눈에

```
2일차  LAN 직결 → 경로·iptables 정리 → Swarm 5노드 재구성 → 라벨·오버레이 → 사설 CA → HAProxy 443
3일차  Harbor 연결 → 8404 차단·재부팅 복원 → 앱 이미지 수정·기동 → 부하분산 실측
4일차  backup VM → 디스크 3칸 → NFS 서버 설치
5일차  NFS 공유·방화벽·계정 → 클라이언트 5대 마운트 → Harbor 자동 백업 → 스웜 정의 보관
6일차  DB 고정 라벨 스크립트 → SonarQube 백업 → 레지스트리 날짜별 스냅숏
7일차  전 서비스 스웜 스택 → 매일 수집 자동화 → DB 백업(덤프·binlog) → 모니터링 스웜 이전 → 50·51 스크립트
8일차  daemon.json no-new-privileges → HAProxy 이미지 직접 제작 → -sec 이미지 → 방화벽(FORWARD DROP·SS-SWARM) → 리허설·복원 3종
12-16~17  tools 망·Portainer → HAProxy v4(/grafana/·/portainer/) → SS-MON → monitoring 망 재생성 → MaxScale 반영 → 리허설
```

---

## 1. 2일차 (12-08) — LAN 직결과 스웜 재구성

**왜:** 1일차 구성은 PC 사이 통신이 swarm-manager 한 대에 걸려 있었고(그 VM이 죽으면 다 끊김), 다른 PC에서 Harbor·Grafana가 안 열렸습니다. 팀 LAN 대역 .210~.219를 받으면서 모든 VM을 LAN에 직접 붙였습니다.

### 1-1. 사설 CA 만들고 HAProxy 인증서 발급

목적: 학원 LAN의 사설 IP에는 공인 인증서를 받을 수 없으므로 CA를 직접 만들고, 그 CA로 HAProxy 인증서에 서명합니다. 팀원 PC에는 `ca.crt` 하나만 설치하면 됩니다.

**[harbor]**
```bash
# 접속: ssh kevin@192.168.0.215
D=/opt/scenespot-ca                                       # CA 폴더 (root 전용)
sudo mkdir -p $D && sudo chmod 700 $D                     # 폴더 만들고 root 만 들어가게
sudo openssl genrsa -out $D/ca.key 4096                   # CA 개인 키 (절대 밖으로 복사 금지)
sudo openssl req -x509 -new -key $D/ca.key -sha256 -days 3650 \
  -subj "/C=KR/O=SceneSpot/CN=SceneSpot Root CA" \
  -addext "basicConstraints=critical,CA:TRUE" -out $D/ca.crt   # CA 인증서 10년 (공개해도 됨)
sudo openssl genrsa -out $D/haproxy.key 2048              # HAProxy 개인 키
sudo openssl req -new -key $D/haproxy.key -subj "/C=KR/O=SceneSpot/CN=192.168.0.210" -out $D/haproxy.csr   # 서명 요청서
sudo tee $D/haproxy.ext >/dev/null <<'EOF'
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:192.168.0.210,DNS:scenespot.test
EOF
sudo openssl x509 -req -in $D/haproxy.csr -CA $D/ca.crt -CAkey $D/ca.key -CAcreateserial \
  -out $D/haproxy.crt -days 825 -sha256 -extfile $D/haproxy.ext   # CA 로 서명 (825일)
sudo sh -c "cat $D/haproxy.crt $D/haproxy.key > $D/haproxy.pem && chmod 600 $D/haproxy.pem"   # HAProxy 용 합본 (인증서+키)
sudo openssl verify -CAfile $D/ca.crt $D/haproxy.crt      # "OK" 가 나와야 함
```

- `haproxy.ext` 안의 4줄은 인증서 확장 설정입니다. 브라우저는 이름을 CN이 아니라 **SAN(subjectAltName)** 으로 확인하므로 HAProxy 주소(192.168.0.210)를 SAN에 넣습니다.
- 보고서 원문은 처음에 옛 주소 .220으로 발급했다가 8단계에서 .210으로 다시 서명했습니다. 처음부터 따라 할 때는 위처럼 바로 .210으로 만들면 됩니다.

인증서를 매니저로 옮깁니다 (스웜 secret으로 넣기 위해).

**[harbor]**
```bash
# 접속: ssh kevin@192.168.0.215
D=/opt/scenespot-ca                                                           # CA 폴더
sudo install -m 600 -o kevin -g kevin $D/haproxy.pem /home/kevin/haproxy.pem  # 잠깐 kevin 소유 사본 (scp 하려고)
sudo install -m 644 -o kevin -g kevin $D/ca.crt /home/kevin/scenespot-ca.crt  # 공개 CA 인증서 사본
scp /home/kevin/haproxy.pem /home/kevin/scenespot-ca.crt kevin@swarm-manager:/home/kevin/   # 매니저로 복사
rm /home/kevin/haproxy.pem                                                    # 키 사본은 바로 지움
```

### 1-2. LAN 주소 배정 (새 LAN 프로필)

목적: 모든 VM에 LAN 고정 IP를 주되, LAN 쪽으로는 기본 경로를 만들지 않습니다. 기본 경로가 여러 개면 부팅 순서에 따라 인터넷 출구가 바뀌기 때문입니다. 인터넷은 NAT(enp0s3) 하나로 고정합니다.

**[worker3]** (mon 은 주소만 192.168.0.219)
```bash
# 접속: ssh kevin@192.168.0.213
sudo nmcli con add type ethernet con-name lan-enp0s9 ifname enp0s9 ipv4.method manual ipv4.addresses 192.168.0.213/24   # LAN 프로필 생성, 고정 주소
LAN_UUID=$(nmcli -t -f NAME,UUID con show | awk -F: '$1=="lan-enp0s9"{print $2}')   # 방금 만든 프로필의 UUID (이름보다 UUID 기준이 안전)
sudo nmcli con mod "$LAN_UUID" ipv4.never-default yes connection.autoconnect yes connection.interface-name enp0s9   # 기본 경로 안 만듦, 부팅 때 자동 연결
sudo nmcli con up "$LAN_UUID"                             # 적용
```

- swarm-manager는 .220 → .210, worker2는 .221 → .212로 주소를 바꿨습니다(옛 번호는 다른 팀에 반납). worker1(.211)·harbor(.215)는 VirtualBox에서 브리지 어댑터를 추가한 뒤 같은 방식으로 프로필을 만들었습니다.

### 1-3. 1일차 정적 경로 지우기 (1일차 구성을 했을 때만)

**[swarm-manager] [worker2]** (LAN 프로필: 정적 경로 삭제 + 기본 경로 안 만듦)
```bash
# 접속: ssh kevin@192.168.0.210  /  ssh kevin@192.168.0.212
LAN_UUID=$(nmcli -g GENERAL.CON-UUID dev show enp0s9)     # enp0s9 에 붙은 프로필 UUID
sudo nmcli con mod "$LAN_UUID" ipv4.routes "" ipv4.never-default yes   # 정적 경로 비우기 + 기본 경로 안 만듦
sudo nmcli dev reapply enp0s9                             # 연결을 끊지 않고 다시 적용
```

**[worker1] [harbor] [worker3] [mon]** (host-only 프로필의 정적 경로 삭제)
```bash
# 접속: 각 서버 ssh kevin@192.168.0.21x
HO_UUID=$(nmcli -g GENERAL.CON-UUID dev show enp0s8)      # host-only 프로필 UUID
sudo nmcli con mod "$HO_UUID" ipv4.routes ""              # 정적 경로 비우기
sudo nmcli dev reapply enp0s8                             # 다시 적용
```

**[worker1] [worker3] [mon]** (LAN 프로필 기본 경로 안 만듦)
```bash
# 접속: 각 서버 ssh kevin@192.168.0.21x
LAN_UUID=$(nmcli -g GENERAL.CON-UUID dev show enp0s9)     # LAN 프로필 UUID
sudo nmcli con mod "$LAN_UUID" ipv4.never-default yes     # 기본 경로 안 만듦
sudo nmcli dev reapply enp0s9                             # 다시 적용
```

### 1-4. iptables 정리 (1일차 구성을 했을 때만)

목적: 1일차의 56↔57 허용 규칙과 반납한 .220 주소를 가리키는 규칙을 지웁니다. 메모리에서는 `-D` 로, 저장 파일에서는 해당 줄만 지웁니다. `netfilter-persistent save` 는 도커 규칙까지 통째로 저장해 재부팅 때 중복되므로 쓰지 않습니다.

**[swarm-manager] [worker2]**
```bash
# 접속: ssh kevin@192.168.0.210  /  ssh kevin@192.168.0.212
sudo cp /etc/iptables/rules.v4 /etc/iptables/rules.v4.bak-$(date +%F)   # 저장 파일 백업
while sudo iptables -D DOCKER-USER -s 192.168.57.0/24 -d 192.168.56.0/24 -j ACCEPT 2>/dev/null; do :; done   # 같은 규칙이 여러 줄이어도 없어질 때까지 삭제
while sudo iptables -D DOCKER-USER -s 192.168.56.0/24 -d 192.168.57.0/24 -j ACCEPT 2>/dev/null; do :; done   # 반대 방향도
sudo sed -i '/-A DOCKER-USER -s 192\.168\.5[67]\.0\/24 -d 192\.168\.5[67]\.0\/24 -j ACCEPT/d' /etc/iptables/rules.v4   # 저장 파일에서도 그 줄만 삭제
```

**[swarm-manager]** (.220 반납으로 쓸모없어진 Harbor 포워딩 규칙 삭제, 팀장님 승인 받음)
```bash
# 접속: ssh kevin@192.168.0.210
sudo iptables -t nat -D PREROUTING -d 192.168.0.220/32 -p tcp -m tcp --dport 9000 -j DNAT --to-destination 192.168.56.50:9000   # SonarQube DNAT 삭제
sudo iptables -t nat -D PREROUTING -d 192.168.0.220/32 -p tcp -m tcp --dport 8443 -j DNAT --to-destination 192.168.56.50:8443   # Harbor DNAT 삭제
sudo iptables -t nat -D OUTPUT -d 192.168.0.220/32 -p tcp -m tcp --dport 8443 -j DNAT --to-destination 192.168.56.50:8443       # 로컬 발신용 DNAT 삭제
sudo iptables -t nat -D POSTROUTING -d 192.168.56.50/32 -p tcp -m tcp --dport 9000 -j MASQUERADE   # 주소 변환 삭제
sudo iptables -t nat -D POSTROUTING -d 192.168.56.50/32 -p tcp -m tcp --dport 8443 -j MASQUERADE   # 주소 변환 삭제
sudo iptables -D DOCKER-USER -s 192.168.56.50/32 -p tcp -m tcp --sport 9000 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT   # 허용 규칙 삭제
sudo iptables -D DOCKER-USER -d 192.168.56.50/32 -p tcp -m tcp --dport 9000 -j ACCEPT              # 허용 규칙 삭제
sudo iptables -D DOCKER-USER -s 192.168.56.50/32 -p tcp -m tcp --sport 8443 -j ACCEPT              # 허용 규칙 삭제
sudo iptables -D DOCKER-USER -d 192.168.56.50/32 -p tcp -m tcp --dport 8443 -j ACCEPT              # 허용 규칙 삭제
sudo sed -i '/192\.168\.0\.220/d; /192\.168\.56\.50/d' /etc/iptables/rules.v4                      # 저장 파일에서도 삭제
```

**[worker2]** (남은 규칙이 도커 것뿐이라 영구 저장 패키지 제거)
```bash
# 접속: ssh kevin@192.168.0.212
sudo cp -a /etc/iptables /home/kevin/iptables-backup-$(date +%F)   # 지우기 전 사본
sudo apt -y purge iptables-persistent netfilter-persistent        # 패키지 제거
```

### 1-5. worker1: 도커 전용 디스크와 daemon.json

목적: 도커 데이터(`/var/lib/docker`)를 OS 디스크와 분리합니다. overlay2 저장 드라이버는 XFS의 `ftype=1` 을 요구합니다.

**[worker1]**
```bash
# 접속: ssh kevin@192.168.0.211
sudo fdisk /dev/sdb                       # 대화형: n → p → 1 → Enter → Enter → w (파티션 1개)
sudo apt install -y xfsprogs              # XFS 도구
sudo mkfs.xfs /dev/sdb1                   # XFS 로 포맷 (ftype=1 기본)
sudo mkdir -p /var/lib/docker             # 마운트 지점
sudo mount /dev/sdb1 /var/lib/docker      # 지금 붙이기
echo "UUID=$(sudo blkid -s UUID -o value /dev/sdb1) /var/lib/docker xfs defaults 0 0" | sudo tee -a /etc/fstab   # 부팅 때 자동 마운트 (UUID 기준)
sudo mount -a                             # fstab 문법 확인 겸 마운트
```

daemon.json은 8일차 최종본(7-1절)으로 노드 5대 모두 맞춥니다. 2일차에는 `default-address-pools` 와 로그 크기 제한만 넣었습니다.

### 1-6. 복제한 VM의 식별자 다시 만들기

목적: worker3·mon은 worker2를 복제한 VM이라 machine-id와 SSH 호스트 키가 같았습니다. 그대로 두면 서버 사칭을 ssh가 감지하지 못하고, 일부 도구가 같은 기계로 봅니다.

**[worker3] [mon]**
```bash
# 접속: ssh kevin@192.168.0.213  /  ssh kevin@192.168.0.219
sudo rm -f /etc/machine-id && sudo systemd-machine-id-setup   # machine-id 새로 생성
sudo rm -f /etc/ssh/ssh_host_* && sudo ssh-keygen -A          # SSH 호스트 키 새로 생성
sudo reboot                                                   # 재부팅해 반영
```

- swarm-manager와 harbor도 호스트 키가 같은 상태입니다(남은 작업, 원격 작업 중에는 건드리지 않음).

### 1-7. 스웜 다시 만들기

목적: 노드 사이 통신을 LAN 주소로 하고, 오버레이 대역을 VirtualBox NAT(10.0.2.0/24)와 겹치지 않는 10.200.0.0/20으로 정합니다. 이 대역은 `init` 뒤에는 못 바꿉니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker swarm leave --force                # 1일차 클러스터 해체 (처음 만들 때는 생략)
docker swarm init --advertise-addr 192.168.0.210 --default-addr-pool 10.200.0.0/20 --default-addr-pool-mask-length 24   # LAN 주소로 init, 오버레이 풀 /20 을 /24 씩
docker swarm join-token -q worker         # 워커 가입 토큰 출력 (다른 곳에 저장하지 않음)
```

**[worker1] [worker2] [worker3] [mon]** (advertise 는 각자 자기 LAN IP)
```bash
# 접속: 각 워커 ssh kevin@192.168.0.21x
docker swarm leave                        # 예전 클러스터에 들어가 있던 노드만
docker swarm join --token <토큰> --advertise-addr 192.168.0.211 --data-path-addr 192.168.0.211 192.168.0.210:2377   # 211 자리를 각자 IP 로 (212 / 213 / 219)
```

- `--data-path-addr` 는 오버레이 데이터(VXLAN, UDP 4789)를 주고받는 주소입니다. 2일차에는 빠져 있었고, 7일차에 worker3을 다시 넣을 때 `--listen-addr` 와 함께 명시했습니다(6-1절). 처음부터 하면 같이 넣는 편이 안전합니다.

### 1-8. 노드 라벨과 오버레이

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker node update --label-add role=edge swarm-manager    # 입구(HAProxy) 노드
docker node update --label-add role=app worker1           # 앱 노드
docker node update --label-add role=app worker2           # 앱 노드
docker node update --label-add role=data worker3          # 데이터 노드
docker node update --label-add role=mon mon               # 모니터링 노드 (지금 이름 worker4)
docker network create -d overlay --subnet 10.200.1.0/24 frontend                 # HAProxy ↔ front ↔ 백엔드
docker network create -d overlay --internal --subnet 10.200.2.0/24 backend       # 백엔드 ↔ DB (밖으로 나가는 길 없음)
docker network create -d overlay --attachable --subnet 10.200.3.0/24 monitoring  # 지표·로그 (attachable 은 12-17 에 해제, 8-4절)
docker swarm join-token --rotate -q worker >/dev/null     # 다 들어왔으면 토큰 교체 (노출된 토큰 무효화)
```

- `app=true` 라벨(worker1~4)과 DB 라벨(`db.*`)은 6일차·8일차에 추가합니다.
- 오버레이 옵션 `internal`·`attachable` 은 만들 때만 정할 수 있습니다. 바꾸려면 쓰는 스택을 내리고 망을 지운 뒤 다시 만듭니다.

### 1-9. 테스트 front 서비스 (대체됨 → 7일차 app 스택)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker service create --name front \
  --network frontend \
  --replicas 2 --replicas-max-per-node 1 \
  --constraint 'node.labels.role == app' \
  --hostname '{{.Node.Hostname}}' \
  nginx:1.28-alpine \
  sh -c 'echo "front on $(hostname)" > /usr/share/nginx/html/index.html && exec nginx -g "daemon off;"'
# frontend 망에 2개, app 노드에 하나씩, 응답에 노드 이름이 찍히게 → HAProxy 분산 확인용
```

### 1-10. HAProxy를 스웜 서비스로 (대체됨 → 8일차 edge 스택)

설정 파일 `/opt/haproxy/swarm/haproxy.cfg` (2일차 v1, 원문):

```
global
    log stdout format raw local0
    maxconn 4000
    ssl-default-bind-options ssl-min-ver TLSv1.2

resolvers docker
    nameserver dns1 127.0.0.11:53
    resolve_retries 3
    timeout resolve 1s
    timeout retry   1s
    hold valid 10s

defaults
    log global
    mode http
    option httplog
    option dontlognull
    option forwardfor
    timeout connect 5s
    timeout client  15s
    timeout server  15s
    timeout http-keep-alive 10s

frontend fe_http
    bind *:80
    http-request redirect scheme https code 301

frontend fe_https
    bind *:443 ssl crt /run/secrets/haproxy_pem
    http-request set-header X-Forwarded-Proto https
    default_backend be_front

backend be_front
    balance roundrobin
    option httpchk GET /
    http-check expect status 200
    server-template front 4 tasks.front:80 check inter 3s fall 3 rise 2 resolvers docker init-addr libc,none

listen stats
    bind *:8404
    stats enable
    stats uri /stats
    stats refresh 5s
    http-request deny unless { src 192.168.56.0/24 }
```

- `resolvers docker` 의 `127.0.0.11` 은 도커 내장 DNS입니다. `server-template front 4 tasks.front:80` 은 슬롯 4개를 미리 만들고 `tasks.front` 가 돌려주는 태스크 IP로 채웁니다. 복제본을 늘려도 설정을 고치지 않습니다.

**[swarm-manager]** (문법 검사 → 등록 → compose 중지 → 서비스 생성)
```bash
# 접속: ssh kevin@192.168.0.210
docker run --rm --user root \
  -v /opt/haproxy/swarm/haproxy.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro \
  -v /home/kevin/haproxy.pem:/run/secrets/haproxy_pem:ro \
  haproxy:3.4-alpine haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg   # 일회용 컨테이너로 설정 문법만 검사
docker secret create haproxy_pem_v1 /home/kevin/haproxy.pem            # 인증서+키를 secret 으로 (이름에 _v1: 수정 불가라 교체용 번호)
docker config create haproxy_cfg_v1 /opt/haproxy/swarm/haproxy.cfg     # 설정을 config 로
rm /home/kevin/haproxy.pem                                             # 키 파일 사본 삭제
cd /opt/haproxy && sudo docker compose down                            # 1일차 compose HAProxy 중지
docker service create --name haproxy \
  --network frontend --network monitoring \
  --constraint 'node.labels.role == edge' \
  --publish published=80,target=80,mode=host \
  --publish published=443,target=443,mode=host \
  --publish published=8404,target=8404,mode=host \
  --sysctl net.ipv4.ip_unprivileged_port_start=0 \
  --config source=haproxy_cfg_v1,target=/usr/local/etc/haproxy/haproxy.cfg \
  --secret source=haproxy_pem_v1,target=haproxy_pem \
  --limit-memory 256m \
  haproxy:3.4-alpine
# 매니저 고정, 포트는 host 모드(라우팅 메시를 안 거쳐 접속자 실제 IP 보존), 비루트로 80·443 열게 sysctl
```

### 1-11. 2일차 확인

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker node ls                                              # 5대 Ready / Active, 매니저 Leader
docker node inspect --format '{{.Description.Hostname}} {{.Spec.Labels}}' $(docker node ls -q)   # 노드별 라벨
docker network inspect frontend backend monitoring -f '{{.Name}} {{range .IPAM.Config}}{{.Subnet}}{{end}} internal={{.Internal}}'   # 대역·internal
ip route show default                                       # enp0s3(metric 100) + host-only(metric 20101) 두 줄만
curl -sI http://192.168.0.210/ | head -3                    # 301 → https
curl -s --cacert /home/kevin/scenespot-ca.crt https://192.168.0.210/   # 우리 CA 로 검증 통과 + "front on worker1/2"
```

---

## 2. 3일차 (12-09 ~ 10) — Harbor 연결, 방화벽, 앱 기동, 부하분산 실측

### 2-1. Harbor 이름과 CA 배포

Harbor 주소는 `harbor.internal:8443` 이고 자체 서명 인증서를 씁니다. 이름이 보는 PC에 따라 다른 주소로 풀립니다(split-horizon).

`/etc/hosts` 최종본 (backup 줄은 5일차에 추가):

**PC A (swarm-manager, worker1, harbor, backup)**
```
192.168.56.50  harbor.internal
192.168.56.10  swarm-manager manager
192.168.56.21  worker1
192.168.56.60  backup
192.168.0.217  test
192.168.0.212  worker2
192.168.0.213  worker3
192.168.0.219  mon
```

**PC B (worker2, worker3, worker4, test)**
```
192.168.0.215  harbor.internal
192.168.0.214  backup
192.168.0.210  swarm-manager manager
192.168.0.211  worker1
192.168.0.217  test
192.168.57.22  worker2
192.168.57.23  worker3
192.168.57.30  mon
```

- backup 서버 자신의 hosts는 4일차(4-6절)에 따로 적습니다.

Harbor CA를 노드 5대에 넣습니다 **(확인 필요: 보고서에 배포 명령 원문이 없어 표준 절차로 적음)**.

**[각 스웜 노드 5대]**
```bash
# 접속: ssh kevin@192.168.0.21x
sudo mkdir -p /etc/docker/certs.d/harbor.internal:8443        # 도커가 이 레지스트리용 CA 를 찾는 폴더 (이름에 :포트 포함)
sudo cp ~/harbor-ca.crt /etc/docker/certs.d/harbor.internal:8443/ca.crt   # Harbor CA 를 ca.crt 이름으로 (미리 scp 로 받아 둔 파일)
docker login harbor.internal:8443 -u <계정>                    # 비밀번호는 프롬프트에서 입력 (명령줄에 쓰지 않음)
docker pull harbor.internal:8443/p4/base/haproxy:3.4-alpine    # 도커 쪽 검증은 반드시 pull 로
```

- Docker와 curl은 CA 저장소가 따로입니다. curl이 실패(종료코드 60)해도 Docker pull은 될 수 있습니다. Docker 검증은 `docker pull` 로 합니다.
- Harbor 계정 비밀번호는 리눅스 계정과 첫 글자 대소문자가 다릅니다(mon에서 unauthorized 원인).

윈도우 PC에서 Harbor 웹을 열려면:

**[윈도우 PC — PowerShell 관리자]**
```powershell
# 접속: 내 PC
$h="$env:SystemRoot\System32\drivers\etc\hosts"                                 # hosts 파일 경로
(Get-Content $h) | Where-Object {$_ -notmatch 'harbor.internal'} | Set-Content $h   # 예전 harbor.internal 줄 지우기
Add-Content $h "192.168.0.215 harbor.internal"                                   # LAN 주소로 추가
ipconfig /flushdns                                                               # DNS 캐시 비우기
Import-Certificate -FilePath .\ca.crt -CertStoreLocation Cert:\LocalMachine\Root  # CA 를 신뢰 저장소에 (바탕화면에 ca.crt 를 둔 상태)
```

### 2-2. 8404 통계 포트 차단과 재부팅 복원 (8일차에 스크립트 확장)

목적: HAProxy 통계 화면이 학원 LAN과 Tailscale에 열려 있었습니다. 우리 규칙은 도커가 건드리지 않는 `DOCKER-USER` 체인에만 넣고, systemd 서비스로 부팅 때 다시 넣습니다.

```
Chain DOCKER-USER
  DROP  tcp  -i tailscale0  -o docker_gwbridge  tcp dpt:8404
  DROP  tcp  -i enp0s9      -o docker_gwbridge  tcp dpt:8404
```

- 이 두 줄을 넣는 스크립트와 서비스는 8일차 최종본(부록 A-1, 7-4절)을 씁니다.
- **확인은 반드시 다른 노드에서** 합니다. 매니저 자신에서 열면 패킷이 FORWARD가 아닌 OUTPUT 체인을 타서 차단이 안 보입니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
ssh -n kevin@192.168.0.212 'timeout 3 bash -c "echo > /dev/tcp/192.168.0.210/8404" && echo "열림(비정상)" || echo "차단됨 OK"'   # worker2 에서 매니저 8404 로 접속 시도
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.56.10:8404/stats   # PC A host-only 에서는 200
```

### 2-3. 프론트 이미지를 스웜용으로 수정

목적: compose에서는 서비스 이름이 컨테이너 IP 전부로 풀리지만, 스웜에서는 VIP 하나로 풀립니다. VIP 뒤의 IPVS는 **연결 단위**로 나누므로 nginx keepalive와 만나면 요청이 한 복제본에 고정됩니다. 그래서 nginx 업스트림을 `tasks.<서비스>`(태스크 IP 전부)로 바꿨습니다.

`Dockerfile` (원본 이미지 위에 설정 두 개만 덮음):
```dockerfile
FROM harbor.internal:8443/p4/frontend:v0.3.3

COPY conf.d/default.conf              /etc/nginx/conf.d/default.conf
COPY entrypoint.d/45-wait-backends.sh /docker-entrypoint.d/45-wait-backends.sh
RUN chmod 0755 /docker-entrypoint.d/45-wait-backends.sh

LABEL org.opencontainers.image.base.name="harbor.internal:8443/p4/frontend:v0.3.3" \
      scenespot.variant="swarm" \
      scenespot.changes="1) upstream be-* -> tasks.be-* 2) set_real_ip_from 10.200.1.0/24 \
3) X-Forwarded-Proto honors upstream value 4) wait-backends waits on tasks.*"
```

`default.conf` 안에서 핵심 두 줄:
```nginx
resolver 127.0.0.11 valid=10s;          # 도커 내장 DNS, 10초마다 다시 물음 → 늘어난 복제본을 재시작 없이 알아챔
server tasks.be-content:8000 resolve;   # 복제본 주소 전부를 받음 (VIP 안 씀)
```

- 지금 front는 프론트 담당이 같은 내용을 반영한 `p4/frontend-swarm:v0.3.13-sec` 을 씁니다. 재료는 매니저 `build/frontend-swarm/` 에 있습니다.

### 2-4. secret 만들기 (비밀값 넣는 방법)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
read -rs PW                                              # 화면에 안 보이게 입력 (셸 기록에도 안 남음)
printf '%s' "$PW" | docker secret create jwt_secret_v1 -   # 끝의 - : 표준입력에서 읽음
unset PW                                                 # 셸 변수 지우기
docker secret ls                                         # 이름·생성 시각만 보임 (값은 조회 불가)
```

- 토큰 서명 키처럼 새로 만드는 값은 `openssl rand -base64 48` 로 만들어 같은 방법으로 넣었습니다.
- secret은 수정할 수 없어서 이름에 `_v1`, `_v2` 를 붙이고 바꿀 때는 새 이름으로 만든 뒤 스택 파일의 이름만 바꿉니다.

### 2-5. 앱 서비스 기동 (대체됨 → 7일차 app 스택)

3일차에는 `docker service create` 로 띄웠습니다. 7일차에 app-stack.yml로 바뀌었으므로 여기서는 옵션 뜻만 남깁니다.

| 옵션 | 값 | 이유 |
|---|---|---|
| `--constraint node.role == worker` | — | 매니저에 일을 주지 않음 (Raft 합의 노드 보호) |
| `--constraint node.labels.role == app` | — | DB·모니터링 노드로 새지 않게 (지금은 `node.labels.app == true`) |
| `--limit-memory` | 백엔드 1G · 프론트 128M | 컨테이너 하나의 폭주가 노드 전체를 죽이지 않게 |
| `--limit-pids` | 백엔드 256 · 프론트 128 | fork 폭탄 방어 |
| `--update-parallelism 1` | — | 하나씩 교체 |
| `--with-registry-auth` | — | 매니저의 Harbor 로그인 정보를 워커에 넘김 |
| `--memory-swap` | **동작 안 함** | 스웜 CLI가 받아들이지만 서비스 정의에 들어가지 않음(`service inspect` 로 확인) |

### 2-6. 부하분산 실측 (명령 원문)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
for i in $(seq 1 40); do curl -sk -o /dev/null https://192.168.0.210/; done   # 엣지 → 프론트로 40번 요청
curl -s 'http://192.168.56.10:8404/stats;csv' \
  | awk -F, '$1=="be_front" && $2!="BACKEND" && $2!="FRONTEND"{printf "  %-10s 세션=%s\n",$2,$8}'   # HAProxy 통계에서 front 슬롯별 누적 세션
```

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
for i in $(seq 1 120); do curl -sk -o /dev/null https://192.168.0.210/api/docs/content; done   # DB 를 안 건드리는 경로로 120번 (health 는 요청당 최대 7초라 부적합)
docker service logs app_be-content --since 2m --no-task-ids 2>&1 \
  | grep -oE 'be-content\.[0-9]+' | sort | uniq -c                                           # 복제본별 받은 수 (3일차 이름은 be-content, 지금은 app_be-content)
```

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
curl -sk -o /dev/null https://192.168.0.210/api/docs/user                              # 정상 요청
curl -sk -H 'X-Forwarded-For: 1.2.3.4' -o /dev/null https://192.168.0.210/api/docs/user   # 출발지 위조 헤더
docker service logs app_be-user --since 1m --no-task-ids 2>&1 \
  | grep -oE '"client": *"[^"]*"' | sort | uniq -c                                     # 둘 다 실제 출발지만 찍혀야 함 (1.2.3.4 없음)
```

**[worker1]** (컨테이너 안 DNS 확인)
```bash
# 접속: ssh kevin@192.168.0.211
CID=$(docker ps --filter name=app_front -q | head -1)                       # 이 노드의 front 컨테이너
for i in 1 2 3 4 5 6 7 8; do docker exec $CID getent hosts tasks.be-content; done | sort | uniq -c   # 여러 번 물어 집계 (musl getent 는 한 번에 주소 하나만 보여 줌)
docker exec $CID getent hosts be-content                                    # 서비스 이름은 VIP 하나 (front 설정이 쓰는 짧은 이름)
```

결과(3일차): 엣지→프론트 52:51, 프론트→백엔드 4복제 30:30:35:35, 복제본 추가 반영 10초 이내(VIP였으면 keepalive 60초까지), 위조 헤더 차단.

---

## 3. 4일차 (12-10) — 백업 서버 만들기

**왜 전용 VM인가:** 지킬 대상(Harbor)과 백업이 같은 VM이면 VM 고장·설정 실수·점검 정지 때 함께 잃습니다. 스웜에 넣지 않고 Docker도 깔지 않아 클러스터 장애와 분리했습니다. NFS는 커널 기능이라 Docker가 필요 없습니다.

| 항목 | 값 |
|---|---|
| 호스트명 | backup (PC A) |
| OS | Ubuntu 26.04 Desktop, BIOS 부팅 |
| RAM / CPU / 디스크 | 4096 MB / 2 / 100 GB 하나 |
| 어댑터 | NAT(enp0s3) / host-only(enp0s8) / 브리지(enp0s9) |

### 3-1. 네트워크 (기본 경로는 NAT만)

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214 (매니저에서는 키 공유를 일부러 안 했으므로 내 PC 에서 접속)
nmcli -t -f NAME,UUID,DEVICE con show                                 # 프로필 UUID 와 장치 확인 (아래 <UUID> 자리에 넣을 값)
sudo nmcli con mod <enp0s8의 UUID> ipv4.method manual ipv4.addresses 192.168.56.60/24 ipv4.gateway "" ipv4.never-default yes   # host-only 고정, 게이트웨이 없음
sudo nmcli con mod <enp0s9의 UUID> ipv4.method manual ipv4.addresses 192.168.0.214/24 ipv4.gateway "" ipv4.never-default yes   # LAN 고정, 게이트웨이 없음
sudo nmcli con up <enp0s8의 UUID>                                     # 적용
sudo nmcli con up <enp0s9의 UUID>                                     # 적용
ip route                                                              # default 는 10.0.2.2 dev enp0s3 하나뿐이어야 함
```

### 3-2. 디스크 3칸

설치 때 100G 하나를 OS / Harbor 백업 / DB 백업으로 나눴습니다. 한쪽이 가득 차도 다른 쪽 백업은 계속 성공합니다.

| 파티션 | 크기 | 파일시스템 | 마운트 |
|---|---|---|---|
| sda1 | 27.9G | ext4 | / |
| sda2 | 1M | — | BIOS boot |
| sda3 | 41.9G | xfs | /NFS/harbor |
| sda4 | 30.1G | xfs | /NFS/db |

**[backup]** (데이터 파티션에 nofail, pass 0)
```bash
# 접속: ssh kevin@192.168.0.214
sudo cp /etc/fstab /etc/fstab.bak-$(date +%F)                         # 고치기 전 사본
lsblk -f                                                              # sda3·sda4 의 UUID 확인 (아래 <UUID3> <UUID4>)
sudo sed -i 's|^\(/dev/disk/by-uuid/<UUID3> /NFS/harbor xfs\) defaults 0 1$|\1 defaults,nofail 0 0|' /etc/fstab   # 마운트 실패해도 부팅 계속, 부팅 fsck 안 함
sudo sed -i 's|^\(/dev/disk/by-uuid/<UUID4> /NFS/db xfs\) defaults 0 1$|\1 defaults,nofail 0 0|' /etc/fstab       # 같은 처리
sudo systemctl daemon-reload && sudo findmnt --verify                 # fstab 검사
```

- `nofail`: 데이터 파티션이 안 올라와도 응급 모드로 빠지지 않아 SSH로 고칠 수 있습니다.
- `pass 0`: XFS는 부팅 때 fsck를 하지 않고 마운트할 때 저널로 복구합니다.

**[backup]** (빈 마운트 지점 보호)
```bash
# 접속: ssh kevin@192.168.0.214
sudo umount /NFS/harbor /NFS/db           # 마운트 지점 아래 빈 폴더를 드러냄
sudo chattr +i /NFS/harbor /NFS/db        # 변경 불가 속성 → 파티션이 안 붙으면 그 자리에 쓰기 실패
sudo mount -a                             # 다시 마운트
```

목적: 데이터 파티션이 안 붙은 상태에서 백업이 루트(28G)에 조용히 쌓여 서버가 멈추는 사고를 막습니다.

### 3-3. NFS 서버 설치 (v4 전용)

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo apt install -y nfs-kernel-server xfsprogs   # NFS 서버, XFS 도구
sudo nfsconf --set nfsd vers3 n                  # /etc/nfs.conf [nfsd] vers3=n → NFSv3 끔 (2049 하나만 쓰게)
sudo systemctl restart nfs-server                # 반영
```

### 3-4. 폴더와 backup 서버 hosts

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo mkdir -p /NFS/harbor/{registry,db,config}            # Harbor 백업 칸 하위 폴더
sudo mkdir -p /NFS/db/{mariadb,mongo,kafka}               # DB 백업 칸 하위 폴더 (elastic·valkey·gitea 는 6일차에 지움 → 처음부터 안 만듦)
sudo chmod 770 /NFS/harbor /NFS/db                        # 소유자·그룹만
sudo find /NFS/harbor /NFS/db -mindepth 1 -type d -exec chmod 770 {} +   # 하위 폴더도 770
```

- 소유자는 5일차에 백업 전용 계정 2000:2000으로 맞춥니다(5-1절).

backup 서버의 `/etc/hosts` (같은 PC A는 host-only, PC B는 LAN):
```
192.168.56.50   harbor.internal
192.168.56.10   swarm-manager manager
192.168.56.21   worker1
192.168.0.212   worker2
192.168.0.213   worker3
192.168.0.219   mon
192.168.0.217   test
```

---

## 4. 5일차 (12-11 ~ 12) — NFS 개통과 자동 백업

### 4-1. NFS 서버 마무리와 공유

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo cat /proc/fs/nfsd/versions                           # -3 +4 +4.1 +4.2 → v3 꺼짐 확인
sudo systemctl disable --now rpcbind.socket rpcbind.service && sudo systemctl mask rpcbind.socket rpcbind.service   # v4 에 필요 없는 rpcbind(111) 막기
sudo groupadd -g 2000 scenespot-bk && sudo useradd -u 2000 -g 2000 -M -s /usr/sbin/nologin scenespot-bk   # 백업 전용 계정 (확인 필요: 생성 명령 원문 없음, 값은 보고서와 같음)
sudo chown -R 2000:2000 /NFS/harbor /NFS/db               # 백업 칸 소유자를 2000 으로
sudo install -d -o 2000 -g 2000 -m 770 /NFS/harbor/gitea  # Gitea 백업 폴더 추가
```

- 계정 `scenespot-bk`(uid·gid 2000, 로그인 불가)는 **서버 8대 모두에 같은 번호로** 만듭니다. NFS는 이름이 아니라 번호로 권한을 판단하기 때문입니다.

`/etc/exports.d/backup.exports` (원문):
```
/NFS/harbor  192.168.56.50(rw,sync,root_squash,anonuid=2000,anongid=2000,no_subtree_check,mountpoint)
/NFS/db      192.168.0.217(rw,sync,root_squash,anonuid=2000,anongid=2000,no_subtree_check,mountpoint) 192.168.56.21(rw,sync,root_squash,anonuid=2000,anongid=2000,no_subtree_check,mountpoint) 192.168.0.212(rw,sync,root_squash,anonuid=2000,anongid=2000,no_subtree_check,mountpoint) 192.168.0.213(rw,sync,root_squash,anonuid=2000,anongid=2000,no_subtree_check,mountpoint)
```

| 옵션 | 뜻 |
|---|---|
| `rw,sync` | 읽기·쓰기, 디스크에 쓴 뒤 응답 |
| `root_squash,anonuid=2000,anongid=2000` | 클라이언트 root 를 서버 root 로 인정하지 않고 2000 으로 바꿈 |
| `no_subtree_check` | 하위 경로 검사 생략 (이름 바뀜 문제 방지, 권장값) |
| `mountpoint` | 그 경로가 실제 마운트 지점일 때만 공유 → 파티션이 안 붙으면 공유 안 함 (chattr +i 와 이중 보호) |

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo exportfs -ra                         # 공유 목록 적용
sudo exportfs -v                          # /NFS/harbor 1곳, /NFS/db 4곳
```

### 4-2. NFS 방화벽 (backup 서버)

backup은 Docker 호스트가 아니므로 INPUT 체인에 전용 체인을 둡니다. 스크립트 원문은 **부록 A-2**에 있습니다.

`/etc/systemd/system/scenespot-nfs-fw.service` 는 보고서에 원문이 없습니다 **(확인 필요)**. 스웜 노드의 `scenespot-fw.service`(7-4절)와 같은 틀에서 `After=docker.service`·`Requires=docker.service` 두 줄을 `After=network-pre.target` 정도로 바꾼 형태일 것으로 보입니다. 서버에서 `systemctl cat scenespot-nfs-fw.service` 로 확인하세요.

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo install -m 755 ~/scenespot-nfs-fw.sh /usr/local/sbin/scenespot-nfs-fw.sh   # 스크립트 설치 (부록 A-2 내용)
sudo systemctl enable --now scenespot-nfs-fw.service                            # 부팅 때마다 실행 + 지금 실행
sudo iptables -S SCENESPOT-NFS                                                  # 허용 5줄 + DROP 1줄
```

### 4-3. 클라이언트 5대 (harbor, test, worker1~3)

**[각 클라이언트]**
```bash
# 접속: ssh kevin@<그 서버 IP>
sudo apt install -y nfs-common            # NFS 클라이언트
sudo mkdir -p /NFSBACKUP                  # 마운트 지점 (/BACKUP 은 로컬 파티션이라 이름을 다르게)
echo 'backup:/NFS/db /NFSBACKUP nfs4 vers=4.2,hard,_netdev,nofail,x-systemd.automount,x-systemd.mount-timeout=30 0 0' | sudo tee -a /etc/fstab   # harbor 만 backup:/NFS/harbor
sudo systemctl daemon-reload && sudo systemctl restart remote-fs.target   # 마운트 유닛 생성·적용
sudo systemctl disable --now rpcbind.socket rpcbind.service && sudo systemctl mask rpcbind.socket rpcbind.service   # nfs-common 이 켠 rpcbind 막기
```

| fstab 옵션 | 뜻 |
|---|---|
| `vers=4.2` | 버전 고정 |
| `hard` | 서버가 잠깐 끊겨도 쓰기를 포기하지 않음 → 잘린 백업 파일 방지 (대신 스크립트가 시간 제한을 둠) |
| `_netdev` | 네트워크가 올라온 뒤 마운트 |
| `nofail` + `x-systemd.automount` | backup 서버가 꺼져 있어도 노드 부팅·DB 기동이 안 막힘, 처음 접근할 때 마운트 |
| `x-systemd.mount-timeout=30` | 30초 안에 안 붙으면 포기 |

**[각 클라이언트]** (확인)
```bash
# 접속: ssh kevin@<그 서버 IP>
findmnt /NFSBACKUP                                   # nfs4, vers=4.2, hard
sudo -u scenespot-bk touch /NFSBACKUP/nfs_test_$(hostname).txt   # root 없이 쓰기
ls -ln /NFSBACKUP | tail -3                          # 서버 쪽 소유자 2000 2000
ss -lntu | grep -c ':111 '                           # 0 이어야 함 (rpcbind 꺼짐)
```

### 4-4. Harbor 자동 백업 (매일 03:30)

스크립트 원문은 **부록 A-3** (`/usr/local/sbin/scenespot-backup-harbor.sh`, 6일차 레지스트리 스냅숏·SonarQube 포함본)입니다.

`/etc/systemd/system/scenespot-backup-harbor.service`:
```ini
[Unit]
Description=SceneSpot backup - Harbor DB/registry/config + Gitea
Wants=network-online.target
After=network-online.target docker.service
RequiresMountsFor=/NFSBACKUP

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/scenespot-backup-harbor.sh
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
TimeoutStartSec=30min
```

`/etc/systemd/system/scenespot-backup-harbor.timer`:
```ini
[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
```

- `Persistent=true`: 꺼져 있어 놓친 실행을 켜진 뒤 보충합니다. `RequiresMountsFor`: NFS가 붙어 있을 때만 실행합니다. `Nice`·`IOScheduling*`: 운영 부하보다 뒤로 미룹니다.

**[harbor]**
```bash
# 접속: ssh kevin@192.168.0.215
sudo install -m 755 ~/scenespot-backup-harbor.sh /usr/local/sbin/   # 스크립트 설치
sudo systemctl daemon-reload                                        # 유닛 파일 다시 읽기
sudo systemctl enable --now scenespot-backup-harbor.timer           # 매일 03:30 가동
sudo systemctl start scenespot-backup-harbor.service                # 타이머와 같은 경로로 지금 1회
journalctl -u scenespot-backup-harbor.service -n 20 --no-pager      # 5종 OK 확인
systemctl list-timers | grep scenespot                              # 다음 실행 시각
```

### 4-5. 스웜 정의 보관 (바꿀 때마다)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
tar czf /tmp/swarm-defs_$(date +%F_%H%M).tgz -C /home/kevin/scenespot bin   # 배포 스크립트 폴더 묶기
F=$(ls -t /tmp/swarm-defs_*.tgz | head -1); scp "$F" kevin@192.168.0.214:/tmp/ && rm -f "$F"   # backup 으로 보내고 로컬 사본 삭제
ssh kevin@192.168.0.214 "sudo install -d -o 2000 -g 2000 -m 770 /NFS/db/swarm && sudo install -o 2000 -g 2000 -m 600 /tmp/${F##*/} /NFS/db/swarm/ && sudo rm -f /tmp/${F##*/}"   # 2000 소유 600 으로 보관
```

- 지금은 스택 파일·스크립트를 Gitea `infra/swarm/` 에도 올려 두었습니다(6-9절, 7-8절).

---

## 5. 6일차 (12-12) — DB 고정 라벨, SonarQube 백업, 레지스트리 스냅숏

### 5-1. DB 고정 라벨을 배포 스크립트에

`/home/kevin/scenespot/bin/deploy.env` 끝에 추가:
```bash
# DB 고정 라벨: "노드 라벨=값" 한 줄에 하나. 「컨테이너 볼륨 ↔ 호스트 경로표」와 같게 유지
NODE_DB_LABELS="
worker1 db.mongo=1
worker1 db.mariadb=master
worker1 db.kafka=1
worker2 db.mongo=2
worker2 db.mariadb=slave
worker2 db.kafka=2
worker3 db.mongo=3
worker3 db.es=1
worker3 db.kafka=3
"
```

`bin/39-node-labels.sh` 의 "=== 적용 후 상태 ===" 줄 앞에 넣은 블록은 **부록 A-4** 에 있습니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/scenespot/bin                      # 스크립트 폴더
bash -n 39-node-labels.sh && echo "문법 OK"        # 실행하지 않고 문법만 검사
./39-node-labels.sh                               # --apply 없이 = 지금 라벨과 목표를 비교만
./39-node-labels.sh --apply                       # 다른 곳이 있으면 실제 적용
```

- 손으로 바로 붙이려면 `docker node update --label-add db.mongo=1 worker1` 처럼 한 줄씩 칩니다.
- 8일차에 `app=true` 를 worker1~4에 붙였습니다: `docker node update --label-add app=true worker3` (worker3은 24시간 최소 여유 메모리 5.27GiB를 측정한 뒤 추가).

### 5-2. backup 서버 폴더 정리와 SonarQube 칸

**[backup]**
```bash
# 접속: ssh kevin@192.168.0.214
sudo rmdir /NFS/db/elastic /NFS/db/gitea /NFS/db/valkey 2>/dev/null   # 백업 안 하는 대상의 빈 폴더 (처음부터 안 만들었으면 생략)
sudo install -d -o 2000 -g 2000 -m 770 /NFS/harbor/sonarqube          # SonarQube 백업 폴더
```

### 5-3. Harbor 백업 스크립트 변경 (레지스트리 스냅숏 + SonarQube)

부록 A-3 의 `registry()`·`sonarqube()` 함수가 이 변경입니다.

| 옵션·표기 | 뜻 |
|---|---|
| `rsync -r -l` | 하위 폴더까지, 심볼릭 링크는 링크로 |
| `-c` | 크기·시각 대신 체크섬으로 같은 파일 판단 (이 NFS 에서는 수정 시각이 보존되지 않아 시각 비교 불가) |
| `--link-dest=<직전 스냅숏>` | 같은 파일이 있으면 복사하지 않고 하드링크 → 스냅숏 하나가 늘 때 새 레이어만큼만 공간 사용 |
| `"$new.part/"` → `mv` | 끝까지 성공했을 때만 정식 이름 |
| `head -n -7` | 최근 7개를 뺀 나머지 = 삭제 대상 (성공했을 때만 지움) |
| `pg_dump -Fc` | 압축된 custom 형식, `pg_restore` 로 표 단위 복원 가능 |

**[harbor]**
```bash
# 접속: ssh kevin@192.168.0.215
sudo bash -n /usr/local/sbin/scenespot-backup-harbor.sh && echo "문법 OK"   # 문법 검사
sudo systemctl start scenespot-backup-harbor.service                        # 타이머와 같은 경로로 실행
ls -1d /NFSBACKUP/registry/20*                                              # 날짜별 스냅숏 폴더
sudo stat -c '%h %i %n' $(sudo find /NFSBACKUP/registry -name data -path '*blobs*' | head -2)   # 두 스냅숏의 같은 레이어: 링크 수 2, inode 같음
```

복원 방법(기록):
- 레지스트리: `rsync -rl /NFSBACKUP/registry/<날짜>/ /data/registry/` + 같은 시각의 harbor-db 덤프 복원
- SonarQube: SonarQube 정지 → `pg_restore -U sonar -d sonar --clean <덤프>` → 데이터 폴더의 `es8` 내용 삭제 → 재시작(인덱스 재생성)

---

## 6. 7일차 (12-13 ~ 14) — 전 서비스 스웜 스택, 자동화

### 6-1. worker3 다시 넣기 (주소 세 개 명시)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
TOKEN=$(docker swarm join-token -q worker)                    # 워커 가입 토큰 (변수에만)
ssh kevin@192.168.0.213 "docker swarm join --token $TOKEN \
  --advertise-addr 192.168.0.213 \
  --listen-addr 192.168.0.213:2377 \
  --data-path-addr 192.168.0.213 \
  192.168.0.210:2377"                                          # 세 주소 모두 worker3 자신의 LAN IP
unset TOKEN                                                    # 변수 지우기
docker node update --label-add role=data --label-add db.es=1 \
  --label-add db.kafka=3 --label-add db.mongo=3 worker3        # 라벨 복원 (노드가 새로 들어오면 라벨이 없음)
```

| 옵션 | 뜻 |
|---|---|
| `--advertise-addr` | 다른 노드에게 알리는 내 주소 (관리 통신) |
| `--listen-addr` | 스웜 관리 포트를 여는 주소:포트 |
| `--data-path-addr` | 오버레이 데이터(VXLAN, 4789/udp)를 주고받는 주소 |

### 6-2. 스택 파일 위치와 배포 명령

스택 파일은 매니저 `/home/kevin/stack/` 에 있고, Gitea `infra/swarm/` 에 사본이 있습니다.

| 스택 이름 | 파일 | 담당 | 내용 |
|---|---|---|---|
| monitoring | `stack/monitoring/central-stack.yml` | 나라 (설정은 팀장님) | Prometheus·Grafana·Loki·Tempo + worker4 수집기 |
| mon-agent | `stack/monitoring/monitoring-stack.yml` | 나라 (설정은 팀장님) | alloy·cadvisor·docker-events, global, host 망 |
| db | `stack/db-stack.yml` | DB 담당 | MariaDB 2, Mongo 3, Kafka 3, ES |
| maxscale | `stack/maxscale-stack.yml` | DB 담당 (12-17) | MariaDB 자동 승격 프록시 |
| data-app | `stack/data-app-stack.yml` | DB 담당 | kafka-connect, monstache |
| db-monitor | `stack/monitoring/db-monitor/db-monitor.yml` | 팀장님 | alloy, sql·json exporter |
| app | `stack/app-stack.yml` | 나라 | valkey, be-user·be-content·be-search, front |
| edge | `stack/haproxy-stack.yml` | 나라 | HAProxy |
| portainer | `stack/tools/portainer-stack.yml` | 나라 (시연용) | Portainer 서버·에이전트 |

**[swarm-manager]** (한 스택만 올릴 때. 전부는 7-5절·8-6절의 50 스크립트)
```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack                                          # 앱·DB 스택 폴더 (모니터링 계열은 그 폴더로 이동: 상대 경로 설정 파일 때문)
cp db-stack.yml db-stack.yml.bak-$(date +%m%d-%H%M)           # 고치기 전 사본
docker stack deploy -c db-stack.yml db --with-registry-auth --detach=false   # 바뀐 서비스만 교체, 다 뜰 때까지 진행 표시
docker stack services db                                      # 레플리카 n/n 확인
```

### 6-3. app-stack.yml 핵심 (발췌)

```yaml
x-be-deploy: &be-deploy            # 백엔드 3종·front 공통 배포 설정 (YAML 앵커)
  replicas: 2
  placement:
    constraints:
      - node.role == worker
      - node.labels.app == true    # worker1~4 (8일차부터. 7일차는 role == app)
    preferences:
      - spread: node.id            # 노드마다 고르게 퍼뜨림 (선호, 필수 아님)
  update_config: { parallelism: 1, delay: 10s, order: start-first, failure_action: rollback }
  restart_policy: { condition: any, delay: 5s }

services:
  be-user:
    image: harbor.internal:8443/p4/be-user:v0.4.7-sec
    environment:
      MARIADB_HOST: maxscale       # 12-17 DB 담당이 mariadb → maxscale 로 변경 (쓰기 리스너 3306)
      MARIADB_PASSWORD_FILE: /run/secrets/mariadb_password   # 값 대신 파일 경로 (*_FILE 규칙)
      JWT_SECRET_FILE: /run/secrets/jwt_secret
    secrets:
      - { source: mariadb_password_v1, target: mariadb_password }   # /run/secrets/mariadb_password 로 나타남
      - { source: jwt_secret_v1, target: jwt_secret }
    networks: [frontend, backend, monitoring]
    deploy:
      <<: *be-deploy

  valkey:
    image: harbor.internal:8443/p4/valkey:v0.1.0-sec
    user: "999:1000"               # root 가 아닌 valkey 계정 (8일차)
    command:
      - sh
      - -c
      - exec valkey-server /usr/local/etc/valkey/valkey.conf --requirepass "$$(cat /run/secrets/valkey_password_v1)"
    secrets:
      - { source: valkey_password_v1, target: valkey_password_v1, uid: "999", gid: "1000", mode: 0400 }
    networks: [backend]

  front:
    image: harbor.internal:8443/p4/frontend-swarm:v0.3.13-sec
    networks: [frontend]           # DB 망에 안 붙음 → front 가 뚫려도 DB 에 직접 못 닿음

networks:
  frontend: { external: true }     # 스택이 만들지 않고 이미 있는 망을 이름으로 씀 (stack rm 에도 안 지워짐)
  backend: { external: true }
  monitoring: { external: true }
```

- 위는 발췌입니다. 환경변수 전체와 자원 상한은 서버 파일(`cat /home/kevin/stack/app-stack.yml`)을 보세요.
- `$$(cat …)`: 스택 파일에서 `$` 는 변수 치환 기호라 `$$` 로 써야 컨테이너 셸에 `$(…)` 가 그대로 갑니다.
- 카카오 JS 키는 12-16부터 secret `kakao_js_key_v1` 로 넣습니다. Gitea 사본에는 `__KAKAO_JS_KEY__` 자리표시자만 둡니다.

### 6-4. 7일차에 추가한 secret

| secret | 쓰는 곳 |
|---|---|
| `mariadb_bk_pw_v1` | MariaDB 백업 계정 bk (호스트 백업 스크립트는 root 600 파일을 씀) |
| `mongo_uri_v2` | be-content — 호스트를 mongo1·mongo2·mongo3 셋으로 바꾼 URI |
| `grafana_admin_pw_v1` | monitoring_grafana (`GF_SECURITY_ADMIN_PASSWORD__FILE`) |
| `slack_webhook_v1` | monitoring_grafana 알림 |

만드는 방법은 2-4절과 같습니다 (`read -rs` → 표준입력 → `unset`).

### 6-5. 외부 경로와 복제 확인

**[test]** (밖에서 들어오는 사용자 위치)
```bash
# 접속: ssh kevin@192.168.0.217
for i in 1 2 3 4 5 6; do for s in user content search; do
  curl -sk -o /dev/null -w "$s %{http_code}\n" https://192.168.0.210/api/health/$s   # 백엔드 3종 health
done; done                                                                       # 18번 모두 200
```

**[worker2]** (slave 복제 상태)
```bash
# 접속: ssh kevin@192.168.0.212
docker exec -it $(docker ps -q -f name=db_mariadb-slave) bash          # slave 컨테이너 안으로
export MYSQL_PWD="$(cat /run/secrets/mariadb_root_pw_v1)"               # 비밀번호를 환경변수로 (명령줄에 안 보임, 이 셸에서만)
mariadb -uroot -e 'SHOW SLAVE STATUS\G' | grep -E 'Running|Behind|Last_Error'   # IO·SQL Yes, 지연 0, 오류 없음
exit                                                                    # 나오면 MYSQL_PWD 도 사라짐
```

**[worker1]** (Mongo 레플리카셋)
```bash
# 접속: ssh kevin@192.168.0.211
docker exec -it $(docker ps -q -f name=db_mongo1) bash                  # mongo1 컨테이너 안으로
mongosh --quiet -u root -p "$(cat /run/secrets/mongo_root_pw_v1)" --authenticationDatabase admin --eval 'rs.status().members.forEach(m => print(m.name, m.stateStr))'   # PRIMARY 1 + SECONDARY 2
exit                                                                    # 나가기
```

- mongosh의 `-p "$(cat …)"` 는 컨테이너 안 프로세스 목록에 잠깐 보입니다. 발표 이후 개선 대상입니다.

### 6-6. 매일 04:00 수집 자동화 (collector → refiner)

동작: 매니저의 systemd 타이머가 `/usr/local/sbin/scenespot-daily-ott.sh` 를 실행 → `docker stack deploy -c job-collector.yml` (replicated-job) → 끝나면 30초 뒤 refiner → 각 job 로그를 `/var/log/scenespot/daily_ott_*.log` 에 저장(14일) → job 스택 삭제 → 결과를 `/var/lib/scenespot-backup/daily_ott.prom` 에 기록. 스크립트 본문은 보고서에 요지만 있어 서버 파일을 보세요(`sudo cat /usr/local/sbin/scenespot-daily-ott.sh`).

`/etc/systemd/system/scenespot-daily-ott.service`:
```ini
[Unit]
Description=SceneSpot daily OTT collect (collector -> refiner)
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
Environment=DOCKER_CONFIG=/home/kevin/.docker
ExecStart=/usr/local/sbin/scenespot-daily-ott.sh
TimeoutStartSec=100min
```

`/etc/systemd/system/scenespot-daily-ott.timer`:
```ini
[Timer]
OnCalendar=*-*-* 04:00:00 Asia/Seoul
Persistent=true

[Install]
WantedBy=timers.target
```

- `DOCKER_CONFIG=/home/kevin/.docker`: root로 도는 서비스가 kevin의 Harbor 로그인 정보를 쓰게 합니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
sudo systemctl daemon-reload                             # 유닛 다시 읽기
sudo systemctl enable --now scenespot-daily-ott.timer    # 매일 04:00
sudo systemctl start scenespot-daily-ott.service         # 수동 1회 검증 (12-14 실측 27분 21초)
cat /var/lib/scenespot-backup/daily_ott.prom             # 성공 1
```

### 6-7. DB 백업 자동화 (worker2 덤프 03:00, worker1 binlog 매시 15분)

| 서버 | 대상 | 주기 | 저장 | 보관 |
|---|---|---|---|---|
| worker2 | MariaDB 전체 (slave에서) · Mongo scenespot_raw (secondary) | 매일 03:00 (+최대 5분) | `/BACKUP/scenespot` → `/NFSBACKUP/{mariadb,mongo}` | 로컬 3일 / NFS 14일 |
| worker1 | MariaDB binlog (master) | 매시 15분 | `/NFSBACKUP/mariadb/binlog/worker1` | 7일 |

**[worker2]** (비밀번호 파일, root 만 읽기)
```bash
# 접속: ssh kevin@192.168.0.212
sudo install -d -m 700 /etc/scenespot-backup                            # 폴더 root 전용
sudo install -m 600 /dev/null /etc/scenespot-backup/mariadb-bk.cnf      # 빈 파일 600
sudo install -m 600 /dev/null /etc/scenespot-backup/mongo-bk.pw         # 빈 파일 600
sudoedit /etc/scenespot-backup/mariadb-bk.cnf                           # 두 줄: [client] 다음 줄에 user=bk, password="<값>" (# 문자가 있으면 따옴표 필수)
sudoedit /etc/scenespot-backup/mongo-bk.pw                              # Mongo bk 비밀번호 한 줄
```

`mariadb-bk.cnf` 모양 (값은 Notion 공지):
```ini
[client]
user=bk
password="<값>"
```

스크립트·서비스 원문은 **부록 A-5 ~ A-8** 입니다. 타이머(7일차 보고서 원문):

`/etc/systemd/system/scenespot-backup-db.timer` (worker2):
```ini
[Timer]
OnCalendar=*-*-* 03:00:00 Asia/Seoul
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
```

`/etc/systemd/system/scenespot-backup-binlog.timer` (worker1):
```ini
[Timer]
OnCalendar=*-*-* *:15:00
Persistent=true

[Install]
WantedBy=timers.target
```

- 두 타이머의 `[Install]` 두 줄은 보고서 발췌에 빠져 있어 harbor 타이머와 같게 적었습니다 **(확인 필요: `systemctl cat` 으로 대조)**.

**[worker2]**
```bash
# 접속: ssh kevin@192.168.0.212
sudo install -m 755 ~/scenespot-backup-db.sh /usr/local/sbin/            # 스크립트 (부록 A-5)
sudo install -m 644 ~/scenespot-backup-db.service ~/scenespot-backup-db.timer /etc/systemd/system/   # 유닛 2개
sudo systemctl daemon-reload                                             # 다시 읽기
sudo systemctl enable --now scenespot-backup-db.timer                    # 매일 03:00
sudo systemctl start scenespot-backup-db.service                         # 지금 1회
cat /var/lib/scenespot-backup/*.prom | grep success                      # mariadb·mongo-raw·nfs-sync-db 모두 1
```

**[worker1]**
```bash
# 접속: ssh kevin@192.168.0.211
sudo install -m 755 ~/scenespot-backup-binlog.sh /usr/local/sbin/        # 스크립트 (부록 A-7)
sudo install -m 644 ~/scenespot-backup-binlog.service ~/scenespot-backup-binlog.timer /etc/systemd/system/   # 유닛 2개
sudo systemctl daemon-reload                                             # 다시 읽기
sudo systemctl enable --now scenespot-backup-binlog.timer                # 매시 15분
sudo systemctl start scenespot-backup-binlog.service                     # 지금 1회
cat /var/lib/scenespot-backup/binlog.prom                                # success 1
```

| 덤프 옵션 | 뜻 |
|---|---|
| `--single-transaction` | 트랜잭션 하나로 읽어 잠금 없이 일관된 시점 (InnoDB) |
| `--master-data=2 --gtid` | 덤프 시점 binlog 위치·GTID 를 주석으로 남김 → 덤프 + binlog 로 시점 복구(PITR) |
| `--routines --triggers --events` | 프로시저·트리거·이벤트 포함 |
| `readPreference=secondary` | Mongo 를 secondary 에서 읽음 (primary 부하 회피) |
| `--archive --gzip` | 압축 파일 하나로 |
| `rsync --size-only` (binlog) | binlog 는 뒤에 덧붙이기만 하는 파일 → 크기가 바뀐 것만 복사 |

### 6-8. 모니터링 스웜 이전

| 스택 | 파일 | 모드 | 서비스 |
|---|---|---|---|
| mon-agent | `monitoring/monitoring-stack.yml` | global, `node.labels.role != mon` (매니저+worker1~3) | alloy, cadvisor, docker-events (host 망) |
| monitoring | `monitoring/central-stack.yml` | replicated 1, `role == mon` | prometheus, grafana, loki, tempo + worker4 자신의 alloy·cadvisor·docker-events |

monitoring-stack.yml 발췌 (host 망 쓰는 법):
```yaml
services:
  alloy:
    hostname: "{{.Node.Hostname}}"           # 지표·로그에 실제 노드 이름
    environment:
      PROM_URL: http://192.168.0.219:9090/api/v1/write
      LOKI_URL: http://192.168.0.219:3100/loki/api/v1/push
      CADVISOR_ADDR: 127.0.0.1:8081          # 자기 노드의 cAdvisor
    networks: [hostnet]
    deploy:
      mode: global
      placement:
        constraints: [node.labels.role != mon]
  cadvisor:
    command: ["--listen_ip=127.0.0.1", "--port=8081"]   # 노드 안에서만 열림
    networks: [hostnet]
    deploy:
      mode: global
networks:
  hostnet:
    external: true
    name: host                               # 호스트 네트워크 사용 (VIP 가 다른 노드로 보내는 문제 회피)
```

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack/monitoring                                                       # config.alloy 같은 상대 경로 파일 때문에 그 폴더에서
docker stack deploy --with-registry-auth -c monitoring-stack.yml mon-agent            # 노드 4대 수집기
docker stack deploy --with-registry-auth -c central-stack.yml monitoring              # worker4 중앙 7개
docker service ls --filter name=mon-agent_ --filter name=monitoring_                  # 4/4, 1/1
```

### 6-9. Gitea 올리기 (PR)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
git config --global user.name nara                              # 커밋 작성자 이름
git config --global credential.helper 'cache --timeout=7200'    # 비밀번호를 메모리에 2시간만 (파일 저장 store 는 쓰지 않음)
cd ~/docker_project_team1                                       # 팀 저장소
git switch -c feat/nara-swarm-infra                             # 작업 브랜치 만들고 이동
git add infra/swarm                                             # 올릴 폴더 (키는 자리표시자인지 먼저 확인)
git commit                                                      # 메시지 입력 창
git push -u origin feat/nara-swarm-infra                        # 원격에 브랜치 올림 → Gitea 웹에서 PR → 머지
git credential-cache exit                                       # 메모리의 비밀번호 바로 삭제
git switch main && git pull                                     # 머지 결과 받기
git branch -d feat/nara-swarm-infra                             # 로컬 브랜치 정리
```

---

## 7. 8일차 (12-15 ~ 16) — 보안 설정, 방화벽, 리허설

### 7-1. daemon.json 최종본 (노드 5대)

`/etc/docker/daemon.json`:
```json
{
  "bip": "10.90.0.1/24",
  "default-address-pools": [
    { "base": "10.90.0.0/16", "size": 24 }
  ],
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "no-new-privileges": true
}
```

| 키 | 뜻 |
|---|---|
| `bip` | docker0 주소. 안 쓰는 브리지라 /24로 최소화 (기본 172.17.0.0/16 은 사내망·VPN 과 자주 겹침) |
| `default-address-pools` | docker_gwbridge 같은 노드 로컬 망을 10.90.0.0/16 안에서 /24씩 → gwbridge 10.90.1.0/24 |
| `log-opts` | 컨테이너 로그 10MB × 3개 |
| `no-new-privileges` | 모든 컨테이너에서 setuid 등으로 권한을 올리지 못하게 (스택의 `security_opt` 는 stack deploy 가 무시해서 노드 기본값으로 켬) |

**[노드 5대 각각]**
```bash
# 접속: ssh kevin@192.168.0.21x (매니저는 .210)
sudo cp /etc/docker/daemon.json /etc/docker/daemon.json.bak-$(date +%F) 2>/dev/null   # 있던 파일 사본
sudo nano /etc/docker/daemon.json                     # 위 내용으로 저장
python3 -m json.tool /etc/docker/daemon.json >/dev/null && echo "JSON OK"   # 문법 검사 (틀리면 도커가 안 뜸)
sudo systemctl restart docker                         # 반영 (그 노드 컨테이너 재시작, 한 대씩)
```

**[swarm-manager]** (노드 5대 전체 컨테이너 확인)
```bash
# 접속: ssh kevin@192.168.0.210
for ip in 210 211 212 213 219; do echo "== $ip"; ssh kevin@192.168.0.$ip 'for c in $(docker ps -q); do p=$(docker inspect -f {{.State.Pid}} $c); grep NoNewPrivs /proc/$p/status; done | sort | uniq -c'; done   # 호스트의 /proc 로 읽음 → 모두 "NoNewPrivs: 1"
```

- 3일차에 매니저만 docker0·gwbridge가 172.17·172.18이었습니다. 지금은 5대 모두 docker0 10.90.0.1, gwbridge 10.90.1.0/24입니다(12-16·17 실측). 매니저 gwbridge를 바꾼 절차는 보고서에 없습니다 **(확인 필요)**. gwbridge는 노드가 스웜에 들어갈 때 만들어지므로, 이미 만들어진 것을 바꾸려면 그 브리지를 다시 만들어야 합니다.

### 7-2. HAProxy 이미지 직접 만들기

`Dockerfile` (원문):
```dockerfile
FROM harbor.internal:8443/p4/base/haproxy:3.4-alpine
ARG REVISION=unknown
ARG CREATED=unknown
LABEL org.opencontainers.image.title="scenespot-haproxy" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.created="${CREATED}"
USER root
RUN apk upgrade --no-cache
COPY --chown=haproxy:haproxy --chmod=0440 haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg
USER haproxy
```

`.dockerignore` (같은 폴더의 인증서·백업 파일이 빌드에 섞이지 않게):
```
*
!Dockerfile
!haproxy.cfg
```

**[swarm-manager]** (빌드·푸시: **확인 필요** — 보고서에 빌드 명령 원문이 없어 표준 형태로 적음)
```bash
# 접속: ssh kevin@192.168.0.210
cd ~/build/haproxy                                         # Dockerfile·haproxy.cfg 가 있는 폴더 (경로 확인 필요)
docker build --build-arg REVISION=$(git -C ~/docker_project_team1 rev-parse --short HEAD) \
  --build-arg CREATED=$(date -u +%FT%TZ) \
  -t harbor.internal:8443/p4/haproxy:v2.0.0 .              # 커밋·시각을 라벨로 넣어 빌드
docker run --rm harbor.internal:8443/p4/haproxy:v2.0.0 haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg   # 설정 문법 검사
docker push harbor.internal:8443/p4/haproxy:v2.0.0         # Harbor 로
```

- 검사(Harbor 스캔·Trivy)를 통과한 **같은 이미지**에 `v2.0.0-sec` 태그를 붙였습니다. 다시 빌드하지 않는 이유: 검사한 것과 운영에 올리는 것이 같은 다이제스트여야 하기 때문입니다.
- 지금 운영 이미지 라벨: title `scenespot-haproxy`, revision `80f938a`, HAProxy 3.4.9 LTS.

### 7-3. edge 스택 (haproxy-stack.yml, 원문)

```yaml
services:
  haproxy:
    image: harbor.internal:8443/p4/haproxy:v2.0.0-sec
    sysctls:
      net.ipv4.ip_unprivileged_port_start: "0"   # root 아닌 사용자가 80·443 을 열 수 있게 (이 컨테이너 안에서만)
    secrets:
      - source: haproxy_pem_v1
        target: haproxy_pem                       # /run/secrets/haproxy_pem (cfg 의 crt 경로)
    ports:
      - { target: 80, published: 80, protocol: tcp, mode: host }       # http → https 리다이렉트
      - { target: 443, published: 443, protocol: tcp, mode: host }     # 서비스 입구
      - { target: 8404, published: 8404, protocol: tcp, mode: host }   # stats·/metrics (허용 대역만)
    networks: [frontend, monitoring]
    deploy:
      replicas: 1
      placement:
        constraints: [node.labels.role == edge]
      resources:
        limits: { memory: 256M }
      restart_policy: { condition: any, delay: 5s }
      update_config: { parallelism: 1, failure_action: pause, monitor: 5s, order: stop-first }
      rollback_config: { parallelism: 1, failure_action: pause, monitor: 5s, order: stop-first }
networks:
  frontend: { external: true }
  monitoring: { external: true }
secrets:
  haproxy_pem_v1: { external: true }
```

- 12-16 저녁에 `tools` 망과 config `haproxy_cfg_v4` 가 더해졌습니다(8-2절). 지금 서버 파일은 `cat /home/kevin/stack/haproxy-stack.yml` 로 보세요.
- `order: stop-first`: host 모드 포트는 한 노드에 하나만 열 수 있어 옛 태스크를 먼저 내립니다.
- `failure_action: pause`: 입구라서 자동 롤백보다 사람이 확인하고 판단합니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker service rm haproxy 2>/dev/null                     # 2일차 단독 서비스가 남아 있으면 먼저 제거 (같은 포트 충돌)
cd /home/kevin/stack                                      # 스택 폴더
docker stack deploy -c haproxy-stack.yml edge --with-registry-auth --detach=false   # edge 스택으로 배포
docker service ls --filter name=edge_                     # edge_haproxy 1/1
```

### 7-4. 방화벽: FORWARD DROP + SS-SWARM (노드 5대)

**왜:** 도커는 IP 포워딩을 자기가 켤 때만 FORWARD 기본 정책을 DROP으로 바꿉니다. 매니저·worker2에는 누군가 먼저 켜 둔 `/etc/sysctl.d/99-forward.conf` 가 있어 도커가 그 단계를 건너뛰었고, 두 대만 ACCEPT였습니다. 이러면 같은 LAN의 기기가 컨테이너 IP로 경로를 잡아 게시하지 않은 포트에 닿을 수 있습니다. 스웜 포트(2377·7946·4789)도 학원 LAN의 다른 PC에서 열려 있었습니다.

**[swarm-manager] [worker2]** (미리 켜 둔 포워딩 설정 끄기)
```bash
# 접속: ssh kevin@192.168.0.210  /  ssh kevin@192.168.0.212
cd /etc/sysctl.d                                          # sysctl 설정 폴더
sudo mv 99-forward.conf 99-forward.off-1216               # 끝이 .conf 가 아니면 부팅 때 안 읽음 (지우지 않고 이름만 바꿔 되돌리기 쉽게)
cd                                                        # 홈으로
sudo iptables -P FORWARD DROP                             # 지금 바로 기본 정책 DROP
sudo iptables -S FORWARD | head -1                        # -P FORWARD DROP
```

방화벽 스크립트는 **부록 A-1** (`/usr/local/sbin/scenespot-fw.sh`)입니다. 서비스 파일 원문:

`/etc/systemd/system/scenespot-fw.service`:
```ini
[Unit]
Description=SceneSpot custom iptables rules (DOCKER-USER)
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/scenespot-fw.sh

[Install]
WantedBy=multi-user.target
```

**[swarm-manager]** (매니저에 설치 후 나머지 4대에 배포)
```bash
# 접속: ssh kevin@192.168.0.210
sudo install -m 755 ~/scenespot-fw.sh /usr/local/sbin/scenespot-fw.sh                 # 스크립트 설치
sudo install -m 644 ~/scenespot-fw.service /etc/systemd/system/                       # 서비스 파일 설치
sudo systemctl daemon-reload && sudo systemctl enable --now scenespot-fw.service      # 부팅 때 실행 + 지금 실행
sudo systemctl restart scenespot-fw.service                                           # 스크립트를 고쳤을 때 다시 적용
for ip in 211 212 213 219; do scp ~/scenespot-fw.sh ~/scenespot-fw.service kevin@192.168.0.$ip:~/; done   # 워커 4대로 복사
for ip in 211 212 213 219; do ssh kevin@192.168.0.$ip 'sudo install -m 755 ~/scenespot-fw.sh /usr/local/sbin/ && sudo install -m 644 ~/scenespot-fw.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now scenespot-fw.service'; done   # 각 노드 설치·가동
```

**[swarm-manager]** (확인)
```bash
# 접속: ssh kevin@192.168.0.210
for ip in 210 211 212 213 219; do echo "== $ip"; ssh kevin@192.168.0.$ip 'sudo iptables -S FORWARD | head -1; sudo iptables -S SS-SWARM | wc -l; systemctl is-active scenespot-fw'; done   # DROP / 줄 수 / active
docker node ls                                            # 5대 Ready (노드 통신이 안 막혔는지)
```

**[윈도우 PC — PowerShell]** (밖에서 스웜 포트가 막혔는지)
```powershell
# 접속: 내 PC
Test-NetConnection 192.168.0.210 -Port 2377               # TcpTestSucceeded : False 여야 정상
```

- 도커가 게시한 포트는 DNAT 뒤 FORWARD로 가므로 DOCKER-USER에서 막고, 2377·7946·4789는 도커 데몬 자신이 받는 포트라 INPUT에서 막습니다.
- 12-16 밤에 ④ `SS-MON` 이 추가됐습니다(8-3절). 부록 A-1은 12-15 판이라 ④가 없습니다.

### 7-5. 전체 내리기·올리기 리허설과 데이터 비교

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
cd ~/docker_project_team1/infra/swarm/bin                 # 스크립트 폴더 (지금은 ~/scenespot/bin 사본을 씀)
./52-data-snapshot.sh > ~/r1216-before.txt                # MariaDB 표별 행 수, Mongo 컬렉션별 문서 수, ES 문서 수
time ./51-stack-down.sh --yes                             # 입구 → 앱 → DB → 모니터링 순서로 내리기
time ./50-stack-up.sh                                     # 모니터링 → DB → 앱 → 입구 순서로 올리기 + 단계별 확인
./52-data-snapshot.sh > ~/r1216-after.txt                 # 다시 세기
diff ~/r1216-before.txt ~/r1216-after.txt && echo SAME    # 차이 없으면 SAME
```

- 52 스크립트 원문은 로컬 사본이 없어 부록에 넣지 못했습니다. 서버의 `~/scenespot/bin/52-data-snapshot.sh` 를 보세요.

### 7-6. 자가복구와 수동 스케일 시연

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker service ps app_be-content --filter desired-state=running --format '{{.Name}} {{.Node}}'   # be-content 가 어느 노드에 있는지
ssh kevin@192.168.0.213 'docker kill $(docker ps -q -f name=app_be-content | head -1)'           # 위 결과의 노드 IP 로 바꿔서: 컨테이너 1개 강제 종료
docker service ps app_be-content --format '{{.Name}} {{.Node}} {{.CurrentState}}' | head -4      # 약 10초 뒤 Failed 1줄 + 새 Running (리허설 약 11초)
docker service scale app_be-content=6                                                            # 6개로 (리허설 12초)
docker service ps app_be-content --filter desired-state=running --format '{{.Node}}' | sort | uniq -c   # 노드별 개수
docker service scale app_be-content=2                                                            # 스택 파일 값으로 되돌림 (5초)
```

- `docker service scale` 은 지금 상태만 바꿉니다. 다음 `stack deploy` 때 스택 파일의 replicas(2)로 돌아갑니다.

### 7-7. 복원 리허설 3종

스크립트 원문: 53 = **부록 A-9**, 54 = **부록 A-10**. worker2 홈(`~`)에 두고 root로 실행합니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
ssh kevin@192.168.0.212 'sudo bash ~/53-restore-test.sh' > ~/r1216-restore.txt          # 로컬 최신 덤프 → 망 없는 임시 컨테이너 복원 → 행·문서 수
ssh kevin@192.168.0.212 'sudo bash ~/53-restore-test.sh /NFSBACKUP' > ~/r1216-nfs.txt   # 같은 일을 NFS 사본으로
ssh kevin@192.168.0.212 'sudo bash ~/54-pitr-test.sh' > ~/r1216-pitr.txt               # 덤프 + 덤프 GTID 이후 binlog 적용 (시점 복구)
diff ~/r1216-restore.txt ~/r1216-nfs.txt && echo SAME                                    # 로컬과 NFS 가 같은지
```

결과(12-16): 덤프 복원 MariaDB 5초·Mongo 6초, NFS 사본 5초·16초, 시점 복구 7초(03:01 덤프 + binlog → 04:00 수집분까지 운영과 같음).

실제 사고(잘못 지운 표)에서는 binlog를 먼저 최신으로 복사합니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
ssh kevin@192.168.0.211 'sudo systemctl start scenespot-backup-binlog.service; sudo journalctl -t p4backup -n 1 --no-pager'   # binlog 를 지금 바로 NFS 로 + 결과 한 줄
```

그다음 54와 같은 방식으로 임시 컨테이너에 복원하되, `mariadb-binlog` 에 `--stop-datetime` 또는 `--stop-position` 을 더해 사고 직전에서 멈춥니다. 결과를 임시 컨테이너에서 확인한 뒤 지워진 표만 덤프해 master에 넣습니다.

### 7-8. Gitea PR (git worktree)

매니저의 기존 작업 폴더에 다른 팀원의 커밋 안 된 작업이 있어 같은 저장소의 별도 작업 폴더를 만들었습니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
git -C ~/docker_project_team1 fetch                                                  # 원격 최신 받기
git -C ~/docker_project_team1 worktree add ~/pr-1216 -b feat/nara-swarm-final origin/main   # main 최신에서 새 작업 폴더 + 브랜치
cd ~/pr-1216                                                                         # 그 폴더로
sed -i -E 's/^( *KAKAO_JS_KEY: ).*/\1"__KAKAO_JS_KEY__"/' infra/swarm/app-stack.yml   # 실제 키 대신 자리표시자
git diff | grep -iE 'password|token|secret|auth' | head                              # 비밀값이 들어가지 않았는지 눈으로 확인
git add -A                                                                           # 변경 전부
git commit -m "infra: 스웜 최종(-sec) 스택 7종, HAProxy 이미지, 방화벽, 백업·복구 리허설 스크립트 반영"
git push -u origin feat/nara-swarm-final                                             # 원격에 올림 → Gitea 웹에서 PR
git credential-cache exit                                                            # 메모리 비밀번호 삭제
```

---

## 8. 12-16 저녁 ~ 12-17 — 시연 도구, 입구 정리, MaxScale

### 8-1. tools 망과 Portainer

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker network create -d overlay --internal --subnet 10.200.4.0/24 tools   # 시연 도구 전용 망 (internal: 인터넷 출구 없음)
mkdir -p /home/kevin/stack/tools && cd /home/kevin/stack/tools             # 스택 폴더
nano portainer-stack.yml                                                   # 부록 A-11 내용 저장 (__VER__ 는 2.45.5 로)
docker stack deploy -c portainer-stack.yml portainer --with-registry-auth --detach=false   # 서버 1(매니저) + 에이전트 global 5
```

- 포트를 게시하지 않습니다. HAProxy가 tools 망에도 붙어서 `https://192.168.0.210/portainer/` 로 넘겨 줍니다.
- Portainer만 root(docker.sock 필요)로 도는 시연 예외입니다. 처음 접속 5분 안에 admin 계정을 만듭니다.

### 8-2. HAProxy 설정 v4: /grafana/·/portainer/ (Grafana 3000 닫음)

- 같은 443에서 경로로 나눕니다: `/portainer/` → tools 망 → `tasks.portainer_portainer:9443`, `/grafana/` → monitoring 망 → `tasks.monitoring_grafana:3000`.
- 두 경로 모두 학원 LAN과 PC A host-only에서만 열리고 그 밖은 403입니다.
- v3 → v4 에서 바뀐 부분 (원문 diff):

```
    acl is_grafana   path_beg /grafana
    http-request deny deny_status 403 if is_grafana !from_lan
    http-request redirect location /grafana/ code 301 if { path /grafana }
    use_backend be_grafana   if is_grafana

backend be_grafana
    option httpchk GET /grafana/api/health
    timeout tunnel 1h
    server-template grafana 1 tasks.monitoring_grafana:3000 check resolvers docker init-addr libc,none
```

- 이미지는 `v2.0.0-sec` 그대로 두고 스웜 config `haproxy_cfg_v4` 가 이미지 안 설정을 덮어씁니다("이미지는 더 이상 다시 굽지 않는다"는 방침). 지금 설정 전문은 아래로 봅니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
docker config ls | grep haproxy                                            # haproxy_cfg_v4 확인
docker exec $(docker ps -q -f name=edge_haproxy) cat /usr/local/etc/haproxy/haproxy.cfg | less   # 실제 적용 중인 설정 (q 종료)
docker service inspect edge_haproxy -f '{{range .Spec.TaskTemplate.ContainerSpec.Configs}}{{.ConfigName}} {{end}}'   # 붙은 config 이름
```

- central-stack.yml에서 Grafana의 ingress 포트 3000을 지우고 Grafana가 `/grafana` 하위 경로로 서비스하게 했습니다. 정확한 설정 키는 서버 파일에서 확인하세요 **(확인 필요)**: `grep -n -A3 -i 'root_url\|sub_path' /home/kevin/stack/monitoring/central-stack.yml`. 이제 ingress 망을 쓰는 서비스가 없습니다.

### 8-3. 방화벽 ④ SS-MON (worker4 9090·3100)

- worker4의 Prometheus(9090)·Loki(3100)는 host 모드라 학원 LAN 어디서나 열렸습니다. 노드 수집기와 harbor·backup의 Alloy만 보내도록, gwbridge로 가는 **새 연결**은 노드 5대 + harbor .215 + backup .214 출발지만 허용합니다(12-17 harbor·backup 추가).
- 부록 A-1에는 이 블록이 없습니다. 서버의 최신 스크립트를 보세요.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
sudo sed -n '/SS-MON/,$p' /usr/local/sbin/scenespot-fw.sh | head -30       # ④ 블록 원문
ssh kevin@192.168.0.219 'sudo iptables -S SS-MON; sudo iptables -L SS-MON -v -n | head -12'   # worker4 의 규칙과 통과·차단 카운터
```

### 8-4. monitoring 망 다시 만들기 (attachable 해제)

**왜:** compose 모니터링을 스웜으로 옮기는 동안 열어 둔 `attachable` 이 이제 필요 없습니다. 열려 있으면 스웜 서비스가 아닌 아무 `docker run` 컨테이너도 이 망에 붙어 지표·Grafana에 닿을 수 있습니다. 옵션은 만들 때만 정할 수 있으므로 지웠다 다시 만듭니다.

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
~/scenespot/bin/51-stack-down.sh --yes                                     # 망을 쓰는 스택이 전부 내려가야 지울 수 있음
docker network rm monitoring                                               # external 망 삭제 (prune 은 쓰지 않음)
docker network create -d overlay --subnet 10.200.3.0/24 monitoring         # attachable 없이 같은 이름·대역으로
nano ~/scenespot/bin/40-deploy-networks.sh                                 # SPEC 의 monitoring 줄에서 attachable 도 빼서 스크립트와 맞춤
~/scenespot/bin/50-stack-up.sh                                             # 다시 올리기
docker network inspect monitoring -f '{{.Name}} attachable={{.Attachable}} vni={{index .Options "com.docker.network.driver.overlay.vxlanid_list"}}'   # attachable=false, VNI 4102
```

- 이름·대역이 같아 스택 파일은 고치지 않았습니다. VNI는 4099 → 4102로 바뀌었습니다.

### 8-5. MaxScale 스택을 50·51에 넣기 (12-17)

DB 담당이 MariaDB 자동 승격 프록시 MaxScale을 올렸습니다. master가 죽으면 slave를 master로 올리고(테스트 약 4초), 앱은 `MARIADB_HOST: maxscale` 로 접속합니다(쓰기 리스너 3306).

| 항목 | 값 |
|---|---|
| 스택 / 파일 | `maxscale` / `/home/kevin/stack/maxscale-stack.yml` |
| 서비스 | `maxscale_proxy`, 이미지 `mariadb/maxscale:24.02` (Docker Hub, 발표 후 Harbor로) |
| 설정 | secret `maxscale_cnf_v2` → `/etc/maxscale.cnf` |
| 망 별칭 | backend 의 `maxscale` |
| 배치 | `node.hostname == worker4` (DB 담당이 라벨로 바꿀 예정) |

변경 목록:

| 구분 | 내용 | 담당 |
|---|---|---|
| 추가 | 50: secret·파일 사전 확인, DB 확인 3줄 뒤 `up maxscale` (4/8), 단계 번호 1/8~8/8 | 나라 |
| 추가 | 51: 내리기 목록에 `maxscale` 을 data-app 과 db 사이에 | 나라 |
| 대체 | 앱의 DB 접속 `mariadb` → `maxscale` | DB 담당 |
| 담당 | maxscale-stack.yml·secret | DB 담당 |

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
cd ~/scenespot/bin                                                         # 스크립트 폴더
cp 50-stack-up.sh 50-stack-up.sh.bak-1217; cp 51-stack-down.sh 51-stack-down.sh.bak-1217   # 원본 사본
nano 50-stack-up.sh                                                        # 부록 A-12 내용으로 (MX_ 변수, 4/8 단계)
nano 51-stack-down.sh                                                      # 부록 A-13 내용으로 (STACKS 줄)
chmod +x 50-stack-up.sh 51-stack-down.sh                                   # 실행 권한
bash -n 50-stack-up.sh && bash -n 51-stack-down.sh && echo 문법OK          # 문법 검사
diff 50-stack-up.sh.bak-1217 50-stack-up.sh                                # 바뀐 줄만 나오는지
docker stack ls                                                            # maxscale 포함 9개 (portainer 포함)
```

### 8-6. 리허설 (12-17 19:40, MaxScale 포함 8개 스택)

**[swarm-manager]**
```bash
# 접속: ssh kevin@192.168.0.210
date +%T                                                                   # 03:00 · 03:30 · 매시 15분 근처가 아닌지 (백업 회차 실패 방지)
cd ~/scenespot                                                             # bin/ 기준 위치
bin/51-stack-down.sh 2>&1 | tee ~/rehearsal-down-1217.log                  # 내리기 + 기록 ([update 반영] 이 보이면 yes 하지 말고 멈춤)
bin/50-stack-up.sh 2>&1 | tee ~/rehearsal-up-1217.log                      # 올리기 + 기록
for i in 1 2 3 4 5; do curl -sk -o /dev/null -w '%{http_code} ' https://192.168.0.210/; done; echo   # 200 다섯 번
grep -E '내려감|준비|OK|FAIL|총' ~/rehearsal-down-1217.log ~/rehearsal-up-1217.log                  # 단계별 시간 요약
```

| 단계 | 내리기 | 올리기 |
|---|---|---|
| edge | 16초 | 5초 |
| app | 4초 | 17초 |
| db-monitor | 5초 | 6초 |
| data-app | 9초 | 11초 |
| maxscale | 4초 | 6초 |
| db | 21초 | 28초 + DB 확인 39초 (slave Yes/Yes 대기 38초) |
| mon-agent | 18초 | 11초 |
| monitoring | 14초 | 12초 |
| **합계** | **98초** | **135초** |

- FAIL 0, 사이트 200, 모든 서비스 레플리카 충족. 내린 동안 portainer만 남음.
- 이번에는 데이터 건수 비교(52)를 하지 않았습니다. 데이터 동일 확인은 12-16 리허설 결과입니다.

---

## 부록: 스크립트·파일 원문

> 로컬 작업 사본을 그대로 붙였습니다. 서버에 적용된 파일과 다를 수 있으니 실행 전에 서버 쪽과 비교하세요. 예:
> `diff <(ssh kevin@192.168.0.212 'sudo cat /usr/local/sbin/scenespot-backup-db.sh') scenespot-backup-db.sh`

### A-1. `/usr/local/sbin/scenespot-fw.sh` (노드 5대, 12-15 판: ①②③, ④ SS-MON 없음)

```bash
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
exit 0
```

### A-2. `/usr/local/sbin/scenespot-nfs-fw.sh` (backup 서버, 5일차 보고서 원문)

```bash
#!/bin/sh
# /usr/local/sbin/scenespot-nfs-fw.sh — scenespot-nfs-fw.service 가 부팅 때 실행
set -u
IPT="iptables -w"          # -w : 잠금 경합 시 대기
CH=SCENESPOT-NFS

$IPT -N $CH 2>/dev/null || $IPT -F $CH      # 없으면 만들고, 있으면 비운다 (몇 번 돌려도 같은 결과)

$IPT -A $CH -s 192.168.56.50 -j ACCEPT      # harbor  → /NFS/harbor
$IPT -A $CH -s 192.168.0.217 -j ACCEPT      # test    → /NFS/db
$IPT -A $CH -s 192.168.0.213 -j ACCEPT      # worker3 → /NFS/db
$IPT -A $CH -s 192.168.0.212 -j ACCEPT      # worker2 → /NFS/db
$IPT -A $CH -s 192.168.56.21 -j ACCEPT      # worker1 → /NFS/db
$IPT -A $CH -j DROP                         # 그 외 전부 차단

$IPT -D INPUT -p tcp --dport 2049 -j $CH 2>/dev/null   # 중복 방지: 먼저 지우고
$IPT -I INPUT -p tcp --dport 2049 -j $CH               # 맨 앞에 삽입
exit 0
```

### A-3. `/usr/local/sbin/scenespot-backup-harbor.sh` (harbor)

```bash
#!/bin/bash
# harbor 서버 백업: Harbor DB · 레지스트리 · 설정 + Gitea + SonarQube
# 2단계: ① 덤프류(harbor-db, harbor-config, gitea, sonarqube)는 로컬 /BACKUP/scenespot-harbor 에 먼저 저장
#        ② NFS(/NFSBACKUP = backup:/NFS/harbor)로 복사 — 밀린 파일까지 매번 모두 복사
#        레지스트리는 원본(/data/registry)이 이미 로컬이라 로컬 사본 없이 NFS 로 바로 스냅샷 (로컬에 또 두면 용량 2배)
#   backup 서버·NFS 가 멈춰도 ① 은 성공해 로컬에 남고, 레지스트리·NFS 복사만 실패로 기록 → 다음 실행 때 따라잡음
# 실행: scenespot-backup-harbor.timer 매일 03:30 / 수동: sudo systemctl start scenespot-backup-harbor.service
# 보관: 로컬 3일, NFS 덤프류 14일, 레지스트리 스냅샷 최근 7개
# 결과: /var/lib/scenespot-backup/*.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 12-15: 로컬 → NFS 2단계, NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup),
#        record() 실패 기록 버그 수정(실패 때 .prom 이 갱신되지 않던 문제), 덤프류 보관 기간 추가
set -uo pipefail                          # -u: 없는 변수 사용 시 오류 / pipefail: 파이프 중간 실패도 실패로 처리

LOCAL=/BACKUP/scenespot-harbor            # ① 로컬 (이 서버의 /BACKUP 파티션)
NFS=/NFSBACKUP                            # ② 원격 (backup:/NFS/harbor)
KEEP_LOCAL=3
KEEP_NFS=14
HOST=$(hostname)
TS=$(date +%F_%H%M)                       # 파일 이름용 시각 (예: 2026-12-15_0330)
STATE=/var/lib/scenespot-backup           # 결과 기록 폴더 (로컬)
mkdir -p "$STATE"
FAIL=0
NFS_OK=0

# 결과 기록(지표): 실패해도 기록하고, 마지막 성공 시각은 이전 값을 유지
record() {                                # $1=대상 $2=성공1/실패0 $3=크기(byte) $4=소요(초)
  local f="$STATE/$1.prom" now last
  now=$(date +%s)
  last=$(awk '/^scenespot_backup_last_success_timestamp_seconds/{print $2}' "$f" 2>/dev/null)
  [ "$2" = 1 ] && last=$now
  {
    echo "scenespot_backup_success{target=\"$1\",host=\"$HOST\"} $2"
    echo "scenespot_backup_size_bytes{target=\"$1\",host=\"$HOST\"} $3"
    echo "scenespot_backup_duration_seconds{target=\"$1\",host=\"$HOST\"} $4"
    echo "scenespot_backup_last_run_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $now"
    if [ -n "$last" ]; then echo "scenespot_backup_last_success_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $last"; fi
  } > "$f.tmp" && mv "$f.tmp" "$f"        # 임시 파일로 쓰고 이름 변경 → 수집기가 반쯤 쓴 파일을 읽지 않음
}

# 결과 기록(로그): 시스템 로그 → Loki → 백업 성공/실패 알림 (모니터링 담당 요청 형식)
note() {                                  # $1=대상 $2=success|fail $3=설명(큰따옴표 쓰지 않기)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

run() {                                   # $1=대상 이름, $2=실행할 함수 → 시간 재고 지표·로그 기록
  local t=$1 s size
  s=$(date +%s)
  if size=$($2); then
    record "$t" 1 "$size" $(( $(date +%s) - s )); note "$t" success "${size} bytes"; echo "[OK]   $t  ${size} bytes"
  else
    record "$t" 0 0 $(( $(date +%s) - s ));       note "$t" fail "backup failed";  echo "[FAIL] $t"; FAIL=1
  fi
}

# ── ① 로컬 덤프 (폴더는 root 만 접근: 설정 묶음에 Harbor 비밀키가 들어 있음) ──
harbor_db() {                             # Harbor DB(PostgreSQL) 전체 덤프 → 압축
  install -d -m 700 "$LOCAL/db" || return 1
  local f="$LOCAL/db/harbor-db_${HOST}_${TS}.sql.gz"
  docker exec harbor-db pg_dumpall -U postgres | gzip > "$f.part" && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

config() {                                # harbor.yml + 내부 비밀키 묶음
  install -d -m 700 "$LOCAL/config" || return 1
  local f="$LOCAL/config/harbor-config_${HOST}_${TS}.tar.gz"
  tar czf "$f.part" -C / home/kevin/harbor/harbor/harbor.yml data/secret && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

gitea() {                                 # 저장소·sqlite DB·설정·첨부를 한 파일로
  install -d -m 700 "$LOCAL/gitea" || return 1
  local f="$LOCAL/gitea/gitea_${HOST}_${TS}.tar.gz"
  docker exec -u git gitea gitea dump -c /data/gitea/conf/app.ini --type tar.gz --file - > "$f.part" \
    && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }     # -s: 0바이트면 실패로 처리
}

sonarqube() {                             # SonarQube DB(PostgreSQL) 덤프 (-Fc: 압축된 custom 형식, pg_restore로 복원)
  install -d -m 700 "$LOCAL/sonarqube" || return 1
  local f="$LOCAL/sonarqube/sonarqube-db_${HOST}_${TS}.dump"
  docker exec sonar-db pg_dump -U sonar -d sonar -Fc > "$f.part" \
    && [ -s "$f.part" ] && mv "$f.part" "$f" && stat -c %s "$f" \
    || { rm -f "$f.part"; return 1; }
}

# ── NFS 확인: hard 마운트라 backup 서버가 없으면 끝없이 기다리므로 짧게 먼저 확인 ──
#    ls: automount 를 깨워 실제 마운트 시도 / findmnt: 진짜 nfs4 가 붙었는지 (안 붙은 빈 폴더면 harbor 자기 디스크에 쌓임)
check_nfs() {
  timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 && findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null
}

# ── 레지스트리: 원본이 로컬이라 NFS 로 바로 날짜별 스냅샷 (안 바뀐 파일은 하드링크 → 공간은 새 레이어만큼만) ──
registry() {
  [ "$NFS_OK" = 1 ] || { echo "NFS 응답 없음 또는 안 붙음" >&2; return 1; }
  local base="$NFS/registry" new="$NFS/registry/$TS" prev
  timeout -k 10 120 sh -c 'rm -rf "$1"/*.part' _ "$base" || return 1   # 지난번 실패로 남은 반쪽 스냅샷 정리
  prev=$(timeout -k 10 60 sh -c 'ls -1d "$1"/20*[0-9] 2>/dev/null' _ "$base" | sort | tail -n 1)   # 가장 최근 완성 스냅샷 (목록 조회도 시간 제한 안에서)
  [ -n "$prev" ] || prev="$base/current"                         # 첫 실행은 기존 미러를 기준으로
  timeout -k 30 25m rsync -rl -c --link-dest="$prev" /data/registry/ "$new.part/" >&2 \
    && timeout -k 10 60 mv "$new.part" "$new" \
    && { timeout -k 10 300 sh -c 'ls -1d "$1"/20*[0-9] | sort | head -n -7 | xargs -r rm -rf' _ "$base"; } \
    && timeout -k 10 300 du -sb "$new" | cut -f1                   # 출력 = 이번 스냅샷 크기(byte)
}

# ── ② 로컬 덤프류 → NFS 복사 ──
#    --ignore-existing: 덤프 파일은 이름에 시각이 있어 한 번 만들면 안 바뀜 → NFS 에 이미 있으면 건너뜀(밀린 것만 복사)
#    시각(-t)은 옮기지 않음 (NFS root_squash 에서 수정 시각이 안 맞음) → NFS 14일은 복사 시각 기준
sync_nfs() {
  local s d size
  s=$(date +%s)
  if [ "$NFS_OK" != 1 ]; then
    record nfs-sync-harbor 0 0 0; note nfs-sync-harbor fail "NFS no response or not mounted"
    echo "[FAIL] nfs-sync-harbor (NFS 응답 없음 또는 안 붙음, 로컬 백업은 남아 있음)"; FAIL=1; return
  fi
  for d in db config gitea sonarqube; do
    [ -d "$LOCAL/$d" ] || continue
    if ! timeout -k 10 30 mkdir -p "$NFS/$d" || \
       ! timeout -k 30 20m rsync -r --ignore-existing --chmod=F640 --exclude='*.part' "$LOCAL/$d/" "$NFS/$d/"; then
      record nfs-sync-harbor 0 0 $(( $(date +%s) - s )); note nfs-sync-harbor fail "rsync $d failed"
      echo "[FAIL] nfs-sync-harbor ($d 복사 실패)"; FAIL=1; return
    fi
  done
  size=$(timeout -k 10 60 du -sb "$NFS/db" "$NFS/config" "$NFS/gitea" "$NFS/sonarqube" 2>/dev/null | awk '{s+=$1} END {print s+0}')
  record nfs-sync-harbor 1 "$size" $(( $(date +%s) - s )); note nfs-sync-harbor success "nfs ${size} bytes"
  echo "[OK]   nfs-sync-harbor  ${size} bytes"
  # NFS 보관 정리 (복사가 성공했을 때만, 덤프류 14일)
  for d in db config gitea sonarqube; do
    timeout -k 10 120 find "$NFS/$d" -maxdepth 1 -type f -mtime +"$KEEP_NFS" -delete
  done
}

run harbor-db harbor_db
run harbor-config config
run gitea gitea
run sonarqube sonarqube
if check_nfs; then NFS_OK=1; fi
run harbor-registry registry
sync_nfs
# 로컬 보관 정리 (3일. 그 사이 NFS 가 돌아오면 sync_nfs 가 밀린 것을 복사) + 전원 차단 등으로 남은 반쪽 파일
for d in db config gitea sonarqube; do
  find "$LOCAL/$d" -maxdepth 1 -type f -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
done
find "$LOCAL" -name '*.part' -mtime +1 -delete 2>/dev/null
exit $FAIL                                # 하나라도 실패하면 1 → systemd가 실패로 기록
```

### A-4. `bin/39-node-labels.sh` 에 넣은 DB 라벨 블록 (6일차 보고서 원문)

```bash
echo "=== DB 고정 라벨 ==="
printf '%-15s %-16s %-8s %-8s %s\n' "노드" "라벨" "현재" "목표" "동작"
echo "${NODE_DB_LABELS:-}" | while read -r host kv; do
  [ -n "${host:-}" ] || continue
  key="${kv%%=*}"; want="${kv#*=}"
  if ! docker node inspect "$host" >/dev/null 2>&1; then
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "-" "$want" "노드 없음 — 건너뜀"
    continue
  fi
  now="$(docker node inspect "$host" --format "{{index .Spec.Labels \"$key\"}}")"
  now="${now:--}"
  if [ "$now" = "$want" ]; then
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "일치"
  elif [ "$APPLY" = "1" ]; then
    docker node update --label-add "$key=$want" "$host" >/dev/null
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "적용함"
  else
    printf '%-15s %-16s %-8s %-8s %s\n' "$host" "$key" "$now" "$want" "변경 필요 (--apply)"
  fi
done
echo
```

| 문법 | 예 (`worker1 db.mongo=1`) | 뜻 |
|---|---|---|
| `read -r host kv` | `host=worker1`, `kv=db.mongo=1` | 한 줄을 공백 기준으로 나눔 |
| `${kv%%=*}` / `${kv#*=}` | `db.mongo` / `1` | 첫 `=` 기준으로 키와 값 분리 |
| `{{index .Spec.Labels "db.mongo"}}` | `1` | 점이 들어간 라벨 키는 `index` 로 꺼냄 |

### A-5. `/usr/local/sbin/scenespot-backup-db.sh` (worker2)

```bash
#!/bin/bash
# SceneSpot DB 백업 (스웜, worker2): MariaDB 전체(slave) + Mongo scenespot_raw(secondary)
# 2단계: ① 로컬 /BACKUP/scenespot 에 덤프(덤프하면서 gzip 압축)
#        ② NFS(/NFSBACKUP = backup:/NFS/db)로 복사 — 밀린 파일까지 매번 모두 복사
#   backup 서버·NFS 가 멈춰도 ① 은 성공해 로컬에 남고, ② 만 실패로 기록 → 다음 실행 때 따라잡음
# 실행: scenespot-backup-db.timer 매일 03:00 KST (04:00 수집·정제 전에 끝남) / 수동: sudo systemctl start scenespot-backup-db.service
# 계정: MariaDB bk (/etc/scenespot-backup/mariadb-bk.cnf), Mongo bk backup 역할 (/etc/scenespot-backup/mongo-bk.pw) — 둘 다 root 600
# 보관: 로컬 3일, NFS 14일
# 결과: /var/lib/scenespot-backup/{mariadb,mongo-raw,nfs-sync-db}.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 복구 기준: MariaDB 덤프 머리의 GTID 이후는 master binlog(/NFS/db/mariadb/binlog/worker1)로 이어 적용
# 12-13 스웜 전환: compose 이름·.env root 비밀번호 → 스웜 작업 이름·bk 계정 / Kafka 설정 백업 제외(DB 담당: 재생성 가능)
# 12-15: 로컬 → NFS 2단계, NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup) 추가
set -uo pipefail

MARIA_CNF=/etc/scenespot-backup/mariadb-bk.cnf
MONGO_PW=/etc/scenespot-backup/mongo-bk.pw
MARIA_PAT='^db_mariadb-slave\.'                 # 이 노드의 slave 컨테이너
MONGO_PAT='^db_mongo[0-9]\.'                    # 이 노드의 mongo 컨테이너 (mongodump 도구를 빌려 쓰기만 함)
MONGO_URI='mongodb://bk@mongo1:27017,mongo2:27017,mongo3:27017/?authSource=admin&replicaSet=rs0&readPreference=secondary'
MONGO_DB=scenespot_raw
LOCAL=/BACKUP/scenespot                         # ① 로컬 (이 노드의 /BACKUP 파티션)
NFS=/NFSBACKUP                                  # ② 원격 (backup 서버 /NFS/db)
KEEP_LOCAL=3
KEEP_NFS=14
HOST=$(hostname)
TS=$(date +%F_%H%M)
STATE=/var/lib/scenespot-backup
mkdir -p "$STATE"
FAIL=0

cname() { docker ps --format '{{.Names}}' | grep -E "$1" | head -1; }

# 결과 기록(지표): 실패해도 기록하고, 마지막 성공 시각은 이전 값을 유지
record() {                                      # $1=대상 $2=성공1/실패0 $3=크기 $4=소요(초)
  local f="$STATE/$1.prom" now last
  now=$(date +%s)
  last=$(awk '/^scenespot_backup_last_success_timestamp_seconds/{print $2}' "$f" 2>/dev/null)
  [ "$2" = 1 ] && last=$now
  {
    echo "scenespot_backup_success{target=\"$1\",host=\"$HOST\"} $2"
    echo "scenespot_backup_size_bytes{target=\"$1\",host=\"$HOST\"} $3"
    echo "scenespot_backup_duration_seconds{target=\"$1\",host=\"$HOST\"} $4"
    echo "scenespot_backup_last_run_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $now"
    if [ -n "$last" ]; then echo "scenespot_backup_last_success_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $last"; fi
  } > "$f.tmp" && mv "$f.tmp" "$f"
}

# 결과 기록(로그): 시스템 로그 → Loki → 백업 성공/실패 알림 (모니터링 담당 요청 형식)
note() {                                        # $1=대상 $2=success|fail $3=설명(큰따옴표 쓰지 않기)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

run() {                                         # $1=대상 $2=함수 → 시간 측정 → 지표·로그 기록
  local t=$1 s size
  s=$(date +%s)
  if size=$($2); then
    record "$t" 1 "$size" $(( $(date +%s) - s )); note "$t" success "local ${size} bytes"; echo "[OK]   $t  ${size} bytes"
  else
    record "$t" 0 0 $(( $(date +%s) - s ));       note "$t" fail "dump failed";           echo "[FAIL] $t"; FAIL=1
  fi
}

mariadb() {
  local c f; c=$(cname "$MARIA_PAT"); [ -n "$c" ] || { echo "MariaDB slave 컨테이너 없음" >&2; return 1; }
  install -d -m 700 "$LOCAL/mariadb" || return 1
  f="$LOCAL/mariadb/mariadb_${HOST}_${TS}.sql.gz"
  # 접속 파일을 표준입력으로 넘김 (--defaults-extra-file 은 첫 옵션이어야 함)
  # --master-data=2 --gtid: 덤프 시점 GTID 를 주석으로 기록 / --dump-slave 는 bk 권한 밖이라 안 씀
  docker exec -i "$c" mariadb-dump --defaults-extra-file=/dev/stdin \
    --single-transaction --master-data=2 --gtid --routines --triggers --events --all-databases \
    < "$MARIA_CNF" | gzip > "$f.part" || { rm -f "$f.part"; return 1; }
  zcat "$f.part" | tail -1 | grep -q 'Dump completed' || { echo "덤프가 끝까지 안 됨" >&2; rm -f "$f.part"; return 1; }
  mv "$f.part" "$f" && stat -c %s "$f"
}

mongo_raw() {
  local c f; c=$(cname "$MONGO_PAT"); [ -n "$c" ] || { echo "Mongo 컨테이너 없음" >&2; return 1; }
  install -d -m 700 "$LOCAL/mongo" || return 1
  f="$LOCAL/mongo/mongo-raw_${HOST}_${TS}.archive.gz"
  # 비밀번호는 표준입력 → 컨테이너 안 임시 설정 파일(600)로만 전달, 끝나면 삭제
  # 레플리카셋 주소 + readPreference=secondary → primary 가 바뀌어도 secondary 에서 받음
  docker exec -i -e URI="$MONGO_URI" -e DB="$MONGO_DB" "$c" sh -c '
    umask 077; IFS= read -r PW; printf "password: \"%s\"\n" "$PW" > /tmp/.mdump.yaml; unset PW
    mongodump --quiet --config /tmp/.mdump.yaml --uri "$URI" --db "$DB" --archive --gzip
    rc=$?; rm -f /tmp/.mdump.yaml; exit $rc' < "$MONGO_PW" > "$f.part" && [ -s "$f.part" ] || { rm -f "$f.part"; return 1; }
  mv "$f.part" "$f" && stat -c %s "$f"
}

# ② 로컬 → NFS 복사. NFS 는 hard 마운트라 backup 서버가 없으면 끝없이 기다리므로 모든 접근에 시간 제한
#    --ignore-existing: 덤프 파일은 이름에 시각이 있어 한 번 만들면 안 바뀜 → NFS 에 이미 있으면 건너뜀(밀린 것만 복사)
#    시각(-t)은 옮기지 않음: binlog 스크립트와 같은 이유(NFS root_squash 에서 수정 시각이 안 맞음) → NFS 14일은 복사 시각 기준(덤프와 몇 분 차이)
#    rsync 는 임시 이름으로 받은 뒤 이름을 바꾸므로 중간에 끊겨도 반쯤 받은 파일이 정식 이름으로 남지 않음
sync_nfs() {
  local s d size
  s=$(date +%s)
  # ls: automount(x-systemd.automount) 를 깨워 실제 마운트를 시도 / findmnt: 진짜 nfs4 가 붙었는지 확인
  #   (NFS 가 안 붙은 빈 폴더에 복사하면 worker2 자기 디스크에 쌓이므로 반드시 확인. findmnt 는 /proc 만 읽어 멈추지 않음)
  if ! timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 || ! findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null; then
    record nfs-sync-db 0 0 $(( $(date +%s) - s )); note nfs-sync-db fail "NFS no response or not mounted"; echo "[FAIL] nfs-sync-db (NFS 응답 없음 또는 안 붙음, 로컬 백업은 남아 있음)"; FAIL=1; return
  fi
  for d in mariadb mongo; do
    [ -d "$LOCAL/$d" ] || continue
    if ! timeout -k 10 30 mkdir -p "$NFS/$d" || \
       ! timeout -k 30 20m rsync -r --ignore-existing --chmod=F640 --exclude='*.part' "$LOCAL/$d/" "$NFS/$d/"; then
      record nfs-sync-db 0 0 $(( $(date +%s) - s )); note nfs-sync-db fail "rsync $d failed"; echo "[FAIL] nfs-sync-db ($d 복사 실패)"; FAIL=1; return
    fi
  done
  size=$(timeout -k 10 60 du -sb "$NFS/mariadb" "$NFS/mongo" 2>/dev/null | awk '{s+=$1} END {print s+0}')
  record nfs-sync-db 1 "$size" $(( $(date +%s) - s )); note nfs-sync-db success "nfs ${size} bytes"; echo "[OK]   nfs-sync-db  ${size} bytes"
  # NFS 보관 정리 (복사가 성공했을 때만)
  timeout -k 10 120 find "$NFS/mariadb" -maxdepth 1 -name 'mariadb_*.sql.gz' -mtime +"$KEEP_NFS" -delete
  timeout -k 10 120 find "$NFS/mongo" -maxdepth 1 -name 'mongo-raw_*.archive.gz' -mtime +"$KEEP_NFS" -delete
}

run mariadb mariadb
run mongo-raw mongo_raw
sync_nfs
# 로컬 보관 정리 (NFS 복사 성공 여부와 관계없이 3일. 그 사이 NFS 가 돌아오면 sync_nfs 가 밀린 것을 복사)
find "$LOCAL/mariadb" -maxdepth 1 -name 'mariadb_*.sql.gz' -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
find "$LOCAL/mongo" -maxdepth 1 -name 'mongo-raw_*.archive.gz' -mtime +"$KEEP_LOCAL" -delete 2>/dev/null
find "$LOCAL" -name '*.part' -mtime +1 -delete 2>/dev/null   # 전원이 꺼지는 등으로 남은 반쪽 파일
exit $FAIL
```

### A-6. `/etc/systemd/system/scenespot-backup-db.service` (worker2)

```ini
[Unit]
Description=SceneSpot backup - MariaDB (slave) + Mongo scenespot_raw (secondary): local /BACKUP -> NFS
Wants=network-online.target
After=network-online.target docker.service
# 로컬 파티션만 필수. NFS 는 스크립트가 시간 제한을 두고 확인 (NFS 가 없어도 로컬 덤프는 해야 하므로)
RequiresMountsFor=/BACKUP

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/scenespot-backup-db.sh
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
TimeoutStartSec=30min
```

### A-7. `/usr/local/sbin/scenespot-backup-binlog.sh` (worker1)

```bash
#!/bin/bash
# SceneSpot MariaDB binlog 복사 (스웜, worker1 = master) → /NFSBACKUP/mariadb/binlog/<호스트>/ (= backup:/NFS/db/mariadb/binlog)
# 실행: scenespot-backup-binlog.timer 매시 15분 / 수동: sudo systemctl start scenespot-backup-binlog.service
# 용도: 매일 03:00 전체 덤프 이후 변경을 시점 복구할 때 이어 적용. 서버 보관(7일)과 같게 7일 보관
# 2단계 구조: binlog 원본이 이미 이 노드 로컬(/DATA/mariadb, MariaDB 가 7일 보관)에 있으므로 따로 로컬 사본을 만들지 않고 NFS 로만 복사
#             NFS 가 멈췄다 돌아오면 다음 실행 때 밀린 파일까지 복사됨
# 비밀번호 불필요: master 데이터 폴더(/DATA/mariadb, bind mount)의 binlog 파일을 호스트에서 바로 읽음
# 결과: /var/lib/scenespot-backup/binlog.prom (지표) + 시스템 로그 태그 p4backup (알림)
# 12-15: NFS 응답 시간 제한(hard 마운트 대기 방지), logger(p4backup) 추가
set -uo pipefail

SRC=/DATA/mariadb
NFS=/NFSBACKUP
HOST=$(hostname)
DEST=$NFS/mariadb/binlog/$HOST
KEEP_DAYS=7
STATE=/var/lib/scenespot-backup
mkdir -p "$STATE"

record() {                                      # 백업 스크립트와 같은 형식
  local f="$STATE/$1.prom" now last
  now=$(date +%s)
  last=$(awk '/^scenespot_backup_last_success_timestamp_seconds/{print $2}' "$f" 2>/dev/null)
  [ "$2" = 1 ] && last=$now
  {
    echo "scenespot_backup_success{target=\"$1\",host=\"$HOST\"} $2"
    echo "scenespot_backup_size_bytes{target=\"$1\",host=\"$HOST\"} $3"
    echo "scenespot_backup_duration_seconds{target=\"$1\",host=\"$HOST\"} $4"
    echo "scenespot_backup_last_run_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $now"
    if [ -n "$last" ]; then echo "scenespot_backup_last_success_timestamp_seconds{target=\"$1\",host=\"$HOST\"} $last"; fi
  } > "$f.tmp" && mv "$f.tmp" "$f"
}

note() {                                        # 시스템 로그 → Loki → 백업 알림 (모니터링 담당 요청 형식)
  logger -t p4backup "P4BACKUP result=$2 target=$1 detail=\"$3\""
}

fail() {                                        # $1=설명
  record binlog 0 0 $(( $(date +%s) - s )); note binlog fail "$1"; echo "[FAIL] binlog ($1)"; exit 1
}

s=$(date +%s)
# NFS 는 hard 마운트라 backup 서버가 없으면 끝없이 기다림 → 먼저 짧게 확인
timeout -k 10 30 ls "$NFS" >/dev/null 2>&1 || fail "NFS no response"            # automount 를 깨워 마운트 시도
findmnt -n -t nfs4,nfs --mountpoint "$NFS" >/dev/null || fail "NFS not mounted"   # 진짜 nfs4 인지 (아니면 로컬 디스크에 쌓임)
timeout -k 10 30 mkdir -p "$DEST"          || fail "mkdir failed"
# --size-only: binlog 는 뒤에만 덧붙는 파일 → 크기가 같으면 이미 복사된 것 (NFS 에서는 수정 시각이 안 맞아 시각 비교를 안 씀)
timeout -k 30 10m rsync -r --size-only --chmod=F640 \
  --include='*-bin.[0-9][0-9][0-9][0-9][0-9][0-9]' --include='*-bin.index' --exclude='*' \
  "$SRC"/ "$DEST"/                          || fail "rsync failed"
timeout -k 10 60 find "$DEST" -maxdepth 1 -name '*-bin.[0-9]*' -mtime +"$KEEP_DAYS" -delete
size=$(timeout -k 10 60 du -sb "$DEST" | cut -f1)
record binlog 1 "${size:-0}" $(( $(date +%s) - s )); note binlog success "nfs ${size:-0} bytes"; echo "[OK]   binlog  ${size:-0} bytes"
```

### A-8. `/etc/systemd/system/scenespot-backup-binlog.service` (worker1)

```ini
[Unit]
Description=SceneSpot backup - MariaDB binlog (master) hourly copy to NFS
Wants=network-online.target
After=network-online.target docker.service
# NFS 를 필수로 걸지 않음: backup 서버가 멈춰도 스크립트가 실행돼 실패를 지표·로그로 남기게 (시간 제한은 스크립트가 처리)

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/scenespot-backup-binlog.sh
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
TimeoutStartSec=15min
```

### A-9. `~/53-restore-test.sh` (worker2, 복원 리허설)

```bash
#!/bin/bash
# 백업 복구 리허설 (worker2 에서 root 로 실행)
#   최신 로컬 덤프(MariaDB 전체, Mongo scenespot_raw)를 "망 없는 임시 컨테이너"에 복원 → 행·문서 수 출력 → 임시 컨테이너 삭제
#   운영 DB·스웜 서비스·망·데이터 폴더는 건드리지 않음 (--network none, 익명 볼륨은 끝날 때 같이 삭제)
#   출력 형식은 52-data-snapshot.sh 와 같음 → 매니저에서 스냅숏과 diff
# 실행(매니저): ssh kevin@192.168.0.212 'sudo bash ~/53-restore-test.sh' > ~/r1216-restore.txt
set -uo pipefail

# 스웜은 이미지를 태그가 아니라 다이제스트로 받아 두므로 태그 이름으로는 로컬에서 못 찾음
# → 지금 이 노드에서 돌고 있는 컨테이너의 이미지 ID 를 그대로 씀 (운영과 완전히 같은 이미지, 하버 접속 불필요)
img_of() { docker inspect -f '{{.Image}}' "$(docker ps -q -f name="$1" | head -1)" 2>/dev/null; }
IMG_M=$(img_of db_mariadb-slave)
IMG_G=$(img_of db_mongo)
[ -n "$IMG_M" ] && [ -n "$IMG_G" ] || { echo "운영 컨테이너 이미지 ID 를 못 찾음" >&2; exit 1; }
DIR=${1:-/BACKUP/scenespot}
M=$(ls -t "$DIR"/mariadb/mariadb_*.sql.gz 2>/dev/null | head -1)
G=$(ls -t "$DIR"/mongo/mongo-raw_*.archive.gz 2>/dev/null | head -1)
[ -n "$M" ] && [ -n "$G" ] || { echo "덤프 파일 없음" >&2; exit 1; }
echo "복원 대상: $M" >&2
echo "복원 대상: $G" >&2

cleanup() { docker rm -fv rt-mariadb rt-mongo >/dev/null 2>&1; }   # -v: 익명 볼륨까지 삭제
trap cleanup EXIT
cleanup                                            # 지난 시험의 잔여물 제거

# ───── MariaDB ─────
# 망이 없는 임시 컨테이너라 root 비밀번호 없이 띄움 (밖에서 접속할 길이 없음, 끝나면 삭제)
docker run -d --name rt-mariadb --network none --memory 768m \
  -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 "$IMG_M" >/dev/null || { echo "MariaDB 임시 컨테이너 실패" >&2; exit 1; }
# 이미지 시작 스크립트는 초기화용 서버를 한 번 띄웠다 내린 뒤 진짜 서버를 띄움 → 초기화 완료 문구 뒤에 응답 확인
ok=0
for i in $(seq 90); do
  # grep -q 는 찾자마자 끝나 docker logs 가 SIGPIPE 로 실패 처리됨(pipefail) → grep -c 로 끝까지 읽음
  if [ "$(docker logs rt-mariadb 2>&1 | grep -c 'init process done')" -ge 1 ] \
     && docker exec rt-mariadb mariadb-admin ping --silent >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || { echo "MariaDB 임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-mariadb >&2; exit 1; }

s=$(date +%s)
echo "## MariaDB (master) 테이블별 행 수"
# 덤프 복원과 행 수 세기를 한 접속에서 실행 (덤프가 mysql.* 계정 표까지 덮어쓰므로 접속을 새로 열지 않음)
{ zcat "$M"; cat <<'SQL'
SET SESSION group_concat_max_len = 100000;
SELECT GROUP_CONCAT(CONCAT('SELECT ''', table_name, ''', COUNT(*) FROM scenespot.`', table_name, '`') ORDER BY table_name SEPARATOR ' UNION ALL ')
  INTO @q FROM information_schema.tables WHERE table_schema = 'scenespot';
PREPARE s FROM @q;
EXECUTE s;
SQL
} | docker exec -i rt-mariadb mariadb -uroot -N || { echo "MariaDB 복원 실패" >&2; exit 1; }
echo "MariaDB 복원+집계 $(( $(date +%s) - s ))초" >&2

# ───── Mongo ─────
# 이미지 기본 실행은 레플리카셋·keyfile·인증을 켜므로, mongod 를 직접 실행해 단독·인증 없음·자기 자신(127.0.0.1)만 열고 띄움
docker run -d --name rt-mongo --network none --memory 768m \
  --entrypoint mongod "$IMG_G" --bind_ip 127.0.0.1 --wiredTigerCacheSizeGB 0.25 >/dev/null || { echo "Mongo 임시 컨테이너 실패" >&2; exit 1; }
ok=0
for i in $(seq 60); do
  [ "$(docker exec rt-mongo mongosh --quiet --eval 'db.runCommand({ping: 1}).ok' 2>/dev/null)" = 1 ] && { ok=1; break; }
  sleep 2
done
[ "$ok" = 1 ] || { echo "Mongo 임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-mongo >&2; exit 1; }

s=$(date +%s)
# --archive 뒤에 파일 이름이 없으면 표준입력에서 읽음. --gzip: 아카이브 전체가 gzip 으로 감싸져 있음
docker exec -i rt-mongo mongorestore --quiet --archive --gzip < "$G" || { echo "Mongo 복원 실패" >&2; exit 1; }
echo "## Mongo 컬렉션별 문서 수"
docker exec rt-mongo mongosh --quiet --eval 'const x = db.getSiblingDB("scenespot_raw"); x.getCollectionNames().sort().forEach(c => print("scenespot_raw." + c + " " + x[c].countDocuments()))'
echo "Mongo 복원+집계 $(( $(date +%s) - s ))초" >&2
```

### A-10. `~/54-pitr-test.sh` (worker2, 시점 복구 리허설)

```bash
#!/bin/bash
# 시점 복구(PITR) 리허설 (worker2 에서 root 로 실행)
#   ① 최신 로컬 MariaDB 덤프를 "망 없는 임시 컨테이너"에 복원
#   ② 덤프 머리의 GTID(gtid_slave_pos) 다음부터 master binlog 사본(NFS)을 이어서 적용
#   ③ 테이블별 행 수 출력 → 매니저에서 운영 스냅숏(52)과 diff
#   운영 DB·스웜 서비스·망·데이터 폴더는 건드리지 않음 (끝나면 임시 컨테이너·익명 볼륨 삭제)
# 실행(매니저): ssh kevin@192.168.0.212 'sudo bash ~/54-pitr-test.sh' > ~/r1216-pitr.txt
set -uo pipefail

# 스웜은 이미지를 다이제스트로 받아 두므로 운영 컨테이너의 이미지 ID 를 그대로 씀
IMG_M=$(docker inspect -f '{{.Image}}' "$(docker ps -q -f name=db_mariadb-slave | head -1)" 2>/dev/null)
[ -n "$IMG_M" ] || { echo "운영 slave 컨테이너 이미지 ID 를 못 찾음" >&2; exit 1; }
M=$(ls -t /BACKUP/scenespot/mariadb/mariadb_*.sql.gz 2>/dev/null | head -1)
BL=/NFSBACKUP/mariadb/binlog/worker1             # master(worker1) binlog 사본 (backup:/NFS/db)
[ -n "$M" ] || { echo "덤프 파일 없음" >&2; exit 1; }
ls "$BL"/mysql-bin.0* >/dev/null 2>&1 || { echo "binlog 사본 없음: $BL" >&2; exit 1; }

# 덤프에 주석으로 적힌 GTID 위치 (예: -- SET GLOBAL gtid_slave_pos='0-1-1234';)
#   덤프 안에는 mysql.gtid_slave_pos 표, 도움말 표(help_topic) 본문에도 같은 글자가 있으므로
#   "줄 맨 앞"이 SET GLOBAL(주석이면 -- SET GLOBAL)인 줄만 집고, 값이 도메인-서버-번호 형식일 때만 받음
GTID=$(zcat "$M" | grep -m1 -E "^(-- )?SET GLOBAL gtid_slave_pos=" | sed -nE "s/.*gtid_slave_pos='([0-9]+-[0-9]+-[0-9]+)'.*/\1/p")
[ -n "$GTID" ] || { echo "덤프에서 GTID 를 못 찾음" >&2; exit 1; }
echo "덤프: $M" >&2
echo "덤프 시점 GTID: $GTID → 이 다음 트랜잭션부터 binlog 적용" >&2

cleanup() { docker rm -fv rt-pitr >/dev/null 2>&1; }
trap cleanup EXIT
cleanup

docker run -d --name rt-pitr --network none --memory 768m \
  -e MARIADB_ALLOW_EMPTY_ROOT_PASSWORD=1 "$IMG_M" >/dev/null || { echo "임시 컨테이너 실패" >&2; exit 1; }
ok=0
for i in $(seq 90); do
  # grep -q 는 pipefail 에서 SIGPIPE 로 실패 처리될 수 있어 grep -c 사용
  if [ "$(docker logs rt-pitr 2>&1 | grep -c 'init process done')" -ge 1 ] \
     && docker exec rt-pitr mariadb-admin ping --silent >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || { echo "임시 컨테이너가 준비되지 않음" >&2; docker logs --tail 20 rt-pitr >&2; exit 1; }

# binlog 사본을 임시 컨테이너 안으로 복사 (NFS 원본은 읽기만)
docker exec -u root rt-pitr mkdir -p /tmp/bl
docker cp "$BL"/. rt-pitr:/tmp/bl/ >/dev/null || { echo "binlog 복사 실패" >&2; exit 1; }
echo "적용할 binlog: $(docker exec rt-pitr sh -c 'ls /tmp/bl/mysql-bin.0* | xargs -n1 basename | tr "\n" " "')" >&2

s=$(date +%s)
echo "## MariaDB (master) 테이블별 행 수"
# 덤프 복원 → binlog 적용 → 행 수 세기를 한 접속에서 실행
#   (덤프가 mysql.* 계정 표까지 덮어쓰므로 접속을 새로 열지 않음)
#   binlog 는 파일 순서대로 모두 넘기고, --start-position=GTID 가 덤프 이후 트랜잭션만 골라냄
{ zcat "$M"
  docker exec -u root rt-pitr sh -c "mariadb-binlog --start-position='$GTID' /tmp/bl/mysql-bin.0*"
  cat <<'SQL'
SET SESSION group_concat_max_len = 100000;
SELECT GROUP_CONCAT(CONCAT('SELECT ''', table_name, ''', COUNT(*) FROM scenespot.`', table_name, '`') ORDER BY table_name SEPARATOR ' UNION ALL ')
  INTO @q FROM information_schema.tables WHERE table_schema = 'scenespot';
PREPARE s FROM @q;
EXECUTE s;
SQL
} | docker exec -i rt-pitr mariadb -uroot -N || { echo "복원·적용 실패" >&2; exit 1; }
echo "덤프 복원 + binlog 적용 + 집계 $(( $(date +%s) - s ))초" >&2
```

### A-11. `stack/tools/portainer-stack.yml`

```yaml
# portainer-stack.yml — Portainer 서버(매니저 1개) + 에이전트(노드 5대, global)
# 배포: cd /home/kevin/stack/tools && docker stack deploy -c portainer-stack.yml portainer --with-registry-auth --detach=false
# 접속: https://192.168.0.210/portainer/  (HAProxy 443 경유, 우리 CA 인증서. 처음 5분 안에 admin 생성)
# 포트 게시 없음: tools 망(internal) 안에서 HAProxy 만 9443 으로 접근
services:
  agent:                                   # 노드마다 하나: 그 노드의 docker.sock 으로 컨테이너·볼륨 정보를 모아 서버에 줌
    image: harbor.internal:8443/p4/portainer-agent:__VER__-sec
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - /var/lib/docker/volumes:/var/lib/docker/volumes
    networks: [tools]
    deploy:
      mode: global                         # 노드 5대 모두에 1개씩 (replicas 개념 없음)
      placement:
        constraints: [node.platform.os == linux]

  portainer:                               # 웹 화면 서버: 에이전트(tasks.agent:9001)에 붙어 클러스터 전체를 보여 줌
    image: harbor.internal:8443/p4/portainer-ce:__VER__-sec
    command: -H tcp://tasks.agent:9001 --tlsskipverify
    volumes:
      - portainer_data:/data               # 계정·설정 (매니저 /var/lib/docker/volumes, 시연용 도구라 백업 안 함)
    networks: [tools]
    deploy:
      replicas: 1
      placement:
        constraints: [node.role == manager]

networks:
  tools:                                   # 시연 도구 전용 오버레이 (internal: 밖으로 못 나감, 10.200.4.0/24, 미리 생성). HAProxy 도 붙음
    external: true

volumes:
  portainer_data:
```

### A-12. `~/scenespot/bin/50-stack-up.sh` (12-17, MaxScale 포함)

```bash
#!/usr/bin/env bash
# 50-stack-up.sh — 스웜 스택 8개를 순서대로 올림: 모니터링 → DB → MaxScale → 앱 → 입구
#   각 단계가 준비될 때까지 기다림(레플리카 충족 + DB 응답·복제 + 사이트 health) + 단계별 걸린 시간
# 사용(매니저, kevin): bin/50-stack-up.sh
# 12-16 변경: 7개 전부 (monitoring·mon-agent·db-monitor·edge 추가, haproxy 는 이제 edge 스택),
#            스택마다 그 폴더로 이동(상대 경로 설정 파일), 외부 망 확인 선행,
#            MariaDB 비밀번호를 명령줄(-p) 대신 환경변수(MYSQL_PWD)로
# 12-17 변경: MaxScale(MariaDB 자동 승격 프록시) 스택 추가 — DB 준비 확인 뒤, data-app 앞에 올림
#            (DB 가 준비되기 전에 뜨면 master 정보를 못 읽음 · secret maxscale_cnf_v2 가 먼저 있어야 함)
#            주의: 자동 승격 뒤 switchover 로 되돌리지 않았다면 slave_ok(worker2) 가 실패함 → 원래 구조 확인
set -uo pipefail
S=/home/kevin/stack
MX_DIR=$S; MX_FILE=maxscale-stack.yml; MX_STACK=maxscale   # MaxScale 스택 위치·파일·이름 (docker stack ls 와 맞출 것)
T0=$(date +%s)
log()  { echo "[$(date +%T)] $*"; }
took() { echo "$(( $(date +%s) - $1 ))s"; }

# 0. 바닥 확인: 외부 망이 없으면 재구축 상황 → 49 로
for n in frontend backend monitoring; do
  docker network inspect "$n" >/dev/null 2>&1 || { log "FAIL 망 $n 없음 → bin/49-deploy-all.sh 로 바닥부터"; exit 1; }
done
docker secret inspect maxscale_cnf_v2 >/dev/null 2>&1 || { log "FAIL secret maxscale_cnf_v2 없음 → DB 담당에게 생성 요청"; exit 1; }
[ -f "$MX_DIR/$MX_FILE" ] || { log "FAIL $MX_DIR/$MX_FILE 없음"; exit 1; }

# 스택의 모든 서비스가 레플리카 충족(예: 2/2)인지. 서비스가 하나도 없으면 아직 준비 안 된 것으로 봄
wait_replicas() {                      # $1=스택 $2=제한(초)
  local s=$1 limit=$2 t=0 n bad
  while :; do
    n=$(docker service ls -q --filter "label=com.docker.stack.namespace=$s" | wc -l)
    bad=$(docker service ls --filter "label=com.docker.stack.namespace=$s" --format '{{.Name}} {{.Replicas}}' \
          | awk '{split($2,a,"/"); if (a[1]!=a[2]+0 || a[2]+0==0) print $1" "$2}')
    [ "$n" -gt 0 ] && [ -z "$bad" ] && return 0
    [ "$t" -ge "$limit" ] && { log "FAIL $s 준비 안 됨: ${bad:-서비스 없음} → docker service ps --no-trunc"; return 1; }
    sleep 5; t=$((t+5))
  done
}

# 명령이 성공할 때까지 반복
wait_cmd() {                           # $1=설명 $2=제한(초) $3...=명령
  local d=$1 limit=$2 t=0; shift 2
  until "$@" >/dev/null 2>&1; do
    [ "$t" -ge "$limit" ] && { log "FAIL $d"; return 1; }
    sleep 5; t=$((t+5))
  done
  log "OK   $d"
}

mariadb_ok() { ssh kevin@192.168.0.211 'C=$(docker ps -q -f name=db_mariadb-master); [ -n "$C" ] && docker exec $C sh -c "MYSQL_PWD=\"\$(cat /run/secrets/mariadb_root_pw_v1)\" mariadb-admin -uroot ping"'; }
slave_ok()   { [ "$(ssh kevin@192.168.0.212 'C=$(docker ps -q -f name=db_mariadb-slave); [ -n "$C" ] && docker exec $C sh -c "MYSQL_PWD=\"\$(cat /run/secrets/mariadb_root_pw_v1)\" mariadb -uroot -e \"SHOW SLAVE STATUS\\G\""' | grep -cE 'Slave_(IO|SQL)_Running: Yes')" = 2 ]; }
mongo_ok()   { ssh kevin@192.168.0.211 'C=$(docker ps -q -f name=db_mongo1); [ -n "$C" ] && docker exec $C sh -c "mongosh --quiet -u root -p \"\$(cat /run/secrets/mongo_root_pw_v1)\" --authenticationDatabase admin --eval \"quit(rs.status().members.filter(m => m.health == 1).length == 3 ? 0 : 1)\""'; }
edge_ok()    { for s in content search user; do [ "$(curl -sk -o /dev/null -w '%{http_code}' https://192.168.0.210/api/health/$s)" = 200 ] || return 1; done; }

# 폴더로 이동해 배포 → 레플리카 충족까지 대기
up() {                                 # $1=폴더 $2=파일 $3=스택 $4=제한(초)
  local T; T=$(date +%s); log "$3 올리기 ($2)"
  cd "$1" || { log "FAIL 폴더 없음 $1"; exit 1; }
  docker stack deploy -c "$2" "$3" --with-registry-auth >/dev/null || { log "FAIL $3 배포 명령"; exit 1; }
  wait_replicas "$3" "$4" || exit 1
  log "$3 준비 ($(took $T))"
}

up "$S/monitoring"            central-stack.yml    monitoring 300   # 1/8 중앙 모니터링 (worker4)
up "$S/monitoring"            monitoring-stack.yml mon-agent  180   # 2/8 노드 수집기
up "$S"                       db-stack.yml         db         300   # 3/8 DB
wait_cmd "MariaDB master 응답" 120 mariadb_ok || exit 1
wait_cmd "slave 복제 Yes/Yes" 120 slave_ok || exit 1
wait_cmd "Mongo 3대 정상" 180 mongo_ok || exit 1
up "$MX_DIR"                   "$MX_FILE"           "$MX_STACK"   120   # 4/8 MaxScale (DB 준비 뒤)
up "$S"                       data-app-stack.yml   data-app   180   # 5/8 kafka-connect, monstache
up "$S/monitoring/db-monitor" db-monitor.yml       db-monitor 180   # 6/8 DB 감시
up "$S"                       app-stack.yml        app        240   # 7/8 valkey + 백엔드 3 + front
up "$S"                       haproxy-stack.yml    edge       120   # 8/8 입구
wait_cmd "HAProxy → front → 백엔드 → MaxScale·DB (/api/health 3개 200)" 120 edge_ok || exit 1

log "전부 올라옴 (총 $(took $T0))"
docker service ls --format '  {{.Name}} {{.Replicas}} {{.Image}}' | sort
```

### A-13. `~/scenespot/bin/51-stack-down.sh` (12-17, MaxScale 포함)

```bash
#!/usr/bin/env bash
# 51-stack-down.sh — 스웜 스택 8개를 순서대로 내림: 입구 → 앱 → MaxScale → DB → 모니터링
#   노드마다 그 스택의 컨테이너가 실제로 0개가 될 때까지 기다림 (DB 는 종료 유예 60초)
# 사용(매니저, kevin): bin/51-stack-down.sh              전부 (yes 확인)
#                      bin/51-stack-down.sh --keep-mon   모니터링 2개는 남김 (내리는 과정을 Grafana 로 볼 때)
#                      --yes 를 붙이면 확인 생략
# 데이터(/DATA bind mount)·secret·외부 망·노드 라벨은 그대로 남음
# 주의: 03:00·03:30 백업, 매시 15분 binlog, 04:00 수집 시각에 내려가 있으면 그 회차는 실패로 기록됨
# 12-16 변경: edge·db-monitor·mon-agent·monitoring 추가, worker4·매니저 컨테이너도 확인,
#            내리기 전에 sync-stack-images.py 로 service update 변경분 확인
# 12-17 변경: MaxScale 스택을 DB 바로 앞에 내림 (DB 가 먼저 내려가면 MaxScale 이 master 장애로 보고 승격을 시도함)
set -uo pipefail
MX_STACK=maxscale                      # MaxScale 스택 이름 (50 과 같게)
KEEP_MON=0; YES=0
for a in "$@"; do case "$a" in --keep-mon) KEEP_MON=1 ;; --yes) YES=1 ;; *) echo "모르는 옵션: $a"; exit 1 ;; esac; done
T0=$(date +%s)
log()  { echo "[$(date +%T)] $*"; }
took() { echo "$(( $(date +%s) - $1 ))s"; }

# 0. 팀원이 docker service update 로 바꾼 이미지 (내린 뒤에는 비교 대상이 사라짐)
[ -x ~/sync-stack-images.py ] || [ -f ~/sync-stack-images.py ] && python3 ~/sync-stack-images.py
if [ "$YES" != 1 ]; then
  read -rp "[update 반영] 이 있으면 중단 후 --apply 먼저. 스택을 내립니다 (사이트 중단, 데이터 유지). 계속하려면 yes: " a
  [ "$a" = yes ] || { echo "취소"; exit 1; }
fi

# 서비스가 사라지고, 매니저·워커 4대에서 그 스택 컨테이너가 0개가 될 때까지
wait_gone() {                          # $1=스택 $2=제한(초)
  local s=$1 limit=$2 t=0 left ip
  while :; do
    left=$(docker service ls -q --filter "label=com.docker.stack.namespace=$s" | wc -l)
    left=$(( left + $(docker ps -q --filter "label=com.docker.stack.namespace=$s" | wc -l) ))
    for ip in 211 212 213 219; do
      left=$(( left + $(ssh -o BatchMode=yes kevin@192.168.0.$ip "docker ps -q --filter label=com.docker.stack.namespace=$s" | wc -l) ))
    done
    [ "$left" -eq 0 ] && return 0
    [ "$t" -ge "$limit" ] && { log "FAIL $s 가 ${limit}s 안에 다 내려가지 않음 (남은 서비스·컨테이너 $left)"; return 1; }
    sleep 3; t=$((t+3))
  done
}

STACKS="edge app db-monitor data-app $MX_STACK db"
[ "$KEEP_MON" = 1 ] || STACKS="$STACKS mon-agent monitoring"
for s in $STACKS; do
  T=$(date +%s); log "$s 내리기"
  docker stack rm "$s" >/dev/null 2>&1
  wait_gone "$s" 180 || exit 1
  log "$s 내려감 ($(took $T))"
done
log "전부 내려감 (총 $(took $T0)). 남은 서비스:"
docker service ls --format '  {{.Name}} {{.Replicas}}'
```

### A-14. `~/sync-stack-images.py` (51 이 내리기 전에 부름)

```python
#!/usr/bin/env python3
"""docker service update 로 바꾼 이미지를 스택 파일에 따라 적는다 (팀원이 update 를 써도 다음 배포 때 되돌아가지 않게).
   판단 기준 3가지 (서비스마다):
     파일   = 스택 파일의 image:
     배포값 = 마지막 docker stack deploy 때 파일에 있던 이미지 (스택 배포가 서비스에 붙이는 라벨 com.docker.stack.image)
     실행값 = 지금 서비스 설정의 이미지 (docker service update 로 바뀌는 값)
   ┌ 실행값 ≠ 배포값, 파일 = 배포값  → 누가 update 로 바꿈        → [update 반영] 파일을 실행값으로 (--apply 때)
   ├ 실행값 = 배포값, 파일 ≠ 배포값  → 파일을 고쳤고 아직 배포 전 → [배포 대기] 파일 유지
   ├ 셋 다 다름                       → 양쪽에서 바꿈              → [충돌] 손대지 않음, 직접 판단
   └ 라벨이 없음(스택 배포가 아님)    → 예전 방식: 파일을 실행값으로 (--apply 때)
   user: 는 라벨이 없어 파일과 실행값만 비교한다 (차이는 알려 주고 --apply 때 실행값으로).
   환경변수·개수(replicas)는 보지 않는다 → 바꾼 사람이 알려 줘야 함.
   사용(매니저):  python3 sync-stack-images.py            → 차이만 출력 (파일 안 바꿈)
                  python3 sync-stack-images.py --apply    → [update 반영] 항목을 파일에 적용 (원본은 <파일>.bak-sync)
   언제: docker stack deploy·rm 직전 (발표 때 내리기 전)."""
import os, re, subprocess, sys, shutil

ROOT = os.environ.get("SYNC_STACK_ROOT", "/home/kevin/stack")   # 시험용으로만 바꿈
STACKS = {                                   # 스택 이름 → 스택 파일
    "app":        f"{ROOT}/app-stack.yml",
    "data-app":   f"{ROOT}/data-app-stack.yml",
    "db":         f"{ROOT}/db-stack.yml",
    "edge":       f"{ROOT}/haproxy-stack.yml",
    "monitoring": f"{ROOT}/monitoring/central-stack.yml",
    "mon-agent":  f"{ROOT}/monitoring/monitoring-stack.yml",
    "db-monitor": f"{ROOT}/monitoring/db-monitor/db-monitor.yml",
}
APPLY = "--apply" in sys.argv
LABEL = "com.docker.stack.image"

def sh(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

def strip_digest(img):                       # 스웜은 이미지 뒤에 @sha256:… 를 붙여 고정함 → 태그만 비교
    return img.split("@sha256")[0]

# 실행 중인 서비스: 이름 → (실행 이미지, 배포 때 이미지, 실행 계정)
running = {}
for name in sh("docker", "service", "ls", "--format", "{{.Name}}").split():
    out = sh("docker", "service", "inspect", "-f",
             "{{.Spec.TaskTemplate.ContainerSpec.Image}}|{{index .Spec.Labels \"" + LABEL + "\"}}|{{.Spec.TaskTemplate.ContainerSpec.User}}",
             name).strip()
    img, lab, user = out.split("|", 2)
    lab = "" if lab in ("", "<no value>") else lab
    running[name] = (strip_digest(img), strip_digest(lab), user)

SVC_RE   = re.compile(r'^  ([A-Za-z0-9_.-]+):\s*(#.*)?$')          # 서비스 이름 줄 (2칸)
IMAGE_RE = re.compile(r'^(    image:\s*)(["\']?)([^"\'\s#]+)(["\']?)(.*)$')
USER_RE  = re.compile(r'^(    user:\s*)(["\']?)([^"\'\s#]*)(["\']?)(.*)$')

seen, changed_any, problems, pending = set(), False, 0, 0
for stack, path in STACKS.items():
    if not os.path.isfile(path):
        print(f"[없음] {path}"); problems += 1; continue
    lines = open(path, encoding="utf-8").read().split("\n")
    in_services, svc, img_idx, user_idx, changed = False, None, None, None, False
    blocks = []                                                    # (서비스, image 줄 번호, user 줄 번호)
    for i, l in enumerate(lines):
        if re.match(r'^services:\s*(#.*)?$', l): in_services = True; continue
        if re.match(r'^\S', l) and not l.startswith("#"):          # 다른 최상위 키 → services 끝
            if svc: blocks.append((svc, img_idx, user_idx)); svc = None
            in_services = False; continue
        if not in_services: continue
        m = SVC_RE.match(l)
        if m:
            if svc: blocks.append((svc, img_idx, user_idx))
            svc, img_idx, user_idx = m.group(1), None, None; continue
        if svc and IMAGE_RE.match(l): img_idx = i
        if svc and USER_RE.match(l):  user_idx = i
    if svc: blocks.append((svc, img_idx, user_idx))

    inserts = []
    for svc, img_idx, user_idx in blocks:
        name = f"{stack}_{svc}"; seen.add(name)
        if name not in running:
            print(f"[실행 안 함] {name} (파일에만 있음)"); continue
        r_img, l_img, r_user = running[name]
        if img_idx is not None:
            m = IMAGE_RE.match(lines[img_idx]); f_img = m.group(3)
            take = False
            if f_img == r_img:
                pass                                                # 같음
            elif not l_img:
                print(f"[이미지] {name}: 파일 {f_img} → 실행 {r_img} (배포 라벨 없음)"); take = True
            elif r_img != l_img and f_img == l_img:
                print(f"[update 반영] {name}: 파일 {f_img} → 실행 {r_img}"); take = True
            elif r_img == l_img and f_img != l_img:
                print(f"[배포 대기] {name}: 파일 {f_img} (실행 {r_img}) — 파일을 고친 뒤 아직 배포 안 함, 파일 유지"); pending += 1
            else:
                print(f"[충돌] {name}: 파일 {f_img} / 배포 때 {l_img} / 실행 {r_img} — 양쪽에서 바뀜, 직접 판단"); problems += 1
            if take:
                lines[img_idx] = f"{m.group(1)}{m.group(2)}{r_img}{m.group(4)}{m.group(5)}"; changed = True
        else:
            print(f"[확인 필요] {name}: 서비스 블록에 image: 줄이 없음 (앵커 사용 등)"); problems += 1
        f_user = USER_RE.match(lines[user_idx]).group(3) if user_idx is not None else ""
        if r_user != f_user:
            print(f"[계정]   {name}: 파일 '{f_user or '(없음)'}' → 실행 '{r_user or '(이미지 기본값)'}'")
            if r_user and user_idx is not None:
                m = USER_RE.match(lines[user_idx])
                lines[user_idx] = f'{m.group(1)}"{r_user}"{m.group(5)}'; changed = True
            elif r_user and img_idx is not None:
                inserts.append((img_idx + 1, f'    user: "{r_user}"')); changed = True
            else:
                print(f"         ↳ 실행 쪽에 계정 지정이 없음: 파일의 user 줄을 지울지 직접 판단")
    for pos, text in sorted(inserts, reverse=True):
        lines.insert(pos, text)
    if changed:
        changed_any = True
        if APPLY:
            shutil.copy2(path, path + ".bak-sync")
            open(path, "w", encoding="utf-8").write("\n".join(lines))
            print(f"  → 반영: {path} (원본 {path}.bak-sync)")

for name in sorted(set(running) - seen):
    stack = name.split("_", 1)[0]
    if stack in STACKS:
        print(f"[파일에 없음] {name} (실행 중인데 스택 파일에서 못 찾음)"); problems += 1

if problems:
    print(f"\n확인 필요 {problems}건: 위 [없음]/[충돌]/[확인 필요]/[파일에 없음] 항목은 직접 확인하세요.")
if not changed_any and not problems:
    print("차이 없음: 스택 파일이 실행 중인 서비스와 같습니다." + (f" (배포 대기 {pending}건은 파일 유지)" if pending else ""))
elif changed_any and not APPLY:
    print("\n위 [update 반영]·[이미지]·[계정] 항목을 파일에 적으려면: python3 sync-stack-images.py --apply")
```

---

## 참고 자료

공식 문서
- docker swarm init (`--default-addr-pool`, `--data-path-addr`): https://docs.docker.com/reference/cli/docker/swarm/init/
- docker stack deploy / Compose Deploy Specification: https://docs.docker.com/reference/compose-file/deploy/
- Swarm secrets: https://docs.docker.com/engine/swarm/secrets/
- Swarm 서비스 네트워크 (VIP, dnsrr, gwbridge): https://docs.docker.com/engine/network/drivers/overlay/
- Docker with iptables (DOCKER-USER, FORWARD): https://docs.docker.com/engine/network/packet-filtering-firewalls/
- daemon.json 설정: https://docs.docker.com/reference/cli/dockerd/#daemon-configuration-file
- NFS exports 옵션: https://man7.org/linux/man-pages/man5/exports.5.html
- systemd.timer: https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html
- mariadb-dump (`--master-data`, `--gtid`): https://mariadb.com/docs/server/clients-and-utilities/backup-restore-and-import-clients/mariadb-dump
- mariadb-binlog (`--start-position`, `--stop-datetime`): https://mariadb.com/docs/server/clients-and-utilities/logging-tools/mariadb-binlog
- HAProxy on Docker Swarm (DNS 서비스 찾기): https://www.haproxy.com/blog/haproxy-on-docker-swarm-load-balancing-and-dns-service-discovery
- MaxScale MariaDB Monitor (자동 승격): https://mariadb.com/docs/maxscale/reference/maxscale-monitors/mariadb-monitor

블로그·GitHub
- Docker Engine v28: Hardening Container Networking: https://www.docker.com/blog/docker-engine-28-hardening-container-networking-by-default/
- moby/libnetwork #2450 (ip_forward 를 먼저 켜면 FORWARD DROP 이 빠짐): https://github.com/moby/libnetwork/issues/2450
- node_exporter textfile collector (.prom 원자적 쓰기): https://github.com/prometheus/node_exporter#textfile-collector
