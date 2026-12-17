# SceneSpot 서버 구축 워크북

Harbor · Gitea · 테스트 서버 · 프론트/백엔드/Valkey 컨테이너

- 기준: 부트캠프 P4 작업 대화(2026-12-04 ~ 12-15)에서 실제로 실행한 명령 중 **최종적으로 적용된 것만** 순서대로 정리
- 틀렸던 명령, 트러블슈팅 과정은 제외
- 파일 편집은 전부 `tee`/heredoc/`sed` (nano 미사용)

## 0. 서버 정보

| 서버 | IP | 계정 | 역할 |
|---|---|---|---|
| harbor | 192.168.0.215 / 56.50 | kevin (sudo) | Harbor, SonarQube, Gitea |
| test | 192.168.0.217 | kevin (sudo) | compose 테스트 서버, Gitea 러너 |
| 주소 | `harbor.internal:8443`, `gitea.internal:3000` | | |

OS: Ubuntu 26.04 / Docker 29.10.1 / Compose v5.8.1

---

## 1. Harbor 서버

### 1-1. SSH 설치

```bash
sudo apt install -y openssh-server
sudo systemctl enable --now ssh
```

### 1-2. Docker 설치

test 서버와 같은 방식(공식 저장소, 버전 고정) → **3-1 참고**. 설치 후:

```bash
sudo usermod -aG docker kevin
exit   # 재접속해야 그룹 반영
```

### 1-3. Harbor 내려받기 (v2.15.5, offline installer)

```bash
mkdir -p ~/harbor && cd ~/harbor
VER=v2.15.5
wget https://github.com/goharbor/harbor/releases/download/${VER}/harbor-offline-installer-${VER}.tgz
tar xzvf harbor-offline-installer-${VER}.tgz
cd ~/harbor/harbor
cp harbor.yml.tmpl harbor.yml
```

### 1-4. 자체 CA + 서버 인증서 (Harbor Local CA)

```bash
mkdir -p ~/harbor-cert && cd ~/harbor-cert

openssl genrsa -out ca.key 4096
openssl req -x509 -new -nodes -sha512 -days 3650 \
  -subj "/C=KR/O=Harbor/CN=Harbor Local CA" \
  -key ca.key -out ca.crt

openssl genrsa -out harbor.internal.key 4096
openssl req -sha512 -new -subj "/C=KR/O=Harbor/CN=harbor.internal" \
  -key harbor.internal.key -out harbor.internal.csr

tee v3.ext > /dev/null <<'EOF'
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=@alt_names

[alt_names]
DNS.1=harbor.internal
IP.1=192.168.0.215
IP.2=192.168.56.50
IP.3=127.0.0.1
EOF

openssl x509 -req -sha512 -days 825 -extfile v3.ext \
  -CA ca.crt -CAkey ca.key -CAcreateserial \
  -in harbor.internal.csr -out harbor.internal.crt

openssl verify -CAfile ca.crt harbor.internal.crt   # → OK
```

> `ca.key`는 Harbor VM 밖으로 내보내지 않는다. 팀원에게는 `ca.crt`만 배포.

### 1-5. harbor.yml 설정 → 설치 (Trivy 포함)

```bash
sudo mkdir -p /data/cert
sudo cp ~/harbor-cert/harbor.internal.crt ~/harbor-cert/harbor.internal.key /data/cert/
sudo chmod 600 /data/cert/harbor.internal.key

cd /home/kevin/harbor/harbor
sudo sed -i \
  -e 's/^hostname:.*/hostname: harbor.internal/' \
  -e 's#^\(\s*certificate:\).*#\1 /data/cert/harbor.internal.crt#' \
  -e 's#^\(\s*private_key:\).*#\1 /data/cert/harbor.internal.key#' \
  -e 's/^harbor_admin_password:.*/harbor_admin_password: <관리자비밀번호>/' \
  harbor.yml
# https 포트 443 → 8443 (harbor.yml https 블록의 port 줄)
grep -nE '^hostname|port:|certificate:|private_key:' harbor.yml

sudo ./install.sh --with-trivy
```

