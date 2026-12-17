# 7. 보안 검사 — SonarQube / Trivy / Harbor scan

평소 구성: 소스 코드는 **SonarQube (192.168.0.215:9000)**, image 는 **Trivy** 와 **Harbor scan (harbor.internal:8443)** 으로 검사합니다. 실행 중인 container 의 권한은 Docker Swarm 노드 5대에서 직접 확인합니다. 검사는 test 서버 (192.168.0.217, 계정 kevin) 에서 하며, Harbor CA 인증서를 등록해 둔 서버여야 합니다 (`/etc/docker/certs.d/harbor.internal:8443`).

| 구분 | SonarQube | Trivy | Harbor scan |
|---|---|---|---|
| 검사하는 것 | 소스 코드와 Dockerfile | 서버에 있는 image | Harbor 에 저장된 image |
| 찾는 것 | bug, 보안 약점, 코드 안의 비밀번호 | 라이브러리의 공개된 취약점 (CVE), secret | 라이브러리의 공개된 취약점 (CVE) |
| 실행하는 때 | image 를 만들기 전 | Harbor 에 올리기 전 | push 할 때 자동, 그 뒤 매일 |

- 코드의 문제는 image 를 만들기 전에, 라이브러리의 취약점은 image 가 만들어진 뒤에 보입니다.
- 새 CVE 는 계속 공개되므로 저장된 image 도 매일 다시 검사합니다. Harbor scan 은 Harbor 에 들어 있는 Trivy 가 실행합니다.
- 실행 중인 container 의 권한은 세 검사로 알 수 없어서 노드에서 직접 확인합니다 (7-7).

## 7-1. 판정 기준

| 구분 | 항목 | 통과 조건 |
|---|---|---|
| A. 소스 코드 (SonarQube) | Quality Gate 「SceneSpot」 | 새 코드의 Issues 0건, Security Hotspots 검토 100 %, 중복 줄 3 % 이하 |
| B. image (Trivy, Harbor scan) | Critical, High CVE | 0건 |
| B. image (Trivy) | secret | 0건 |
| C. 실행 권한 | 실행 사용자 | root 가 아님 (uid 가 0 이 아님) |
| C. 실행 권한 | 권한 상승 | `no-new-privileges` 켜짐, `privileged` 꺼짐 |

- Coverage 조건은 뺐습니다. 테스트 코드가 없어 늘 0 % 이므로, 기본 Gate (Sonar way, 80 % 이상) 로는 항상 실패합니다.
- Medium 이하 CVE 는 판정하지 않습니다. Harbor 화면에서 볼 수 있습니다.
- 실행 중인 서비스에 공격 요청을 보내는 검사 (DAST) 는 범위에서 제외했습니다.
- CVE 예외: 고친 버전이 아직 없는 CVE 는 그 기능을 실제로 쓰는지 보고 승인합니다.

## 7-2. SonarQube — 프로젝트와 token 만들기 (브라우저, 한 번만)

1. `https://192.168.0.215:9000` 에 로그인 → **Create a local project**
2. Project display name 과 Project key 는 `SceneSpot`, Main branch 는 `main`
3. New code 는 **Use the global setting** → Create project
4. Analysis method 는 **Locally** → Generate 로 token 을 만들고 보관

## 7-3. SonarQube — 분석 실행

**test 서버 (kevin)** — 팀 저장소가 `~/docker_project_team1` 에 있어야 합니다.

```bash
read -rs SONAR_TOKEN && export SONAR_TOKEN
```

```bash
docker run --rm -e SONAR_TOKEN -v ~/docker_project_team1:/usr/src:ro --mount type=bind,src=/etc/docker/certs.d/harbor.internal:8443,dst=/tmp/cacerts,readonly sonarsource/sonar-scanner-cli -Dsonar.host.url=https://192.168.0.215:9000 -Dsonar.projectKey=SceneSpot -Dsonar.sources=dev,infra,data
```

