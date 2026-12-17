# workbook — 단계별 작업 문서

처음 보는 사람도 위에서부터 그대로 따라 하면 같은 결과가 나오도록 쓴 구축 순서입니다.
설정 파일과 스크립트 원본은 각 담당 폴더에 있고, 워크북은 그것을 **어떤 순서로, 어디서 실행하는지**를 적습니다.

| 번호 | 문서 | 담당 | 상태 |
|---|---|---|---|
| 01 | [Harbor 서버 구축](01-harbor-server.md) | 인프라 | 완료 |
| 02 | [Harbor 클라이언트 설정 (Windows·빌드 VM·노드)](02-harbor-client.md) | 모두 | 완료 |
| 03 | [test 서버를 스웜과 같은 모양으로 맞추기](03-test-server-swarm-parity.md) | 인프라·개발·데이터 | 작성 |
| 04 | 앱 빌드 → Harbor push → 테스트 배포 | 개발 | [dev/README.md](../dev/README.md#소스-수정-후-테스트-순서-test-서버) 참고 |
| 05 | [인프라: LAN·스웜·방화벽·NFS 백업·스택 배포 (2일차~12-17)](05-infra-swarm-backup.md) | 인프라 | 완료 |
| 06 | [QA: 자원 제한·부하 시험·오토스케일링](06-qa-resource-limit-autoscaling.md) | QA | 완료 |
| 07 | [보안: SonarQube·Trivy 검사](07-security-sonarqube-trivy.md) | 보안 | 완료 |
| 08 | [서버 구축: Harbor·Gitea·러너·test 서버·앱 컨테이너](08-server-build-harbor-gitea-test.md) | 개발 | 완료 |
| 09 | [데이터: MariaDB·Mongo·Kafka·ES·MaxScale 자동 승격](09-data-db.md) | 데이터 | 완료 |

새 문서는 `번호-주제.md`로 만들고 위 표에 한 줄 추가해 주세요. 쓰는 법은 [CONTRIBUTING.md](../CONTRIBUTING.md#4-워크북-쓰는-법)에 있습니다.