> `./prepare --with-trivy` 따로 실행 후 `install.sh`를 옵션 없이 돌리면 Trivy가 빠지므로 **`install.sh --with-trivy` 한 번**으로.
> 설정만 바꿀 때: `sudo docker compose down && sudo ./prepare --with-trivy && sudo docker compose up -d`

### 1-6. 확인

```bash
cd /home/kevin/harbor/harbor
sudo docker compose ps        # 전부 healthy, trivy-adapter 포함
openssl s_client -connect 127.0.0.1:8443 -servername harbor.internal </dev/null 2>/dev/null \
  | openssl x509 -noout -issuer -ext subjectAltName
curl --cacert ~/harbor-cert/ca.crt --resolve harbor.internal:8443:127.0.0.1 \
  https://harbor.internal:8443/api/v2.0/ping      # → Pong
```

- Harbor 시작/중지: `sudo docker compose …` (설정 파일이 root 전용)
- `docker login/push/pull`: sudo 없이 개인 계정

### 1-7. 재부팅 자동 기동 (harbor.service)

```bash
sudo tee /etc/systemd/system/harbor.service >/dev/null <<'EOF'
[Unit]
Description=Harbor
After=docker.service network-online.target
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/home/kevin/harbor/harbor
ExecStartPre=/bin/sleep 10
ExecStart=/usr/bin/docker compose up -d
ExecStop=/usr/bin/docker compose down

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable harbor.service
```

### 1-8. 방화벽 (harbor-fw)

허용 대역: 0.x / 56.x / 57.x, 포트: 22 · 80 · 8443 · 9000(SonarQube)
Gitea를 올린 뒤에는 `PORTS`에 `3000 2222`를 추가하고 `sudo systemctl restart harbor-fw`.

```bash
sudo tee /usr/local/sbin/harbor-fw.sh > /dev/null <<'EOF'
#!/bin/bash
set -e
ALLOW="192.168.0.0/24 192.168.56.0/24 192.168.57.0/24"
DOCKER_NET="10.90.0.0/16"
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
EOF
sudo chmod +x /usr/local/sbin/harbor-fw.sh

sudo tee /etc/systemd/system/harbor-fw.service > /dev/null <<'EOF'
[Unit]
Description=Harbor iptables rules
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/harbor-fw.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target docker.service
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now harbor-fw.service
systemctl is-active harbor-fw.service      # → active
```

### 1-9. Harbor 프로젝트·계정 (웹 UI)

- 프로젝트 `p4` 생성, 프로젝트 설정에서 push 시 자동 스캔 켜기
- 계정: nara(Project Admin), hyunjin·sooho·hyungjin(Developer)
  - 비밀번호 정책: 8자 이상, 대문자·소문자·숫자 각 1개 이상
- CI용 로봇 계정: `robot$p4+ci` (p4 → Robot Accounts)
- 이미지 경로 규칙
  - `harbor.internal:8443/p4/base/...` → base 이미지
  - `harbor.internal:8443/p4/...` → 수정 후 빌드한 이미지

### 1-10. 클라이언트(빌드 VM·스웜 노드) 등록

```bash
echo "192.168.0.215 harbor.internal" | sudo tee -a /etc/hosts

sudo mkdir -p /etc/docker/certs.d/harbor.internal:8443
sudo cp ~/ca.crt /etc/docker/certs.d/harbor.internal:8443/ca.crt
sudo cp ~/ca.crt /usr/local/share/ca-certificates/harbor-local-ca.crt
sudo update-ca-certificates

curl https://harbor.internal:8443/api/v2.0/ping      # → Pong
docker login harbor.internal:8443
```

### 1-11. Windows PC 등록 (관리자 PowerShell)