- `read -rs`: token 을 화면에 보이지 않게 변수에 넣음
- `-e SONAR_TOKEN`: 그 변수를 container 에 전달. 값이 명령에 남지 않음
- `-v ~/docker_project_team1:/usr/src:ro`: 저장소를 scanner 의 작업 폴더에 읽기 전용으로 연결
- `--mount …,dst=/tmp/cacerts`: SonarQube 의 https 인증서를 Harbor CA 가 서명했으므로 같은 CA 를 scanner 에 전달. 경로에 `:` 가 있어 `-v` 대신 `--mount`
- `-Dsonar.sources=dev,infra,data`: 검사할 폴더

```text
INFO  7 languages detected in 80 preprocessed files
INFO  EXECUTION SUCCESS
```

`EXECUTION SUCCESS` 가 나오면 끝입니다. 결과는 SonarQube → Projects → SceneSpot 에서 봅니다.

> 위 출력은 SonarQube 가 http 였을 때의 첫 실행 결과입니다. https 로 바뀐 뒤 주소와 `--mount` 를 더했고, 이 연결 방식으로 분석되는 것을 확인했습니다.

## 7-4. SonarQube — 결과 읽기

![SonarQube Overview. Quality Gate Failed](img/07-sonarqube-gate-failed.jpg)

| 항목 | 값 (2026-12-09 두 번째 분석) |
|---|---|
| 검사한 양 | 2.4k lines, 80 files |
| Issues | 12건 (Security 4건 모두 Low, Reliability 8건 모두 Medium) |
| Quality Gate | Failed. 새 코드의 issue 5건, Coverage 0 % (당시 기본 Gate) |

- Failed 는 분석이 실패했다는 뜻이 아닙니다. 분석은 끝났고, 코드가 기준을 만족하지 못했다는 판정입니다.

**issue 예시: root 로 실행되는 Dockerfile**

![frontend Dockerfile 의 S6471 issue](img/07-sonarqube-root-issue.jpg)

| 항목 | 내용 |
|---|---|
| 규칙 | `docker:S6471`. container 를 root 로 실행하지 않는다 |
| 걸린 곳 | `dev/frontend/Dockerfile` 3번째 줄, `dev/valkey/Dockerfile` 4번째 줄 |
| 위험한 이유 | container 안이 침해되면 공격자가 root 권한을 갖고 시작한다 |
| 고치는 방법 | Dockerfile 에 root 가 아닌 `USER` 를 넣거나, non-root image 를 쓴다 |
| 지금 | 두 image 모두 root 가 아닌 사용자로 실행 (7-6 표의 4번, 5번) |

## 7-5. SonarQube — Quality Gate 만들기

SonarQube → **Quality Gates** → Create → 이름 `SceneSpot`. 조건은 7-1 의 A 와 같습니다.

1. Coverage 조건을 지운다
2. **Set as Default** 를 누른다. 새로 만드는 프로젝트에도 저절로 적용된다

- be-user 는 기본 Gate 에서 Coverage 0 % 로 실패했고, 이 Gate 로 바꾼 뒤 통과했습니다.

## 7-6. Trivy / Harbor scan — image 검사

### Trivy 로 검사

**test 서버 (kevin)**

