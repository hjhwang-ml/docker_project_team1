# 02. Harbor 클라이언트 설정

Harbor에 이미지를 push/pull 하거나 웹 화면을 여는 모든 곳에서 한 번씩 합니다.
준비물: Harbor VM의 `~/harbor-cert/ca.crt` 한 파일 (팀장에게 받기)

| 어디 | 해야 할 것 |
|---|---|
| 팀원 Windows PC | CA 등록 + hosts (웹 화면용) |
| 각자 빌드 VM, test 서버 | CA 등록 + hosts + docker login |
| 스웜 노드 (manager, worker1~3, mon) | CA 등록 + hosts (같은 PC의 노드는 내부 IP) |

## Windows PC (관리자 PowerShell, `ca.crt`가 있는 폴더에서)

```powershell
Import-Certificate -FilePath .\ca.crt -CertStoreLocation Cert:\LocalMachine\Root

$h="$env:SystemRoot\System32\drivers\etc\hosts"
(Get-Content $h) | Where-Object {$_ -notmatch 'harbor.internal'} | Set-Content $h
Add-Content $h "192.168.0.215 harbor.internal"
ipconfig /flushdns
```
✅ 브라우저를 완전히 껐다 켜고 `https://harbor.internal:8443`이 경고 없이 열리면 끝

예전에 `harbor.test.com`을 등록했던 PC는 정리도 합니다.
```powershell
Get-ChildItem Cert:\LocalMachine\Root | Where-Object Subject -like "*harbor.test.com*" | Remove-Item
(Get-Content $h) | Where-Object {$_ -notmatch 'harbor.test.com'} | Set-Content $h
```

## Linux (빌드 VM, test 서버, 스웜 노드 — `ca.crt`를 홈 폴더에 둔 상태)

```bash
# hosts — pc1의 VM(manager, worker1)은 내부 IP 192.168.56.50, 나머지는 0.215
sudo sed -i '/harbor.test.com/d; /harbor.internal/d' /etc/hosts
echo "192.168.0.215 harbor.internal" | sudo tee -a /etc/hosts

# 도커용 CA
sudo rm -rf /etc/docker/certs.d/harbor.test.com:8443
sudo mkdir -p /etc/docker/certs.d/harbor.internal:8443
sudo cp ~/ca.crt /etc/docker/certs.d/harbor.internal:8443/ca.crt

# OS 신뢰 저장소 (curl 등)
sudo cp ~/ca.crt /usr/local/share/ca-certificates/harbor-local-ca.crt
sudo update-ca-certificates

curl https://harbor.internal:8443/api/v2.0/ping
docker login harbor.internal:8443
```
✅ `Pong`과 `Login Succeeded`

근거: 도커는 `/etc/docker/certs.d/<주소:포트>/ca.crt`를 보고, curl·브라우저 같은 다른 프로그램은 OS 신뢰 저장소를 봅니다. 그래서 두 곳에 다 넣습니다.

## push 해 보기

```bash
docker pull alpine
docker tag alpine harbor.internal:8443/p4/alpine:<본인이름>
docker push harbor.internal:8443/p4/alpine:<본인이름>
```
✅ Harbor 웹 화면 p4 프로젝트에 이미지가 보이고, 자동 스캔 결과가 나오면 끝. 확인 후 테스트 이미지는 지워 주세요.

## 자주 나는 오류

| 오류 | 원인 | 해결 |
|---|---|---|
| `x509: certificate signed by unknown authority` | `certs.d`에 CA가 없거나 폴더 이름에 `:8443`이 빠짐 | 위 "도커용 CA" 다시 |
| `no such host` | hosts에 `harbor.internal`이 없음 | hosts 줄 확인 |
| 접속이 멈춤(timeout) | 허용 대역(0.x·56.x·57.x) 밖에서 접속 | Harbor 방화벽 규칙 확인 |
| 브라우저 경고가 계속 뜸 | IP로 접속함 | 반드시 `harbor.internal:8443`으로 접속 |