```powershell
cd C:\Users\hi\Desktop
Import-Certificate -FilePath .\ca.crt -CertStoreLocation Cert:\LocalMachine\Root

$h="$env:SystemRoot\System32\drivers\etc\hosts"
(Get-Content $h) | Where-Object {$_ -notmatch 'harbor.internal'} | Set-Content $h
Add-Content $h "192.168.0.215 harbor.internal gitea.internal"
ipconfig /flushdns
```

브라우저를 완전히 종료 후 `https://harbor.internal:8443`

---

## 2. Gitea (Harbor VM에 설치)

### 2-1. Gitea 전용 인증서 (Harbor Local CA로 서명)

```bash
mkdir -p ~/gitea/certs && cd ~/gitea/certs && \
openssl genrsa -out gitea.key 4096 && \
openssl req -new -key gitea.key -out gitea.csr -subj "/C=KR/O=P4/CN=gitea.internal" && \
cat > v3.ext <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=@alt_names
[alt_names]
DNS.1=gitea.internal
IP.1=192.168.0.215
EOF
openssl x509 -req -in gitea.csr -CA ~/harbor-cert/ca.crt -CAkey ~/harbor-cert/ca.key \
  -CAcreateserial -out gitea.crt -days 365 -sha256 -extfile v3.ext && \
chmod 600 gitea.key && \
openssl verify -CAfile ~/harbor-cert/ca.crt gitea.crt
```

### 2-2. compose 작성 → 기동

```bash
sudo mkdir -p /DATA/gitea && sudo chown $(id -u):$(id -g) /DATA/gitea

cat > ~/gitea/compose.yml <<EOF
services:
  gitea:
    image: docker.gitea.com/gitea:28.4.0
    container_name: gitea
    restart: always
    mem_limit: 512m
    cpus: 0.5
    oom_score_adj: 300
    environment:
      - USER_UID=$(id -u)
      - USER_GID=$(id -g)
      - TZ=Asia/Seoul
      - GITEA__database__DB_TYPE=sqlite3
      - GITEA__server__PROTOCOL=https
      - GITEA__server__CERT_FILE=/certs/gitea.crt
      - GITEA__server__KEY_FILE=/certs/gitea.key
      - GITEA__server__DOMAIN=gitea.internal
      - GITEA__server__ROOT_URL=https://gitea.internal:3000/
      - GITEA__server__SSH_DOMAIN=gitea.internal
      - GITEA__server__SSH_PORT=2222
      - GITEA__security__INSTALL_LOCK=true
      - GITEA__service__DISABLE_REGISTRATION=true
    volumes:
      - /DATA/gitea:/data
      - ./certs:/certs:ro
    ports:
      - "3000:3000"
      - "2222:22"
EOF

cd ~/gitea && docker compose up -d && sleep 8 && docker compose logs --tail 6
echo "192.168.0.215 gitea.internal" | sudo tee -a /etc/hosts
curl -s -o /dev/null -w '%{http_code}\n' --cacert ~/harbor-cert/ca.crt https://gitea.internal:3000   # → 200
```

- 자원 상한·`oom_score_adj`: 메모리 부족 시 Harbor보다 Gitea가 먼저 정리되도록
- 방화벽: `harbor-fw.sh`의 `PORTS`에 `3000 2222` 추가 후 재시작

### 2-3. 계정 생성

```bash
read -rsp 'Gitea 관리자 비밀번호: ' GPW; echo
docker exec -u git gitea gitea admin user create --admin --username hyunjin \
  --email hyunjin@p4.local --password "$GPW" --must-change-password=false
unset GPW

for u in nara sooho hyungjin; do
  docker exec -u git gitea gitea admin user create --username $u \
    --email $u@p4.local --random-password
done
```

### 2-4. 조직·레포 (웹 UI)

1. 조직 `team1` 생성 → developers 팀에 팀원 추가
2. 새 마이그레이션: GitHub `docker_project_team1` → 소유자 `team1`, 비공개
3. 레포 설정 → **리포지토리 액션 사용** 켜기
4. 레포 시크릿 등록: `HARBOR_USER`, `HARBOR_PW`, `SONAR_TOKEN`
5. 브랜치 보호: `main` 직접 push 금지 (PR로만 병합)