```bash
docker pull harbor.internal:8443/p4/be-user:v0.4.7
```

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v ~/trivy-cache:/root/.cache aquasec/trivy image -q --exit-code 1 --severity HIGH,CRITICAL harbor.internal:8443/p4/be-user:v0.4.7; echo "exit $?"
```

- `-v /var/run/docker.sock:…`: Trivy 가 이 서버의 docker 에 있는 image 를 읽게 함
- `-v ~/trivy-cache:/root/.cache`: 취약점 DB 를 보관해 다음 검사 때 다시 받지 않음
- `--severity HIGH,CRITICAL`: High, Critical 만 봄. secret 검사에도 적용
- `--exit-code 1`: 하나라도 있으면 종료 코드 1

`exit 0` = 통과, `exit 1` = 걸린 것이 있음. `Total:` 줄 없이 오류만 나왔으면 판정이 아니라 실행 오류이므로 다시 실행합니다.

| Status | 뜻 | 할 일 |
|---|---|---|
| `fixed` | 고친 버전이 있음 | 버전을 올린다 (아래 「고치는 방법」) |
| `affected`, `fix_deferred` | 고친 버전이 아직 없음 | 예외를 검토한다 (7-1) |

### SBOM 남기기

SBOM (Software Bill of Materials) 은 image 안의 구성 요소 목록입니다. 새 CVE 가 공개됐을 때 어느 image 에 그 라이브러리가 있는지 찾는 데 씁니다. 판정은 하지 않습니다.

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v ~/trivy-cache:/root/.cache aquasec/trivy image -q --format cyclonedx harbor.internal:8443/p4/be-user:v0.4.7 > sbom-be-user.cdx.json
```

```bash
grep -o '"bomFormat": *"CycloneDX"' sbom-be-user.cdx.json
```

`CycloneDX` 가 한 줄 나오면 끝입니다.

### 고치는 방법

Dockerfile 에 한 줄을 넣어 이미 설치된 패키지를 새 버전으로 올립니다.

```dockerfile
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
```

- `apt-get update` 는 목록만 받고, `apt-get upgrade` 가 실제로 올립니다. alpine 은 `apk upgrade --no-cache`.
- Go 로 만든 실행 파일 안의 라이브러리는 이 방법으로 고쳐지지 않습니다. 새 버전의 image 를 쓰거나 실행 파일을 다시 build 해야 합니다 (아래 monstache 예).

### Harbor scan

| 검사 | 하는 때 |
|---|---|
| Scan on push | image 를 push 할 때마다 자동 |
| Scheduled scan | 저장된 image 전체를 매일 09:00 에 다시 검사 |

- 결과는 기록만 하며 배포를 막지 않습니다.
- 결과는 Harbor → p4 → 저장소 → tag 의 「취약점」 열에서 봅니다. 바로 검사하려면 tag 를 선택하고 **취약점 스캔** 을 누릅니다.

![Harbor 의 mariadb 검사 결과](img/07-harbor-scan.jpg)

| 전체 | Critical | High | Medium | Low | Unknown | 고친 버전이 있는 것 |
|---|---|---|---|---|---|---|
| 159 | 1 | 25 | 121 | 11 | 1 | 90 |

(2026-12-09 `p4/base/mariadb:11.4`)

![취약점 목록](img/07-trivy-cve-list.jpg)

읽는 순서

1. 심각도: Critical, High 부터 본다
2. 패키지와 현재 버전: 어느 라이브러리인지. 이 image 는 Critical, High 26건이 모두 `stdlib v1.24.6` (Go 표준 라이브러리) 하나에서 나왔다
3. 수정된 버전: 있으면 버전을 올려 고칠 수 있다

### Docker Swarm 의 image 23종 판정

Docker Swarm 에서 쓰는 image 의 `-sec` tag (보안 조치를 한 image) 를 7-1 의 B, C 로 판정했습니다 (2026-12-16 검사 기준).

