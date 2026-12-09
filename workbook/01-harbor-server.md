# 01. Harbor 서버 구축

- 대상: harbor VM (192.168.0.215 / 192.168.56.50), 계정 kevin (root 로그인 불가, sudo 사용)
- 결과: `https://harbor.internal:8443` 에서 Harbor + Trivy 동작, 허용한 대역에서만 접속
- 파일 원본: [`infra/harbor/`](../infra/harbor/)

## 0. 준비

| 항목 | 값 | 근거 |
|---|---|---|
| VM | 2코어 / 6GB / 디스크 100GB | Harbor만이면 2GB로도 되지만 SonarQube를 같이 올려서 6GB. 이미지가 계속 쌓이므로 디스크는 넉넉히 |
| 네트워크 | NAT + 호스트 전용(56.50) + 브리지(0.215) | Trivy가 인터넷에서 취약점 DB를 받아야 하고(NAT), 다른 PC의 노드도 닿아야 한다(브리지) |
| Docker | 29.10.1, Compose v5.8.1 | 팀 공통 버전 |

인터넷 확인: `curl -I https://ghcr.io` 가 응답해야 Trivy 스캔이 됩니다.

## 1. Harbor 내려받기

```bash
mkdir -p ~/harbor && cd ~/harbor
VER=v2.15.5
wget https://github.com/goharbor/harbor/releases/download/${VER}/harbor-offline-installer-${VER}.tgz
tar xzvf harbor-offline-installer-${VER}.tgz
cd ~/harbor/harbor
cp harbor.yml.tmpl harbor.yml
```
offline installer는 이미지를 모두 포함해서 설치 중에 인터넷이 끊겨도 됩니다.

## 2. 인증서 만들기

[`infra/harbor/cert/`](../infra/harbor/cert/)의 `make-cert.sh`와 `v3.ext`를 VM의 `~/harbor-cert/`에 두고 실행합니다.

```bash
cd ~/harbor-cert && bash make-cert.sh
```
✅ 마지막 줄에 `harbor.internal.crt: OK`

```bash
sudo mkdir -p /data/cert
sudo cp ~/harbor-cert/harbor.internal.crt ~/harbor-cert/harbor.internal.key /data/cert/
sudo chmod 600 /data/cert/harbor.internal.key
```
⚠️ `ca.key`는 VM 밖으로 내보내지 않습니다. 팀원에게는 `ca.crt`만 줍니다.

## 3. harbor.yml 수정

nano 대신 sed로 바꿉니다. 비밀번호는 직접 정해서 넣고, 이 저장소에는 적지 않습니다.

```bash
cd ~/harbor/harbor
sed -i \
  -e 's|^hostname:.*|hostname: harbor.internal|' \
  -e 's|^\(\s*port:\) 443|\1 8443|' \
  -e 's#^\(\s*certificate:\).*#\1 /data/cert/harbor.internal.crt#' \
  -e 's#^\(\s*private_key:\).*#\1 /data/cert/harbor.internal.key#' \
  -e 's|^harbor_admin_password:.*|harbor_admin_password: <관리자비밀번호>|' \
  harbor.yml
grep -nE '^hostname|port:|certificate:|private_key:' harbor.yml
```
✅ `harbor.internal`, `8443`, `/data/cert/harbor.internal.*`이 보이면 됩니다.

## 4. Trivy 포함 설치

```bash
sudo ./install.sh --with-trivy
sudo docker compose ps
```
✅ 모든 컨테이너가 `Up (healthy)`이고 목록에 `trivy-adapter`가 있어야 합니다.
이미 설치한 뒤 설정만 바꿀 때는 `sudo docker compose down && sudo ./prepare --with-trivy && sudo docker compose up -d`.

## 5. 재부팅 대비 (harbor.service)

재부팅하면 컨테이너들이 `harbor-log`보다 먼저 떠서 `Exited (128)`로 죽는 일이 있습니다.

```bash
sudo cp harbor.service /etc/systemd/system/harbor.service    # infra/harbor/harbor.service
sudo systemctl daemon-reload
sudo systemctl enable harbor.service
```

## 6. 방화벽 (harbor-fw)

```bash
sudo cp harbor-fw.sh /usr/local/sbin/harbor-fw.sh && sudo chmod +x /usr/local/sbin/harbor-fw.sh
sudo cp harbor-fw.service /etc/systemd/system/harbor-fw.service
sudo systemctl daemon-reload
sudo systemctl enable --now harbor-fw.service
systemctl is-active harbor-fw.service
```
✅ `active`

## 7. 확인

```bash
openssl s_client -connect 127.0.0.1:8443 -servername harbor.internal </dev/null 2>/dev/null \
  | openssl x509 -noout -issuer -ext subjectAltName
curl --cacert ~/harbor-cert/ca.crt --resolve harbor.internal:8443:127.0.0.1 \
  https://harbor.internal:8443/api/v2.0/ping
```
✅ issuer에 `Harbor Local CA`, 마지막에 `Pong`

## 8. 웹 설정

1. `https://harbor.internal:8443` 에 admin으로 로그인 → 비밀번호 변경
2. **Administration → Interrogation Services**에서 Trivy가 Default 스캐너인지 확인
3. 프로젝트 `p4` 생성, 설정에서 **Automatically scan images on push** 켜기
4. 팀원 계정 생성(hyunjin, nara, sooho, hyungjin) → p4 멤버로 추가 (nara: Project Admin, 나머지: Developer)

다음: [02. Harbor 클라이언트 설정](02-harbor-client.md)