Windows git 인증서 오류 시:

```powershell
git config --global http.sslBackend schannel
```

### 2-5. Gitea 러너 (test 서버)

러너 바이너리 `gitea-runner-6.2.0-linux-amd64`를 받아 test 서버 `~/gitea-runner`에 둔 뒤:

```bash
cd ~/gitea-runner
mv gitea-runner-6.2.0-linux-amd64 gitea-runner
chmod +x gitea-runner
./gitea-runner --version

echo "192.168.0.215 gitea.internal" | sudo tee -a /etc/hosts
curl -s -o /dev/null -w '%{http_code}\n' https://gitea.internal:3000   # → 200

# 토큰: 조직 team1 → 설정 → 액션 → 러너
read -rsp 'Runner 등록 토큰: ' RTOKEN; echo
echo "길이: ${#RTOKEN}"     # 40
./gitea-runner register --no-interactive --instance https://gitea.internal:3000 \
  --token "$RTOKEN" --name test-runner --labels harbor-ci:host
unset RTOKEN
```

systemd 등록:

```bash
sudo tee /etc/systemd/system/gitea-runner.service >/dev/null <<EOF
[Unit]
Description=Gitea Runner
After=network-online.target docker.service
Wants=network-online.target

[Service]
User=kevin
WorkingDirectory=/home/kevin/gitea-runner
ExecStart=/home/kevin/gitea-runner/gitea-runner daemon
Restart=always

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload && sudo systemctl enable --now gitea-runner
systemctl status gitea-runner --no-pager | head -10
docker ps >/dev/null && echo "docker OK"
```

조직 설정 → 러너 목록에서 `test-runner`가 Idle이면 완료.

### 2-6. CI 워크플로 (`.gitea/workflows/ci.yml`)

```bash
cd ~/docker_project_team1
cat > .gitea/workflows/ci.yml <<'EOF'
name: ci
on:
  workflow_dispatch:
  push:
    branches: ['**']
    paths:
      - 'dev/be-user/**'
      - 'dev/be-content/**'
      - 'dev/be-search/**'
      - 'dev/common/**'
      - 'dev/frontend/**'
      - 'dev/valkey/**'
env:
  REGISTRY: harbor.internal:8443
jobs:
  build:
    runs-on: harbor-ci
    strategy:
      fail-fast: false
      max-parallel: 1
      matrix:
        include:
          - { service: be-user,    context: dev,          sources: "be-user,common" }
          - { service: be-content, context: dev,          sources: "be-content,common" }
          - { service: be-search,  context: dev,          sources: "be-search,common" }
          - { service: frontend,   context: dev/frontend, sources: "." }
          - { service: valkey,     context: dev/valkey,   sources: "." }
    env:
      SERVICE: ${{ matrix.service }}
      SERVICE_DIR: dev/${{ matrix.service }}
      CONTEXT: ${{ matrix.context }}
      SONAR_SOURCES: ${{ matrix.sources }}
    steps:
      - uses: actions/checkout@v4

      - name: SonarQube scan
        env:
          SONAR_TOKEN: ${{ secrets.SONAR_TOKEN }}
        run: |
          docker run --rm -e SONAR_TOKEN -e SONAR_USER_HOME=/tmp/.sonar \
            -u "$(id -u):$(id -g)" \
            -v "$PWD/$CONTEXT:/usr/src" \
            sonarsource/sonar-scanner-cli \
            -Dsonar.host.url=http://192.168.0.215:9000 \
            -Dsonar.projectKey=$SERVICE \
            -Dsonar.sources=$SONAR_SOURCES \
            -Dsonar.qualitygate.wait=false

      - name: Build and push
        env:
          HARBOR_USER: ${{ secrets.HARBOR_USER }}
          HARBOR_PW: ${{ secrets.HARBOR_PW }}
        run: |
          TAG=${GITHUB_SHA::7}
          echo "$HARBOR_PW" | docker login $REGISTRY -u "$HARBOR_USER" --password-stdin
          docker build -f "$SERVICE_DIR/Dockerfile" -t $REGISTRY/p4/$SERVICE:$TAG "$CONTEXT"
          docker push $REGISTRY/p4/$SERVICE:$TAG
          docker logout $REGISTRY
EOF
git checkout -b chore/ci
git add .gitea/workflows/ci.yml
git commit -m "ci: 전 서비스 매트릭스 빌드"
git push origin chore/ci       # main은 보호 → PR로 병합
```

