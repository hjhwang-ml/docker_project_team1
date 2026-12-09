# SceneSpot — 부트캠프 P4 1팀 도커 프로젝트

드라마·영화 속 촬영 장소를 지도에서 찾아보고, 직접 가서 장면을 재현해 보는 웹 서비스입니다.
이전에 만든 OTT 서비스를 바탕으로 기능을 넓히고, 전체를 도커 컨테이너로 옮겨 **도커 컴포즈(단일 호스트)** 와 **도커 스웜(다중 노드)** 두 방식으로 운영해 비교합니다.

## 저장소 구성

| 폴더 | 담당 | 넣을 것 |
|---|---|---|
| [`infra/`](infra/) | 인프라 | VM·네트워크·Swarm 오버레이, HAProxy, NAT, Harbor, 모니터링 설정과 스크립트 |
| [`dev/`](dev/) | 개발 | 프론트(Nginx)·백엔드(FastAPI 3개)·Valkey 소스, 앱 compose |
| [`data/`](data/) | 데이터 | 수집기, Kafka, 정제 스크립트, DB 설계, ES·sink·백업 |
| [`qa/`](qa/) | QA | 테스트 계획·시나리오, 부하·장애 테스트 스크립트와 결과 |
| [`security/`](security/) | 보안 | Trivy·SonarQube 결과, 방화벽·계정·비밀값 관리 규칙, 점검표 |
| [`workbook/`](workbook/) | 모두 | 처음부터 따라 하면 똑같이 구축되는 단계별 작업 문서 |

작업 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 보세요.

## 구성 요약

- **이미지 레지스트리**: Harbor `harbor.internal:8443` (Trivy 포함, 자체 CA 인증서)
- **배포 흐름**: 테스트 서버(컴포즈)에서 확인 → Harbor에 이미지 push → 스웜으로 배포
- **앱**: frontend(Nginx) · be-content · be-search · be-user(FastAPI) · Valkey(캐시)
- **데이터**: 수집 → Kafka → MongoDB → 정제 → MariaDB, MongoDB → Elasticsearch(Monstache)
- **버전**: Docker 29.10.1, Docker Compose v5.8.1, Harbor v2.15.5

## 서버 목록

| 호스트 PC | VM | 내부 IP | 브리지 IP | 용도 |
|---|---|---|---|---|
| pc1 | harbor | 192.168.56.50 | 192.168.0.215 | Harbor, SonarQube, 백업 |
| pc1 | swarm-manager | 192.168.56.10 | 192.168.0.210 | 스웜 매니저, HAProxy, NAT |
| pc1 | worker1 | 192.168.56.21 | 192.168.0.211 | 스웜 워커 |
| pc2 | worker2 | 192.168.57.22 | 192.168.0.212 | 스웜 워커 |
| pc2 | worker3 | 192.168.57.23 | 192.168.0.213 | 스웜 워커 |
| pc2 | mon | 192.168.57.30 | 192.168.0.219 | 모니터링 |
| pc3 | test | — | 192.168.0.217 | 컴포즈 단일 호스트 테스트 |

## 진행 상황

- [x] Harbor 구축 (v2.15.5, Trivy, `harbor.internal` 인증서, 방화벽) — [`infra/harbor/`](infra/harbor/), [워크북](workbook/01-harbor-server.md)
- [x] 테스트 서버 데이터 계층 기동 (MariaDB·MongoDB·Valkey·ES·Kafka)
- [x] 앱 v0.3.x: 프론트 + 백엔드 3개(API 17개) + Valkey — [`dev/`](dev/)
- [x] 스웜 초기화, overlay 네트워크 3개, worker1~3·mon 조인
- [x] 앱 compose 파일을 test 서버·스웜 공용으로 정리 — [워크북 03](workbook/03-test-server-swarm-parity.md)
- [ ] HAProxy, 모니터링, 스웜 배포
- [ ] 데이터 수집·적재 파이프라인
- [ ] 부하·장애 테스트, 보안 점검