| 번호 | image | tag | base OS | Critical | High | 취약점 판정 (B) | 실행 사용자 | 실행 권한 판정 (C) |
|---|---|---|---|---|---|---|---|---|
| 1 | kafka | `b6dc212-sec` | alpine 3.24.2 | 0 | 0 | 통과 | root 아님 | 통과 |
| 2 | kafka-connect | `383e07c-sec` | alpine 3.24.2 | 0 | 0 | 통과 | root 아님 | 통과 |
| 3 | haproxy | `v2.0.0-sec` | alpine 3.25.0 | 0 | 0 | 통과 | root 아님 | 통과 |
| 4 | valkey | `v0.1.0-sec` | alpine 3.24.4 | 0 | 0 | 통과 | root 아님 | 통과 |
| 5 | frontend-swarm | `v0.3.13-sec` | alpine 3.24.4 | 0 | 0 | 통과 | root 아님 | 통과 |
| 6 | grafana | `12.2.0-sec` | alpine 3.22.1 | 6 | 72 | 실패 | root 아님 | 통과 |
| 7 | docker-events | `29.10.2-sec` | alpine | 0 | 0 | 통과 | root | 예외 |
| 8 | alloy | `v1.10.0-sec` | ubuntu 24.04 | 2 | 75 | 실패 | root | 예외 |
| 9 | monstache | `b6dc212-sec` | alpine 3.21.3 | 1 | 41 | 실패 | root 아님 | 통과 |
| 10 | mongo | `b6dc212-sec` | ubuntu 24.04 | 1 | 29 | 실패 | root 아님 | 통과 |
| 11 | mariadb | `11.4.14-sec` | ubuntu 24.04 | 0 | 0 | 통과 | root 아님 | 통과 |
| 12 | cadvisor | `v0.60.6-sec` | alpine 3.23.6 | 0 | 13 | 예외 승인 | root | 예외 |
| 13 | elasticsearch | `9b7546c-sec` | ubuntu 24.04 | 0 | 6 | 예외 승인 | root 아님 | 통과 |
| 14 | be-user | `v0.4.7-sec` | debian 13.8 | 0 | 48 | 예외 승인 | root 아님 | 통과 |
| 15 | be-search | `v0.4.2-sec` | debian 13.8 | 0 | 48 | 예외 승인 | root 아님 | 통과 |
| 16 | be-content | `v0.5.1-sec` | debian 13.8 | 0 | 48 | 예외 승인 | root 아님 | 통과 |
| 17 | prometheus | `v3.17.0-sec` | busybox | 0 | 0 | 통과 | root 아님 | 통과 |
| 18 | loki | `3.7.11-sec` | distroless(debian) | 0 | 0 | 통과 | root 아님 | 통과 |
| 19 | tempo | `2.10.11-sec` | distroless(debian) | 0 | 2 | 예외 승인 | root 아님 | 통과 |
| 20 | json-exporter | `v0.8.0-sec` | busybox | 0 | 0 | 통과 | root 아님 | 통과 |
| 21 | sql_exporter | `0.24.14-sec` | - | 0 | 0 | 통과 | root 아님 | 통과 |
| 22 | portainer-ce | `2.45.5-sec` | - | 0 | 7 | 예외 승인 | root | 예외 |
| 23 | portainer-agent | `2.45.5-sec` | - | 0 | 7 | 예외 승인 | root | 예외 |

- 취약점 판정: 통과 11, 예외 승인 8, 실패 4. secret 은 23종 모두 0건.
- 건수는 걸린 파일이나 패키지마다 하나씩 센 값입니다. 예: elasticsearch 의 6건은 CVE 2종이고, 같은 라이브러리 (guava) 가 5곳에 들어 있어 5건으로 나옵니다.
- 취약점 DB 는 매일 바뀝니다. 2026-12-17 09:00 검사부터는 새로 공개된 CVE 가 더해져 Harbor 화면의 건수가 이 표보다 많고, 통과인 kafka, kafka-connect, loki, prometheus, sql_exporter 에도 High 가 생겼습니다. image 가 바뀐 것이 아니며, 이 판정에는 넣지 않았습니다.

예외 승인 8종의 이유

| image | 이유 |
|---|---|
| be-user, be-search, be-content | debian 13.8 의 OS 패키지에 고친 버전이 없음. Python 라이브러리는 0건 |
| elasticsearch | 8.19 의 최신 버전이라 올릴 버전이 없음 |
| cadvisor | 새 버전 0.61.1 로 올려도 High 가 남음 |
| tempo | 고친 버전의 라이브러리를 넣은 release 가 아직 없음 |
| portainer-ce, portainer-agent | 최신 버전. 시연용 |

### 실패 4종 — 새 image 로 다시 검사

