# infra/swarm — 스웜 앱·모니터링 스택과 운영 스크립트 (인프라: 나라)

DB 스택·데이터 파이프라인은 `data/swarm/` (DB 담당). 여기는 앱·모니터링·백업·수집 타이머.
비밀번호는 전부 스웜 secret 이라 이 폴더에 값이 없음.

## 스택 (매니저에서 배포, 파일은 매니저 /home/kevin/stack/ 에 같은 내용)
| 파일 | 스택 이름 | 내용 |
|---|---|---|
| app-stack.yml | app | valkey, be-user·be-content·be-search(각 2), front(2). 배포 전 `__KAKAO_JS_KEY__` 를 실제 키로 바꿈 |
| monitoring/monitoring-stack.yml | mon-agent | 노드 수집기 alloy·cadvisor·docker-events (global, 호스트 망, mon 제외). 설정: config.alloy → swarm config |
| monitoring/central-stack.yml | monitoring | mon 고정 Prometheus·Grafana·Loki·Tempo + mon 수집기. 설정은 mon /home/kevin/monitoring/ 을 bind |
| monitoring/config.swarm.alloy | (mon 에 둠) | mon 수집기 설정 = config.alloy + Harbor 응답 확인 |

배포: `docker stack deploy -c <파일> <스택이름> --with-registry-auth`
mon 설정 파일을 고친 뒤: `docker service update --force monitoring_<서비스>`

## 스크립트 (매니저 /home/kevin/scenespot/bin/)
- 50-stack-up.sh: db → data-app → app 순서로 올리고 단계별 준비 확인
- 51-stack-down.sh: app → data-app → db 순서로 내리고 노드별 컨테이너가 0 이 될 때까지 대기 (데이터는 /DATA 에 남음)
- 52-data-snapshot.sh: MariaDB·Mongo·ES 개수 스냅숏 (내리기 전·후 diff 로 데이터 유지 확인)

## 타이머 (systemd)
| 노드 | 파일 | 시각 | 내용 |
|---|---|---|---|
| 매니저 | systemd/manager/scenespot-daily-ott.* | 매일 04:00 KST | data/swarm/job-collector.yml → 30초 → job-refiner.yml |
| worker2 | systemd/worker2/scenespot-backup-db.* | 매일 03:00 KST | MariaDB 전체(slave) + Mongo scenespot_raw(secondary) → /NFSBACKUP, 14일 |
| worker1 | systemd/worker1/scenespot-backup-binlog.* | 매시 15분 | MariaDB binlog(master) → /NFSBACKUP/mariadb/binlog, 7일 |

결과는 각 노드 /var/lib/scenespot-backup/*.prom → 노드 alloy 가 읽어 Prometheus 로 보냄

## 쓰는 secret (이름만)
valkey_password_v1, mariadb_password_v1, jwt_secret_v1, mongo_uri_v2, elastic_password_v1,
grafana_admin_pw_v1, slack_webhook_v1, tmdb_api_key_v1(DB 담당 job)
백업 계정 비밀번호는 노드의 /etc/scenespot-backup/ (root 600) 에만 있음