- `max-parallel: 1`: host 러너는 `~/.docker/config.json`을 공유하므로 login/logout 충돌 방지
- be-* 는 빌드 컨텍스트가 `dev/` (common 공유), frontend·valkey는 자기 폴더

---

## 3. 테스트 서버 (test, 192.168.0.217)

### 3-1. Docker 29.10.1 / Compose v5.8.1 설치 (버전 고정)

```bash
for p in docker.io docker-compose docker-compose-v2 podman-docker containerd runc; do
  sudo apt-get remove -y $p 2>/dev/null; done

sudo apt-get update && sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

. /etc/os-release
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: amd64
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update

D=$(apt-cache madison docker-ce | awk '$3 ~ /29\.10\.1/ {print $3; exit}')
C=$(apt-cache madison docker-compose-plugin | awk '$3 ~ /5\.8\.1/ {print $3; exit}')
echo "docker=$D compose=$C"

sudo apt-get install -y docker-ce=$D docker-ce-cli=$D containerd.io \
  docker-buildx-plugin docker-compose-plugin=$C
sudo apt-mark hold docker-ce docker-ce-cli docker-compose-plugin
sudo usermod -aG docker $USER
```

### 3-2. 로그 로테이션

```bash
sudo tee /etc/docker/daemon.json > /dev/null <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
EOF
sudo systemctl restart docker
```

### 3-3. Harbor CA 등록

```bash
scp kevin@192.168.0.215:~/harbor-cert/ca.crt ~/ca.crt
echo "192.168.0.215 harbor.internal gitea.internal" | sudo tee -a /etc/hosts

sudo mkdir -p /etc/docker/certs.d/harbor.internal:8443
sudo cp ~/ca.crt /etc/docker/certs.d/harbor.internal:8443/ca.crt
sudo cp ~/ca.crt /usr/local/share/ca-certificates/harbor-local-ca.crt
sudo update-ca-certificates
```

### 3-4. 서버 모드(GUI 끄기)

```bash
sudo systemctl set-default multi-user.target
sudo reboot
```

### 3-5. 확인 (재접속 후)

```bash
id -nG | grep -w docker && docker version --format '{{.Server.Version}}'   # 29.10.1
docker compose version                                                      # v5.8.1
apt-mark showhold
curl https://harbor.internal:8443/api/v2.0/ping                             # Pong

read -rsp 'Harbor password: ' HP; echo
printf '%s' "$HP" | docker login harbor.internal:8443 -u hyunjin --password-stdin; unset HP
```

---

## 4. 프론트 · 백엔드 · Valkey 컨테이너

### 4-1. 구성

| 서비스 | 이미지 | 빌드 컨텍스트 |
|---|---|---|
| frontend (Nginx) | `p4/frontend` | `dev/frontend` |
| be-content (FastAPI, 7 API) | `p4/be-content` | `dev` |
| be-search (FastAPI, 2 API) | `p4/be-search` | `dev` |
| be-user (FastAPI, 8 API) | `p4/be-user` | `dev` |
| valkey (캐시 전용) | `p4/valkey` | `dev/valkey` |

- 태그 변수(`~/p4-compose/.env`): `FE_TAG`, `BE_CONTENT_TAG`, `BE_SEARCH_TAG`, `BE_USER_TAG`, `VALKEY_TAG`
- compose 프로젝트명 `p4`, 네트워크 `frontend` / `backend` / `monitoring`

### 4-2. Valkey 이미지

`dev/valkey/valkey.conf`