새 image 를 만들어 test 서버에서 다시 검사했습니다. Harbor push 와 배포는 하지 않았으므로 Docker Swarm 은 기존 tag 를 쓰고, 위 판정은 실패 그대로입니다.

| image | 원인 | 한 일 | 기존 image (Critical / High) | 새 image (Critical / High) |
|---|---|---|---|---|
| mongo | `gosu`, js-yaml 3.13.1, MongoDB database tools 의 Go 라이브러리 | `gosu` 삭제, js-yaml 3.15.2 로 교체 | 1 / 29 | 0 / 1 |
| monstache | 실행 파일 안의 Go 라이브러리 | 같은 소스 6.7.22 를 Go 1.27.5 와 새 라이브러리로 다시 build | 1 / 41 | 0 / 0 |
| alloy | 실행 파일 안의 Go 라이브러리 | v1.10.0 → v1.23.0 | 2 / 75 | 0 / 0 |
| grafana | 실행 파일 안의 Go 라이브러리 | 12.2.0 → 12.4.17 | 6 / 72 | 0 / 3 |

- 새 image 의 건수는 2026-12-16 까지 공개된 CVE 를 종류별로 한 번만 센 값입니다. mongo 의 1건은 database tools 의 파일 8개에 똑같이 들어 있습니다.
- 2026-12-17 에 새로 공개된 High 는 따로 mongo 7, monstache 0, alloy 4, grafana 7건이 있습니다.
- secret 은 4종 모두 0건입니다. 실행 파일 안은 Trivy 가 secret 을 검사하지 않습니다.

새 image 에 남은 High 4건은 예외로 승인했습니다.

| image | CVE | 이유 |
|---|---|---|
| mongo | CVE-2026-78661 | 최신 database tools 100.20.1 에도 고친 버전이 없음. 백업에 쓰는 도구라 삭제하지 않음 |
| grafana | CVE-2026-21728, CVE-2026-28377 | Tempo 서버의 취약점. grafana 는 Tempo 의 데이터 형식과 질의문 코드만 가져다 씀 |
| grafana | CVE-2026-137181 | 실험 기능 (zanzana) 에서만 쓰는 라이브러리. 기본값이 꺼짐이고 켜는 설정이 없음 |

| image | 확인한 것 | ※ 확인 못 한 것 |
|---|---|---|
| mongo | 빈 DB 로 켜고 접속, 버전 8.0.38 | replica set 과 keyfile, 실제 데이터, 백업 스크립트 |
| monstache | 버전 출력 6.7.22 | MongoDB 에서 Elasticsearch 로 옮기는 동작 |
| alloy | 설정 파일 3개의 `validate` 통과 | 실제 지표와 로그 수집 |
| grafana | 빈 데이터로 켜고 `/api/health` 의 database ok | 기존 대시보드와 알림 |

**실행 파일을 다시 build 하는 예 (monstache)** — 앞 단계에서 새 Go 와 라이브러리로 실행 파일을 만들고, 뒤 단계에서 기존 image 의 실행 파일만 바꿉니다.

```dockerfile
FROM golang:1.27.5-alpine AS build
ADD --checksum=sha256:c911115d4e44fef8272b5b70aec59fd25d46fd613175f3ffdece8a48b58980fe https://github.com/rwynn/monstache/archive/refs/tags/v6.7.22.tar.gz /m.tgz
RUN tar -xzf /m.tgz
WORKDIR /go/monstache-6.7.22
RUN go get golang.org/x/crypto@v0.62.0 golang.org/x/text@v0.45.0 github.com/klauspost/compress@v1.20.2
RUN CGO_ENABLED=0 go build -ldflags="-s -w" -o /monstache
FROM harbor.internal:8443/p4/monstache:b6dc212-sec
COPY --from=build /monstache /bin/monstache
```

**고친 예시 (배포까지 끝난 것)**

