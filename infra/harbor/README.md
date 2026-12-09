# Harbor (이미지 레지스트리)

| 항목 | 값 |
|---|---|
| 주소 | `https://harbor.internal:8443` |
| 버전 | v2.15.5 (offline installer, `--with-trivy`) |
| VM | harbor — 2코어 / 6GB / 100GB, Ubuntu 26.04, sudo 계정 kevin |
| IP | 192.168.0.215 (브리지), 192.168.56.50 (호스트 전용) |
| 설치 경로 | `/home/kevin/harbor/harbor` |
| 인증서 | 자체 CA `Harbor Local CA` → 서버 인증서 `harbor.internal` (`/data/cert/`) |
| 도커 대역 | 10.90.0.0/16 |
| 같은 VM | SonarQube(9000), 백업 |

## 파일

| 파일 | 서버 위치 | 설명 |
|---|---|---|
| [`cert/make-cert.sh`](cert/make-cert.sh), [`cert/v3.ext`](cert/v3.ext) | `~/harbor-cert/` | CA와 서버 인증서 발급 |
| [`harbor-fw.sh`](harbor-fw.sh) | `/usr/local/sbin/harbor-fw.sh` | iptables 방화벽 |
| [`harbor-fw.service`](harbor-fw.service) | `/etc/systemd/system/` | 도커 뒤에 방화벽 적용 |
| [`harbor.service`](harbor.service) | `/etc/systemd/system/` | 재부팅 후 Harbor 자동 기동 |

`harbor.yml`은 관리자 비밀번호가 들어 있어 올리지 않습니다. 기본값에서 바꾼 부분은 아래와 같습니다.

```yaml
hostname: harbor.internal
https:
  port: 8443
  certificate: /data/cert/harbor.internal.crt
  private_key: /data/cert/harbor.internal.key
```

## 프로젝트·이미지 규칙

| 경로 | 넣는 이미지 |
|---|---|
| `harbor.internal:8443/p4/base/` | 공식 이미지를 그대로 받아 둔 base 이미지만 (mariadb, mongo, valkey, nginx, python, elasticsearch, kafka, monstache) |
| `harbor.internal:8443/p4/` | 우리가 수정해서 빌드한 이미지만 (frontend, be-content, be-search, be-user, valkey …) |

- 태그는 덮어쓰지 않고 항상 올립니다(`v0.3.1` → `v0.3.2`). 어느 버전이 떠 있는지 추적하고 되돌릴 수 있게 하려는 것입니다.
- 계정: hyunjin, nara(p4 Project Admin), sooho, hyungjin

## 선택과 근거

| 선택 | 근거 |
|---|---|
| Harbor를 별도 VM에 둠 | 스웜 노드가 바뀌거나 재구성돼도 이미지 저장소는 그대로 남는다. 다른 팀도 같은 레지스트리를 쓸 수 있다. |
| stable 버전(v2.15.5) | 가장 최신 릴리스보다 이미 패치가 쌓인 버전이 안정적이다. |
| Trivy 포함 설치 | push한 이미지의 취약점을 Harbor 화면에서 바로 확인한다(보안 파트와 연결). |
| 이름을 `harbor.internal`로 | 팀·프로젝트 이름이 들어가지 않은 일반 이름이라 팀이 바뀌어도 그대로 쓴다. `.internal`은 내부망용 이름이라 실제 도메인과 겹치지 않는다. |
| 자체 CA로 서명 | 서버 인증서를 다시 만들어도 클라이언트는 `ca.crt`만 한 번 등록하면 된다. |
| 포트 8443 | 같은 VM의 다른 서비스와 443이 겹치지 않게 했다. |
| 방화벽을 DOCKER-USER 체인에 | 도커가 연 포트는 INPUT 체인을 거치지 않아 ufw로는 막히지 않는다. |

설치 순서는 [워크북 01](../../workbook/01-harbor-server.md), 팀원 PC·노드 설정은 [워크북 02](../../workbook/02-harbor-client.md)에 있습니다.