```conf
save ""
appendonly no
maxmemory 256mb
maxmemory-policy allkeys-lru
maxmemory-samples 10
lazyfree-lazy-eviction yes
lazyfree-lazy-expire yes
bind 0.0.0.0
protected-mode yes
port 6379
timeout 300
tcp-keepalive 60
rename-command FLUSHALL ""
rename-command FLUSHDB ""
rename-command KEYS ""
rename-command DEBUG ""
loglevel notice
```

`dev/valkey/Dockerfile`

```dockerfile
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/valkey:8-alpine
COPY valkey.conf /usr/local/etc/valkey/valkey.conf
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD valkey-cli -a "$VALKEY_PASSWORD" --no-auth-warning ping | grep -q PONG
CMD ["sh", "-c", "exec valkey-server /usr/local/etc/valkey/valkey.conf --requirepass \"$VALKEY_PASSWORD\""]
```

`compose.app.yml`의 valkey 블록 (compose.yml의 valkey를 덮어씀, 볼륨 없음)

```yaml
  valkey:
    image: ${REG}/valkey:${VALKEY_TAG:-v0.1.0}
    command: ["sh", "-c", "exec valkey-server /usr/local/etc/valkey/valkey.conf --requirepass \"$$VALKEY_PASSWORD\""]
    environment:
      VALKEY_PASSWORD: ${VALKEY_PASSWORD}
    deploy:
      resources: { limits: { memory: 384m } }
```

### 4-3. 최초 빌드 · push · 기동

```bash
cd ~/docker_project_team1/dev; REG=harbor.internal:8443/p4

docker build -t $REG/frontend:v0.3.2 frontend && docker push $REG/frontend:v0.3.2
docker build -t $REG/valkey:v0.1.0 valkey     && docker push $REG/valkey:v0.1.0
for S in be-content be-search be-user; do
  docker build -f $S/Dockerfile -t $REG/$S:v0.3.0 . && docker push $REG/$S:v0.3.0
done

cd ~/p4-compose
grep -q '^VALKEY_TAG=' .env || echo 'VALKEY_TAG=v0.1.0' >> .env
docker compose --profile app up -d --no-deps frontend be-content be-search be-user valkey
```

> Valkey 이미지를 Harbor에 push한 **다음에** compose.app.yml을 반영.

### 4-4. 소스 수정 후 재배포 (서비스 단위)

```bash
REG=harbor.internal:8443/p4; S=be-content; TAG=v0.5.1      # 고친 서비스 / 새 태그(덮어쓰지 않기)

cd ~/docker_project_team1/dev
docker build -f $S/Dockerfile -t $REG/$S:$TAG .            # 백엔드
# docker build -t $REG/frontend:$TAG frontend              # 프론트
# docker build -t $REG/valkey:$TAG valkey                  # Valkey
docker push $REG/$S:$TAG

cd ~/p4-compose
sed -i "s/^BE_CONTENT_TAG=.*/BE_CONTENT_TAG=$TAG/" .env    # FE_TAG / BE_SEARCH_TAG / BE_USER_TAG / VALKEY_TAG
docker compose --profile app up -d --no-deps $S

sleep 10
docker compose --profile app ps $S
docker compose logs $S --tail 20
```

- 다른 팀원 컨테이너는 건드리지 않도록 **서비스 이름 지정 + `--no-deps`**
- 프론트 수정 시 `index.html`·`app.js`의 `?v=` 숫자도 올림 (브라우저 캐시)
- 미리 보기: `docker compose --profile app up -d --dry-run`

### 4-5. 확인

```bash
cd ~/p4-compose
docker compose ps                 # 전부 healthy
docker compose exec valkey sh -c 'valkey-cli -a "$VALKEY_PASSWORD" --no-auth-warning INFO stats' \
  | grep -E 'keyspace_(hits|misses)|evicted_keys'
```

최종 태그(2026-12-13 기준): frontend v0.3.11, be-content v0.5.1, be-search v0.4.2, be-user v0.4.7, valkey v0.1.0