| image | 조치 전 | 한 일 | 조치 뒤 |
|---|---|---|---|
| mariadb | Critical 1, High 25 (`gosu`) | 쓰지 않는 `gosu` 삭제. 버전은 11.4 유지, 복제 정상 확인 | 0, 0 |
| prometheus | Critical 2, High 54 | v3.5.0 → v3.17.0 | 0, 0 |
| loki | Critical 2, High 55 | 3.5.0 → 3.7.11 | 0, 0 |
| docker-events | Critical 4, High 114 | 27 → 29.10.2, 쓰지 않는 plugin 삭제 | 0, 0 |
| json-exporter | Critical 0, High 16 | 최신 Go 와 라이브러리로 다시 build | 0, 0 |

## 7-7. 실행 권한 — no-new-privileges

`docker stack deploy` 는 stack 파일의 `security_opt` 를 무시합니다. 그래서 service 마다 설정하지 않고 **노드 5대 모두** `/etc/docker/daemon.json` 에 넣습니다.

```json
{
  "no-new-privileges": true
}
```

- 이미 있는 `daemon.json` 은 덮어쓰지 말고 이 줄만 더합니다.
- docker 를 다시 시작해야 적용되고 그 노드의 container 가 다시 시작되므로 한 대씩 합니다.

**확인 — 노드마다 (kevin)**

```bash
for c in $(docker ps -q); do p=$(docker inspect -f '{{.State.Pid}}' $c); echo "$(docker inspect -f '{{.Name}} privileged={{.HostConfig.Privileged}}' $c) uid=$(awk '/^Uid/{print $2}' /proc/$p/status) nnp=$(awk '/^NoNewPrivs/{print $2}' /proc/$p/status)"; done
```

```text
/edge_haproxy.1 privileged=false uid=99 nnp=1
/mon-agent_cadvisor privileged=false uid=0 nnp=1
/mon-agent_alloy privileged=false uid=0 nnp=1
/mon-agent_docker-events privileged=false uid=0 nnp=1
/portainer_agent privileged=false uid=0 nnp=1
/portainer_portainer.1 privileged=false uid=0 nnp=1
```

(manager, 2026-12-17. 이름 뒤의 ID 는 생략)

- 정상이면 모든 줄이 `privileged=false`, `nnp=1`. `uid` 는 0 이 아니어야 하며, 0 은 아래 예외 5종만 나옵니다.
- `docker service inspect` 로는 확인하지 않습니다. 노드의 설정으로 켰기 때문에 service 의 설정에는 나타나지 않고, 실행 중인 process 의 값을 직접 읽어야 합니다.
- 결과: 23종 모두 `NoNewPrivs` 1, `privileged` false. root 가 아닌 사용자로 실행되는 것은 18종입니다. portainer-agent 는 manager 의 1개에서 확인했습니다.

| root 로 실행되는 image (예외) | root 가 필요한 이유 |
|---|---|
| docker-events, portainer-ce, portainer-agent | `docker.sock` 을 읽는다 |
| alloy, cadvisor | 노드의 로그와 사용량을 수집한다 |

## 7-8. 자주 나는 오류

| 증상 | 원인 | 해결 |
|---|---|---|
| SonarQube `HTTP 401 Unauthorized` | token 이 비어 있거나 틀림 | 7-3 의 `read` 부터 다시 |
| Quality Gate 가 Coverage 0 % 로 실패 | 기본 Gate 가 적용됨 | 7-5 의 Gate 를 Default 로 지정 |
| `apt-get upgrade` 를 했는데 CVE 가 남음 | Go 실행 파일 안의 라이브러리이거나 고친 버전이 없음 | Status 열을 보고 7-6 의 표대로 나눔 |
| stack 파일의 `security_opt` 가 적용되지 않음 | `docker stack deploy` 가 무시함 | 7-7 대로 노드에 설정 |

현재 (2026-12-17): 실패 4종 (grafana, alloy, monstache, mongo) 은 새 image 를 test 서버에서만 확인했고, Docker Swarm 은 기존 `-sec` tag 를 씁니다.
