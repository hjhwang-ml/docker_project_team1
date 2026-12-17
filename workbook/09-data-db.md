# SceneSpot_DB파트_워크북

> 작성: 정수호 · 2026-12-17 기준
대상: MariaDB · MongoDB · Kafka(+Connect) · Elasticsearch(+Monstache) · 수집기·정제기 · MaxScale 자동 승격
인프라 워크북(노드·망·방화벽·NFS·백업 서버)이 끝난 상태에서 그 위에 데이터 계층을 올리는 순서로 정리했습니다. 위에서부터 따라 치면 지금 구성이 만들어지도록 적었습니다.
인프라 워크북과 겹치는 부분(노드 라벨 문법, secret 만드는 법, 방화벽, 백업 서버, 50·51 스크립트)은 다시 설명하지 않고 가리키기만 합니다.
> 

---

## 0. 읽기 전에

### 0-1. 표기

- 명령 블록 위의 **[서버 이름]** 이 명령을 치는 서버입니다. 블록 첫 줄 `# 접속:` 은 그 서버에 들어가는 방법입니다.
- `<…>` 는 직접 바꿔 넣는 자리입니다.
- **(확인 필요)** 는 실행 전에 서버 쪽과 비교하세요.
- **(대체됨)** 은 나중에 다른 방식으로 바뀐 단계입니다. 지금 구성만 만들려면 건너뛰세요.
- 이 문서에서 **실서버에서 실제로 확인한 것**과 **설계값·추정**은 구분해서 적었습니다. “확인”이라고 적은 것만 명령 결과를 본 것입니다.

### 0-2. 비밀값 규칙 (꼭 지킬 것)

- 비밀번호·키·토큰은 **명령줄에 쓰지 않습니다.** `read -rs` → 표준입력 → `unset`, 또는 컨테이너 안에서 `$(cat /run/secrets/…)` 로 읽습니다.
- `maxscale.cnf` 에는 DB 계정 비밀번호가 들어 있어 **파일 그대로 공유하지 않고**, secret 으로 넣은 뒤 원본 파일은 `shred -u` 로 지웁니다.
- 임시로 쉬운 값을 쓴 계정(`bk`, `monitor`)은 발표 뒤 무작위 값으로 바꿉니다(14장).
- 이 문서에는 비밀번호·키 값이 하나도 없습니다.

### 0-3. 데이터 서비스 배치표 (스웜, 12-17 실측)

| 서비스 | 스택 | 노드 | 노드 라벨 | 데이터 폴더 | 이미지 태그 |
| --- | --- | --- | --- | --- | --- |
| mariadb-master | db | worker1 | db.mariadb=master | /DATA/mariadb | mariadb:11.4.14-sec → 이미지 e789f30-sec |
| mariadb-slave | db | worker2 | db.mariadb=slave | /DATA/mariadb | 같음 |
| mongo1 / 2 / 3 | db | worker1 / 2 / 3 | db.mongo=1 / 2 / 3 | /DATA/mongo | mongo:b6dc212-sec |
| kafka1 / 2 / 3 | db | worker1 / 2 / 3 | db.kafka=1 / 2 / 3 | /DATA/kafka | kafka:b6dc212-sec |
| elasticsearch | db | worker3 | db.es=1 | /DATA/es | elasticsearch:9b7546c-sec |
| kafka-connect | data-app | worker3 (role=data) | — | 없음 | kafka-connect:383e07c-sec |
| monstache | data-app | worker3 | — | 없음 | monstache:b6dc212-sec |
| maxscale proxy | maxscale | worker4 | `node.hostname == worker4` | 없음 | mariadb/maxscale:24.02 (Docker Hub) |
| collector / refiner | job-* (임시) | worker3 (`role == data` 제약) | — | 없음 | 12-17 서버 yml 확인: collector `383e07c`, refiner `1673f06` (타이머가 띄움) |
- 이미지는 모두 Harbor `harbor.internal:8443/p4/<이름>:<태그>` 입니다. 태그 끝 `-sec` 는 인프라 담당이 취약점 패치·non-root 를 얹은 것입니다(12-15).
- 노드·IP·망 이름은 인프라 워크북 0-3절을 보세요. 데이터 서비스는 **backend 망(internal)에만** 붙습니다(monitoring 망 금지). 예외는 수집기(frontend 에서 외부 API 호출)와 MaxScale(backend).

### 0-4. 전체 순서 한눈에

```
12-09~10  test 서버에서 먼저 만들고 검증: Kafka 토픽 → Connect → 수집기 → 정제기 → ES·Monstache
12-11     DB 5종 자체 이미지(설정 포함) → Gitea CI → Harbor
12-13     스웜 db 스택 → 복제·rs0·Kafka 3대·ES → test 데이터 이전 → data-app 스택 → 정제기 1회
12-14     자동 수집 타이머(04:00) 연동 → 모니터링 계정·정제 중복 정리
12-15~16  -sec 이미지 적용 → 전체 내리기·올리기 리허설 → 백업·복원 리허설
12-17     MaxScale 자동 승격 → 백엔드 접속 주소 변경 → 장애 시연·알림 확인
```

---

## 1. test 서버에서 먼저 만든 것 (12-09 ~ 12-10)

**왜:** 실서버(스웜)에 없는 것을 처음 만들 때는 한 대짜리 test 서버(compose)에서 먼저 돌려 보고 값을 정했습니다. test 에서는 broker 1대·replica 1이라 스웜(broker 3·RF 3)과 설정값이 다릅니다. 차이는 6장 표에 있습니다.

| 순서 | 한 일 | 결과 |
| --- | --- | --- |
| 1 | Kafka 토픽 8개 (`topics.sh`, 부록 A-1) | raw.* 7개 + scenespot.dlq |
| 2 | Kafka Connect 이미지 빌드 + 커넥터 자동 등록 (부록 A-2) | 커넥터 RUNNING |
| 3 | CSV 3종 수집 → Mongo 적재 | 15,034 / 13,761 / 201 건 |
| 4 | TMDB 수집 | search 3,273 · detail 2,943 · providers 2,943, 오류 0 |
| 5 | KMDb 수집 (하루 1,000건 한도 → 이틀) | 1,874건 |
| 6 | 정제기(refiner) 실행 → MariaDB 19개 테이블 + Mongo scenespot_search | 작품 2,542 · 장소 17,635 |
| 7 | Monstache → ES contents_v2 / locations_v2 | 2,542 / 17,635 |
| 8 | 매일 04:00 갱신 (cron, 나중에 스웜 systemd 타이머로 이전) | — |
- 정제기가 메모리 256m 에서 OOM(종료 코드 137)으로 죽어 limit 을 1g 로 올렸습니다(실측 최대 약 567MiB).
- test 의 04:00 cron 은 스웜 타이머를 켠 12-14 에 주석 처리했습니다(되돌리기: `crontab ~/crontab.bak.20261214`).

---

## 2. 자체 이미지와 CI (12-11)

**왜:** DB 5종 설정(cnf·초기화 스크립트)을 이미지 안에 넣어 두면 test·스웜이 **같은 이미지**를 쓰고, 비밀값만 환경변수·secret 으로 바뀝니다.

| 이미지 | 들어 있는 설정 | 비고 |
| --- | --- | --- |
| mariadb | scenespot.cnf (log_bin, ROW, 7일, sync_binlog=1, server_id=1, log_slave_updates), 스키마 initdb | slave 는 `--server-id=2` 로 덮어씀 |
| mongo | CMD `--replSet rs0 --keyFile`, init js | keyfile 은 secret 으로 마운트 |
| kafka | KRaft 기본값, start.sh + init-topics.sh | 노드 ID·voters 는 스택에서 덮어씀 |
| elasticsearch | 단일 노드 기본값, start.sh + init-indices.sh | `ELASTIC_PASSWORD_FILE` 읽음 |
| monstache | config.toml (부록 A-3) | 접속 정보는 환경변수 |
| kafka-connect | mongo-kafka-connect 3.1.3 + entrypoint.sh | 별도 Dockerfile (부록 A-2) |
| collector / refiner | 코드 | 태그 = 커밋 해시 7자리 |

**흐름:** 저장소 `data/<이름>/` 에 Dockerfile → Gitea push → Gitea Actions(runner `harbor-ci`) 가 Harbor `p4/<이름>:<커밋 해시 7자리>` 로 업로드 → 인프라 담당이 취약점 검사 후 `-sec` 태그를 붙임.

- CI 트리거는 `branches: ['**']` 로 모든 브랜치에서 돕니다(PR #1).
- Harbor 에는 사람이 직접 push 하지 않습니다. 12-11 에 누군가 같은 이름을 직접 올린 흔적이 있어 추적 대상이었습니다.

**[swarm-manager]** (현재 서비스가 실제로 쓰는 이미지 확인)

```bash
# 접속: ssh kevin@192.168.0.210
docker service ls --format '{{.Name}} {{.Image}}' | grep -E 'db_|data-app_|maxscale_' | sort   # 이미지 태그가 0-3 표와 같은지
```

---

## 3. secret 만들기 (12-13)

만드는 방법은 인프라 워크북 2-4절과 같습니다. 데이터 계층이 쓰는 secret 입니다.

| secret | 쓰는 곳 | 비고 |
| --- | --- | --- |
| mariadb_root_pw_v1 | mariadb-master·slave, 백업·복제 설정 | 데이터 담당이 생성 |
| mariadb_password_v1 | 앱 계정 `app` (백엔드·정제기) | 팀원 것을 재사용 |
| mongo_root_pw_v1 | mongo1~3 root | 데이터 담당 생성 |
| mongo_keyfile_v1 | mongo1~3 (rs0 내부 인증) | 3노드가 같은 파일을 써야 해서 secret |
| mongo_uri_v2 | be-content (읽기 전용 계정 `scenespot`) | 호스트 mongo1·2·3 |
| mongo_root_uri_v1 | kafka-connect·monstache·refiner | 비밀번호를 URL 인코딩한 URI, 호스트 3개 포함 |
| elastic_password_v1 | elasticsearch, monstache, be-search |  |
| tmdb_api_key_v1 | collector (providers 모드) | KMDb 키는 의도적으로 없음 |
| mariadb_bk_pw_v1 / mongo_bk_pw_v2 | 백업 계정 `bk` | 임시 쉬운 값 (14장 후속) |
| mariadb_monitor_pw_v1 / mongo_monitor_pw_v1 | 모니터링 계정 `monitor` | 임시 쉬운 값 |
| maxscale_cnf_v2 | maxscale (`/etc/maxscale.cnf`) | 12-17, 13장 |
- `docker secret ls` 로 이름·생성 시각만 볼 수 있고 값은 볼 수 없습니다. 바꿀 때는 `_v2` 처럼 새 이름으로 만들고 스택 파일의 이름만 고칩니다.
- Mongo 접속 URI 계정은 root 가 아니라 읽기 전용 `scenespot`(scenespot_raw·scenespot_search read) 입니다. root URI 는 쓰기가 필요한 Connect·Monstache·refiner 만 씁니다.

---

## 4. db 스택: MariaDB · Mongo · Kafka · ES (12-13)

### 4-1. 노드 라벨과 데이터 폴더

라벨은 인프라 워크북 5-1절의 `NODE_DB_LABELS` 로 이미 붙어 있습니다(`39-node-labels.sh`). 확인만 합니다.

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
docker node inspect --format '{{.Description.Hostname}} {{.Spec.Labels}}' $(docker node ls -q)   # worker1: db.mariadb=master,db.mongo=1,db.kafka=1 / worker2: …slave,2,2 / worker3: db.es=1,db.mongo=3,db.kafka=3
```

**왜 라벨로 고정하는가:** DB 데이터가 노드 디스크(`/DATA`)에 있어서 서비스가 다른 노드로 옮겨 가면 데이터가 없는 빈 DB 가 뜹니다. 그래서 `node.labels.db.*` 조건으로 같은 노드에만 배치합니다. 노드가 잠깐 죽었다 돌아오면 라벨이 남아 있어 그 노드에서 다시 뜨고, **서버가 완전히 고장 난 경우에만** 사람이 데이터를 복원하고 라벨을 옮깁니다.

데이터 폴더(노드마다, 인프라 담당이 사전 생성·소유자 설정):

| 컨테이너 경로 | 호스트 폴더 | 소유자 |
| --- | --- | --- |
| mariadb `/var/lib/mysql` | /DATA/mariadb | 999 |
| mongo `/data/db` | /DATA/mongo | 999 |
| kafka `KAFKA_LOG_DIRS` | /DATA/kafka | 1000:0 |
| es `/usr/share/elasticsearch/data` | /DATA/es | 1000:0 |
- **bind mount(type=bind)** 만 씁니다. named volume 은 백업 대상에서 빠집니다.

### 4-2. 스택 파일 (db-stack.yml) 핵심 발췌 (서버 원문 `~/stack/db-stack.yml` 과 12-17 대조 완료)

서버 파일은 `/home/kevin/stack/db-stack.yml` 입니다. 아래는 구조를 보이기 위한 발췌이고(logging·resources·healthcheck 등 생략), 전체는 서버 파일을 보세요. 파일 안에는 비밀번호가 없고 secret 이름만 있습니다.

```yaml
secrets:                                  # 모두 external (미리 만들어 둠)
mariadb_root_pw_v1:{external:true}
mariadb_password_v1:{external:true}
mongo_root_pw_v1:{external:true}
mongo_keyfile_v1:{external:true}
elastic_password_v1:{external:true}
networks:
backend:{external:true}             # frontend 에는 붙이지 않음

services:
mariadb-master:
image: harbor.internal:8443/p4/mariadb:11.4.14-sec
environment:
TZ: Asia/Seoul
MARIADB_ROOT_PASSWORD_FILE: /run/secrets/mariadb_root_pw_v1
MARIADB_PASSWORD_FILE: /run/secrets/mariadb_password_v1
secrets:[mariadb_root_pw_v1, mariadb_password_v1]
volumes:
-{type: bind,source: /DATA/mariadb,target: /var/lib/mysql}
networks:
backend:
aliases:[mariadb]              # MaxScale 서버 주소가 mariadb 라서 유지 (앱은 maxscale 을 봄)
stop_grace_period: 60s
deploy:
replicas:1
placement:
constraints:[node.labels.db.mariadb == master]
update_config:{order: stop-first}   # 같은 데이터 폴더를 두 컨테이너가 열지 않게
restart_policy:{condition: any,delay: 5s}
resources:{limits:{memory: 768m}}
mariadb-slave:
image: harbor.internal:8443/p4/mariadb:11.4.14-sec
command:["--server-id=2","--read-only=ON"]   # 이미지 기본 server_id=1 을 덮어씀. 13-7장: 자동 승격 뒤 재시작 문제의 원인
    # (volumes·secrets·deploy 는 master 와 같고 라벨만 db.mariadb == slave. backend 별칭 없음)
mongo1:                                 # mongo2·3 은 라벨 db.mongo = 2·3 만 다름 (healthcheck 는 mongo2·3 만 db.hello() 사용)
image: harbor.internal:8443/p4/mongo:b6dc212-sec
environment:
MONGO_INITDB_ROOT_USERNAME: root
MONGO_INITDB_ROOT_PASSWORD_FILE: /run/secrets/mongo_root_pw_v1
secrets:
- mongo_root_pw_v1
-{source: mongo_keyfile_v1,target: /etc/mongo/keyfile,uid:"999",gid:"999",mode:0400}
healthcheck:{disable:true}
deploy:
placement:
constraints:[node.labels.db.mongo == 1]
resources:{limits:{memory: 1g}}
kafka1:                                 # kafka2·3 는 NODE_ID 2·3, ADVERTISED kafka2·3, 라벨 db.kafka = 2·3
image: harbor.internal:8443/p4/kafka:b6dc212-sec
healthcheck:{disable:true}
environment:&kafka-common            # kafka2·3 는 <<: *kafka-common 으로 공통값을 받음
CLUSTER_ID:"by8mKs5F-…"            # 3대가 같은 값 — 바꾸지 말 것 (서버 파일 참고)
KAFKA_CONTROLLER_QUORUM_VOTERS:"1@kafka1:9093,2@kafka2:9093,3@kafka3:9093"
KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR:"3"
KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR:"3"
KAFKA_TRANSACTION_STATE_LOG_MIN_ISR:"2"
KAFKA_MIN_INSYNC_REPLICAS:"2"
SCENESPOT_TOPIC_RF:"3"
KAFKA_NODE_ID:"1"
KAFKA_ADVERTISED_LISTENERS:"PLAINTEXT://kafka1:9092"
deploy:
placement:
constraints:[node.labels.db.kafka == 1]
resources:{limits:{memory: 1g}}
elasticsearch:
image: harbor.internal:8443/p4/elasticsearch:9b7546c-sec
environment:
ELASTIC_PASSWORD_FILE: /run/secrets/elastic_password_v1
secrets:
-{source: elastic_password_v1,target: elastic_password_v1,uid:"1000",gid:"0",mode:0400}
    # healthcheck: secret 파일로 elastic 계정 인증 → 클러스터 green/yellow + 별칭 contents·locations 존재 확인
deploy:
placement:
constraints:[node.labels.db.es == 1]
resources:{limits:{memory: 2g}}
```

- 서버 파일 맨 아래에 “배포 후 할 일” 주석 7단계(서비스 1/1 확인, /DATA 소유자, rs0 확인, MariaDB 복제 연결, 토픽 RF 3, ES 별칭, 백업)가 있습니다. 이 워크북 5·6·7·8·15장이 그 순서를 풀어 쓴 것입니다.
- 이미지 태그는 mariadb 가 `11.4.14-sec`, 나머지는 커밋 해시 형식(`b6dc212-sec`, `9b7546c-sec`)입니다. 위 서버·배치 표의 `e789f30` 은 이미지 빌드 쪽 해시이고, 스택 파일에는 `11.4.14-sec` 로 적혀 있습니다.

**겪은 문제 (같은 방식으로 다시 하면 또 걸림):**

- **스웜은 healthy 가 되기 전의 서비스 이름을 DNS 에 등록하지 않습니다.** mongo1 의 healthcheck 가 `rs.initiate` 를 하는 구조, Kafka 의 healthcheck 는 서로 이름을 못 찾아 교착(deadlock)이 났습니다. → Kafka healthcheck 를 끄고, mongo1 은 `docker service update --no-healthcheck db_mongo1` 후 수동 초기화했습니다.
- **`docker stack deploy --with-registry-auth` 는 매번 모든 서비스를 재시작(Updating)시킵니다.** 복제 연결 같은 수동 작업을 한 뒤에는 되도록 쓰지 않습니다. 이미지 하나만 바꿀 때는 `docker service update --image` 를 쓰되 **스택 파일에도 반영**합니다(안 하면 다음 deploy 때 옛 태그로 롤백).

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack                                         # 스택 폴더
cp db-stack.yml db-stack.yml.bak-$(date +%m%d-%H%M)          # 고치기 전 사본
docker stack deploy -c db-stack.yml db --with-registry-auth --detach=false   # 처음 한 번 (이후엔 50 스크립트)
docker stack services db                                     # 9개 서비스 1/1
```

### 4-3. worker3 오버레이 문제 (12-13, 참고)

worker3 의 backend 망이 다른 노드와 이어지지 않아 kafka3·mongo3 가 반복 재시작했습니다. 원인은 worker3 의 방화벽(UDP 7946·4789 허용 누락)이었고, 인프라 담당이 worker3 를 스웜에 다시 넣으면서(인프라 워크북 6-1절, `--advertise-addr` `--listen-addr` `--data-path-addr` 명시) 풀렸습니다.

**[worker3]** (이름 풀림 확인)

```bash
# 접속: ssh kevin@192.168.0.213
docker exec $(docker ps -q -f name=db_elasticsearch) getent hosts mariadb-master kafka1   # 두 이름 모두 IP 가 나와야 함
```

---

## 5. MariaDB master → slave 복제 연결 (12-13)

**왜 수동인가:** 이미지에는 복제 설정이 없고, **데이터를 먼저 옮긴 뒤**(10장) master 의 binlog 위치에서부터 slave 를 붙입니다. 계정 `repl` 은 이때 만듭니다.

**[worker1]**

```bash
# 접속: ssh kevin@192.168.0.211
docker exec -it $(docker ps -q -f name=db_mariadb-master) bash     # master 컨테이너 안으로
export MYSQL_PWD="$(cat /run/secrets/mariadb_root_pw_v1)"           # 비밀번호를 환경변수로 (명령줄에 안 보임)
mariadb -uroot -e "SHOW MASTER STATUS\G"                            # File / Position 확인 (여기서는 mysql-bin.000002 / 996)
# repl 계정 생성 (비밀번호는 직접 입력: 화면 기록에 남기지 않기 위해 값은 이 문서에 쓰지 않음)
mariadb -uroot -e "CREATE USER 'repl'@'%' IDENTIFIED BY '<값>'; GRANT REPLICATION SLAVE ON *.* TO 'repl'@'%';"   # 서버 확인(12-17): repl 권한은 REPLICATION SLAVE 하나뿐
exit
```

**[worker2]**

```bash
# 접속: ssh kevin@192.168.0.212
docker exec -it $(docker ps -q -f name=db_mariadb-slave) bash       # slave 컨테이너 안으로
export MYSQL_PWD="$(cat /run/secrets/mariadb_root_pw_v1)"
mariadb -uroot -e "CHANGE MASTER TO MASTER_HOST='mariadb-master', MASTER_USER='repl', MASTER_PASSWORD='<값>', MASTER_LOG_FILE='mysql-bin.000002', MASTER_LOG_POS=996; START SLAVE;"   # 값은 직접 입력
mariadb -uroot -e "SHOW SLAVE STATUS\G" | grep -E 'Running|Behind|Last_Error|Using_Gtid'   # Yes / Yes / 0 / (비어 있음)
exit
```

- 시험: master 에서 시험 DB 를 만들고 지우면 slave 에 그대로 반영됩니다. 앱 계정(`app`)으로 slave 에 쓰기를 시도하면 `--read-only` 로 거절됩니다(확인).
- 처음에는 파일·위치 방식(`Using_Gtid: No`)이었고, MaxScale 도입 때 **GTID 방식(`slave_pos`)** 으로 바꿨습니다(13-2절).

---

## 6. MongoDB 레플리카셋 rs0 (12-13)

3대(worker1~3)에 같은 keyfile 로 올린 뒤, 한 대에서만 초기화하고 나머지를 추가합니다.

**[worker1]**

```bash
# 접속: ssh kevin@192.168.0.211
docker exec -it $(docker ps -q -f name=db_mongo1) bash                              # mongo1 컨테이너 안으로
mongosh --quiet -u root -p "$(cat /run/secrets/mongo_root_pw_v1)" --authenticationDatabase admin   # 접속 (아직 rs 없음이면 localhost 예외 허용 여부 확인)
```

mongosh 안에서:

```jsx
rs.initiate({ _id: "rs0", members: [{ _id: 0, host: "mongo1:27017" }] })   // 1대로 시작
rs.add("mongo2:27017")                                                      // 12-13 저녁 2멤버
rs.add("mongo3:27017")                                                      // worker3 네트워크가 풀린 뒤 추가
rs.status().members.forEach(m => print(m.name, m.stateStr))                 // PRIMARY 1 + SECONDARY 2
```

- 이전에는 이미지 HEALTHCHECK 가 `rs.initiate` 를 하는 구조여서 3대를 동시에 띄우면 각자 따로 rs0 를 만들 위험이 있었고, 스웜에서는 교착이 났습니다(4-2절). 지금은 **한 대에서만 수동**입니다.
- 데이터 초기화(컬렉션·인덱스)는 `mongodb_init.js` (부록 A-4). 접속은 `mongosh "mongodb://<계정>@mongo1:27017,mongo2:27017,mongo3:27017/?replicaSet=rs0" mongodb_init.js` 형식.
- 계정 (수동 생성, 자동화는 남은 일):

| 계정 | DB | 권한 | 쓰는 곳 |
| --- | --- | --- | --- |
| root | admin | root | Connect·Monstache·refiner (URI secret) |
| scenespot | admin 인증 | scenespot_raw·scenespot_search 읽기 | 백엔드 (be-content) |
| bk | admin | backup 역할 | 백업 (secondary 에서 mongodump) |
| monitor | admin | clusterMonitor + local 읽기 | db-monitor 의 Mongo exporter |

---

## 7. Kafka 3대와 토픽 (12-13)

### 7-1. 설정값 (스웜 / test)

| 설정 | 스웜 | test 서버 | 이유 |
| --- | --- | --- | --- |
| broker | 3 (KRaft, ZooKeeper 없음) | 1 |  |
| partitions | 3 | 3 | broker 3대에 leader 를 1개씩, Connect task 3개와 1:1 |
| replication.factor | 3 | 1 | 1대가 죽어도 데이터 유지 |
| min.insync.replicas | 2 | 1 | broker 1대에서 2를 쓰면 `acks=all` 쓰기 전부 실패 |
| retention | 7일 (데이터 토픽) · 30일 (DLQ) | 같음 | Kafka 는 통로, 원본 보관은 Mongo |

### 7-2. 토픽 만들기

스택의 init 스크립트(`init-topics.sh`)가 재시도하며 만들고, 수동으로 만들 때는 `topics.sh` (부록 A-1).

**[worker1]** (kafka 컨테이너가 있는 노드)

```bash
# 접속: ssh kevin@192.168.0.211
cd ~/<topics.sh 를 둔 폴더>                                    # worker1 에는 topics.sh 사본이 없음(12-17 find 결과) → 저장소 kafka/topics.sh 를 가져다 둠
bash topics.sh                                                 # 스웜 기본값 RF=3, min ISR=2. 이미 있으면 건너뜀
docker exec $(docker ps -q -f name=db_kafka1) /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list   # 토픽 8개
docker exec $(docker ps -q -f name=db_kafka1) /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe --topic raw.csv.kcisa   # ISR 1,2,3
```

결과(12-13 확인): 토픽 8개(raw.* 7 + scenespot.dlq), RF 3, min ISR 2, ISR 1·2·3. 3노드 설정은 test 서버 임시 컨테이너로 사전 검증했습니다(쿼럼 구성, 1대를 멈춘 뒤에도 쓰기 성공).

### 7-3. 토픽 ↔︎ 컬렉션

| 토픽 | Mongo 컬렉션 | 메시지 key | 주기 |
| --- | --- | --- | --- |
| raw.csv.kcisa / kofa / poi | raw_kcisa / raw_kofa / raw_poi | `kcisa:{연번}` 등 | CSV 갱신 때 수동 |
| raw.tmdb.search / detail | raw_tmdb_search / raw_tmdb_detail | `tmdb:{movie\|tv}:{id}` | 전체 수집 때 |
| raw.tmdb.providers | raw_tmdb_providers | `tmdb_prov:{movie\|tv}:{id}` | **매일 04:00** |
| raw.kmdb | raw_kmdb | `kmdb:{작품코드}` | 하루 1,000건 한도 |
| scenespot.dlq | — | — | 실패 메시지 |

규칙: 토픽 1개 = 컬렉션 1개. 같은 key 는 항상 같은 partition 이라 순서가 지켜지고, 같은 `_id` 를 다시 보내면 **나중 것이 덮어씁니다**(upsert). 그래서 providers 는 매일 메시지가 늘어도 Mongo 문서 수(2,943)는 그대로입니다.

---

## 8. Elasticsearch 인덱스·별칭 (12-10 / 12-13)

**왜 인덱스 이름이 `_v2` 인가:** 백엔드는 별칭 `contents` / `locations` 로만 읽습니다. 재색인할 때는 새 인덱스를 만들고 **별칭만 옮깁니다**(무중단).

- 인덱스: `contents_v2`, `locations_v2` (shard 1, replica 0, 단일 노드). 매핑은 `data/schema/es/*.json` (부록 A-5 에 contents_v2).
- 분석기: ES 내장 `ko_bigram`(cjk_bigram) + 띄어쓰기를 무시하는 `ko_compact`(2~3 ngram). **nori 플러그인은 쓰지 않았습니다.**
- 한계: 오타 보정(fuzzy)·popularity 가중치는 아직 없음(be-search 수정 필요).
- 인덱스·별칭은 이미지의 `init-indices.sh` 가 ES 기동 때 만듭니다.

**[worker3]**

```bash
# 접속: ssh kevin@192.168.0.213
CID=$(docker ps -q -f name=db_elasticsearch)
docker exec $CID sh -c 'curl -s -u elastic:"$(cat /run/secrets/elastic_password_v1)" localhost:9200/_cluster/health?pretty'   # green (단일 노드)
docker exec $CID sh -c 'curl -s -u elastic:"$(cat /run/secrets/elastic_password_v1)" localhost:9200/_cat/aliases?v'          # contents·locations 별칭
docker exec $CID sh -c 'U="-u elastic:$(cat /run/secrets/elastic_password_v1)"; curl -s $U -XPOST localhost:9200/locations_v2/_refresh >/dev/null; curl -s $U localhost:9200/locations_v2/_count'   # _cat 숫자는 새로고침 지연 → _refresh 후 _count 로
```

---

## 9. data-app 스택: Kafka Connect · Monstache (12-13)

### 9-1. 동작

```
수집기(producer) → Kafka 토픽 7개 → Connect(MongoSinkConnector, tasks 3) → Mongo scenespot_raw
정제기 → MariaDB + Mongo scenespot_search → Monstache(변경 스트림) → ES contents_v2 / locations_v2
```

- Connect 는 컨테이너가 뜰 때 `entrypoint.sh` 가 REST 가 열리면 커넥터를 **PUT 으로 등록**(있으면 갱신)합니다. 설정을 바꾸려면 재시작만 하면 됩니다(부록 A-2).
- 실패 처리: `errors.tolerance=all`, 5분 재시도 후에도 실패하면 `scenespot.dlq`.
- Monstache: 시작할 때 컬렉션 전체를 한 번 읽어 ES 와 맞추고(direct-read), 이후 변경 스트림으로 따라갑니다. `scenespot_raw` 는 절대 복사하지 않습니다(부록 A-3).

### 9-2. 배포

스택 파일: `/home/kevin/stack/data-app-stack.yml` (저장소 파일과 줄 구성이 달라 서버 쪽이 기준입니다 — 수정은 양쪽에 같이). 주요 설정:

| 서비스 | 배치 | 메모리 | 접속 정보 |
| --- | --- | --- | --- |
| kafka-connect | role == data (worker3) | limit 1g + `KAFKA_HEAP_OPTS="-Xms256m -Xmx512m"` (12-14, 768m 에서 상향) | `MONGO_URI_FILE=/run/secrets/…` ← mongo_root_uri_v1, `CONNECT_RF=3`, `CONNECT_TASKS=3` |
| monstache | role == data |  | `sh -c` 래퍼가 secret 을 읽어 환경변수로 넘김 |

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack
cp data-app-stack.yml data-app-stack.yml.bak-$(date +%m%d-%H%M)
docker stack deploy -c data-app-stack.yml data-app --with-registry-auth --detach=false   # 한 스택만 올릴 때 (전체 순서는 50 스크립트)
docker stack services data-app                            # kafka-connect 1/1, monstache 1/1
```

**[worker3]** (확인)

```bash
# 접속: ssh kevin@192.168.0.213
docker exec $(docker ps -q -f name=data-app_kafka-connect) curl -s http://localhost:8083/connectors/scenespot-mongo-sink/status   # connector·task 3개 RUNNING
```

---

## 10. test → 스웜 데이터 이전 (12-13 16:17)

**방식:** test DB 덤프 → 스웜에 복원 → 건수 비교. 한 번만 하는 이전이며, 이후 스웜에서 매일 새로 수집합니다.

**[test]** (덤프)

```bash
# 접속: ssh kevin@192.168.0.217
bash ~/p4-compose/jobs/export_data.sh      # → ~/backup/scenespot/dump-<일시>/ : MariaDB scenespot + Mongo scenespot_raw·scenespot_search, counts.txt, SHA256SUMS
```

- 회원 비밀번호 해시가 들어 있어 **GitHub·메신저로 보내지 않습니다**(폴더 700).
- 옛 샘플 테이블 7개(contents, locations, users …)는 덤프에서 제외합니다.

**[worker1]** (복원 — mariadb-master 와 mongo1 이 worker1 에 있어서)

```bash
# 접속: ssh kevin@192.168.0.211
bash import_data_swarm.sh <덤프 폴더>       # 비밀번호를 컨테이너 secret 파일에서 읽음 (MariaDB app, Mongo root). 끝에 건수 비교 28항목
```

- PC 를 거쳐 SFTP 로 올리면 스크립트 첫 줄에 줄바꿈 문자가 끼어 `#!/usr/bin/env` 오류가 납니다. 무해하니 `bash 스크립트` 로 실행하세요.
- 복원 후 작업 순서: 덤프 폴더·스크립트 삭제 → 5장(복제 연결) → slave 에 반영 확인.

결과(확인): 28개 항목 건수 모두 일치(content 2,542, location 17,635, raw_tmdb_search 3,273 …). slave·mongo2 SECONDARY 에 반영됨.

---

## 11. 수집·정제 job과 매일 04:00 타이머 (12-13 ~ 14)

**구성:** collector·refiner 는 상시 서비스가 아니라 **한 번 돌고 끝나는 job** 입니다. 스웜의 `replicated-job` 모드로 스택(`job-collector`, `job-refiner`)을 올리고, 끝나면 `stack rm` 합니다.

| 항목 | 값 |
| --- | --- |
| 파일 | `/home/kevin/stack/jobs/job-collector.yml`, `job-refiner.yml` (타이머용) · `~/stack/job-refiner.yml` (수동용) — **두 곳이 따로 있음, 태그 바꿀 때 둘 다** |
| collector | `providers` 모드 (TMDB OTT 만, 약 26분). 대상 목록을 만들려고 검색은 다시 하지만 검색 결과는 보내지 않음. 배치 worker1 계열, 망 frontend(외부 API) + backend |
| refiner | 배치 role == data (worker3), 망 backend, 메모리 limit 1g, **태그 1673f06 이상**(옛 태그 383e07c·39d87eb·75b6929 로 돌리면 병합한 중복이 되살아남) |
| 타이머 | manager `scenespot-daily-ott.timer` 04:00 KST — 인프라 워크북 6-6절 |
| 관측 | `/var/lib/scenespot-backup/daily_ott.prom` (성공 1) → Grafana 25시간 알림, OTLP 는 `http://192.168.0.219:4317` |

**[swarm-manager]** (수동 1회 실행)

```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack
docker stack deploy -c job-refiner.yml job-refiner --with-registry-auth     # 정제기만 1회
docker stack ps job-refiner --no-trunc                                      # Complete / Failed 확인 (종료 코드 0)
docker stack rm job-refiner                                                 # 재실행 = rm 후 deploy
```

**[swarm-manager]** (자동 실행 결과 확인)

```bash
# 접속: ssh kevin@192.168.0.210
sudo systemctl list-timers | grep scenespot-daily-ott                        # 다음 04:00
sudo journalctl -u scenespot-daily-ott.service --since today --no-pager | tail -30   # collector → refiner 로그
docker stack ls | grep job-                                                  # 끝나면 job-* 가 남아 있지 않아야 함
```

**건수 점검(정제 후):** 12-14 기준 location 17,035 · content 2,536 · content_location 26,832 · ES 동일. 오늘 수치는 `52-data-snapshot.sh` (인프라 워크북 7-5절)로 다시 세세요.

- etl_log 는 **실행 1회당 결과 1건**(정제기만 씀), DLQ 는 **Mongo 에 못 넣은 메시지 원본** 입니다. 헷갈리지 마세요.

---

## 12. 정제 중복 정리 (12-13 ~ 14, 요약)

장소가 이중으로 들어가는 문제를 단계로 정리했습니다. 목표는 **같은 장소·같은 작품이 따로 보이지 않게** 하는 것입니다.

| 날짜 | 한 일 | 결과 |
| --- | --- | --- |
| 12-13 밤 | 1차 병합(이름+도로명주소 301, 이름+좌표 110m 103, 수동 쌍 15) | location 17,635 → 17,216 |
| 12-13 밤 | refiner 수정(kcisa 는 이름·주소로, kofa 는 번호로 찾던 이중 입력 해소) 후 1회 | location 17,217, search_location·ES 정리 |
| 12-14 오전 | 다른 파트가 전달한 중복 후보 CSV 중 확실한 182쌍 병합(트랜잭션, 이름 확인 뒤 COMMIT), refiner 퍼지 규칙(괄호 설명 뺀 이름 같음 + 400m 이내 또는 주소 같음) 추가 | location 17,035 |
| 12-14 오후 | 연락처(전화·영업시간)가 정제기 UPDATE 로 지워지는 문제 → COALESCE 보존 | 전화 7,311 · 영업시간 7,454 |
| 12-14 오후 | 드라마/영화 이중 등록 작품 6쌍 병합(`content_source` 를 manual 로 옮기고 content_location 이동) | content 2,536 |

**절차(반복할 때):** ① `mysqldump` 백업(찜·방문 포함) → ② 병합 SQL 을 **트랜잭션으로 실행하고 COMMIT 은 건수를 눈으로 확인한 뒤 수동** → ③ 새 태그 refiner 1회 → ④ Mongo `search_*` · ES 건수 확인.

**결정:** 검토 후보 374쌍·이름만 같은 36쌍·400m 이내 7쌍은 **병합하지 않음**(오병합 위험이 효과보다 큼). “확실한 건만 병합, 애매한 건 보류”가 방침입니다.
**백엔드:** 같은 작품·같은 장소로 이어진 링크 77쌍은 be-content 가 이미 `location_id` 기준으로 묶어 내려주므로 DB 에는 그대로 둡니다.

---

## 13. MariaDB 자동 승격: MaxScale (12-17)

### 13-1. 왜 MaxScale 인가

- MariaDB 에는 **자동 failover 기능이 없습니다**(master 가 죽어도 slave 가 스스로 master 가 되지 않음). 감시하다 승격시키는 도구가 따로 필요합니다.
- 비교한 방식: ① keepalived + VIP + 스크립트 (예전 프로젝트 방식) ② MaxScale. ①은 호스트에 패키지를 직접 설치해야 해서 **스웜 서비스 밖의 작업**이 되고(컨테이너 이미지·secret·라벨·재배포 방식과 따로 놈), 노드 장애 시 VIP 이동을 직접 관리해야 합니다. ②는 **스웜 서비스 하나로 올라가고** 승격·재합류·읽기/쓰기 분리를 한 곳에서 합니다. 그래서 MaxScale 로 갔습니다.

### 13-2. 사전 작업 (GTID · 계정)

MaxScale 의 mariadbmon 은 **GTID 복제**가 필요하고, 복제 slave 의 `Master_Host` 가 MaxScale 설정의 서버 주소와 **같은 이름**이어야 master 와 slave 를 짝지어 봅니다. (첫 시도가 실패한 이유: slave 의 Master_Host 는 `mariadb-master`, MaxScale 쪽 주소는 `mariadb` 라서 짝을 못 찾음.)

**[worker2]**

```bash
# 접속: ssh kevin@192.168.0.212
docker exec -it $(docker ps -q -f name=db_mariadb-slave) bash
export MYSQL_PWD="$(cat /run/secrets/mariadb_root_pw_v1)"
mariadb -uroot -e "STOP SLAVE; CHANGE MASTER TO MASTER_USE_GTID=slave_pos; START SLAVE; SHOW SLAVE STATUS\G" | grep -E 'Using_Gtid|Running|Behind|Master_Host'   # 전환 직후 Using_Gtid: Slave_Pos
exit
```

GTID 전환 때 실제 입력한 명령 원문은 기록이 없어 표준 형태로 적었습니다. **주의: 승격·재합류(rejoin)를 겪은 뒤에는 `Using_Gtid` 가 `Current_Pos` 로 바뀝니다.** 12-17 시연 뒤 서버(worker2)에서 `Master_Host: mariadb`, IO·SQL 모두 Yes, `Using_Gtid: Current_Pos` 로 확인했습니다. MaxScale(mariadbmon)이 복제를 다시 걸면서 바꾸는 것으로 보이며(추정, 문서로 확인하지 않음), 복제가 정상이면 두 값 모두 문제 없습니다.

MaxScale 이 쓰는 DB 계정 3개를 master 에서 만들어 slave 로 복제되게 합니다(비밀번호는 입력만, 이 문서에 쓰지 않음):

| 계정 | 용도 | 권한 |
| --- | --- | --- |
| `maxmon` | 감시·승격(mariadbmon) | 12-17 현재 **ALL PRIVILEGES** — 발표 뒤 필요한 권한만으로 줄일 것 (14장) |
| `maxsvc` | 서비스 연결 확인 | `SHOW DATABASES ON *.*` + `SELECT ON mysql.*` (서버 `SHOW GRANTS` 로 확인, 12-17) |
| `maxrepl` | 승격 뒤 새 slave 가 붙을 복제 계정 | `REPLICATION SLAVE ON *.*` (서버 확인, 12-17) |

### 13-3. 설정 파일 maxscale.cnf (서버 원문 확인, 비밀번호는 `<…>` 자리표시자)

```
[maxscale]
threads=2
admin_secure_gui=false

[mariadb]                      # 서버 이름은 슬레이브의 Master_Host 와 같은 주소를 쓴다 (13-2)
type=server
address=mariadb
port=3306

[mariadb-slave]
type=server
address=mariadb-slave
port=3306

[Monitor]
type=monitor
module=mariadbmon
servers=mariadb,mariadb-slave
user=maxmon
password=<PW_MON>
monitor_interval=2000ms
auto_failover=true             # master 가 죽으면 slave 를 master 로 승격
auto_rejoin=true               # 살아난 옛 master 를 slave 로 자동 재합류
failcount=3                    # 3번(≈6초) 연속 실패해야 장애로 판단
enforce_read_only_slaves=true
replication_user=maxrepl
replication_password=<PW_REPL>

[RW-Service]
type=service
router=readconnroute
router_options=master
cluster=Monitor                # 서버 목록은 Monitor 에서 가져옴
user=maxsvc
password=<PW_SVC>

[RO-Service]
type=service
router=readconnroute
router_options=slave
cluster=Monitor
user=maxsvc
password=<PW_SVC>

[RW-Listener]
type=listener
service=RW-Service
port=3306                      # 쓰기: 항상 현재 master 로

[RO-Listener]
type=listener
service=RO-Service
port=4007                      # 읽기: slave 로 (백엔드가 아직 안 씀)
```

서버에서 `docker exec … sed` 로 비밀번호 줄을 `***` 로 가려 출력한 내용과 대조한 것입니다(12-17). 설정 파일에 `verify_master_failure` 줄은 없습니다(MaxScale 기본값 사용). 비밀번호 값은 이 문서에 쓰지 않습니다.

### 13-4. 스택 파일 maxscale-stack.yml

저장소와 서버 모두 `/home/kevin/stack/maxscale-stack.yml` 입니다.

```yaml
# 배포(manager 에서만): docker stack deploy -c maxscale-stack.yml maxscale   (secret maxscale_cnf_v2 가 먼저 있어야 함. Docker Hub 공식 이미지라 레지스트리 인증 불필요)
# 설정 전체(계정 비밀번호 포함)는 swarm secret maxscale_cnf_v2 로 주입한다.
# 쓰기 리스너 3306(master), 읽기 리스너 4007(slave). 관리 API는 컨테이너 안(localhost)에서만.
version:"3.8"
services:
proxy:
image: mariadb/maxscale:24.02          # Docker Hub (발표 후 Harbor 로 편입 예정)
networks:
backend:
aliases:[maxscale]                # 앱이 이 이름으로 접속
secrets:
-{source: maxscale_cnf_v2,target: /etc/maxscale.cnf,mode:0444}
deploy:
replicas:1
placement:
constraints:[node.hostname == worker4]   # 라벨 방식으로 바꿀 예정 (스웜 규칙: hostname 금지)
resources:
limits:{cpus:"0.5",memory: 256M}
restart_policy:{condition: any}
networks:
backend:{external:true}
secrets:
maxscale_cnf_v2:{external:true}
```

서버 원문(`~/stack/maxscale-stack.yml`)과 대조했고 구조·값이 같습니다(위 주석은 서버 원문 그대로). 라벨이 아니라 hostname 으로 고정한 점은 발표 후 정리 과제입니다.

**[swarm-manager]** (secret 생성 → 스택 배포)

```bash
# 접속: ssh kevin@192.168.0.210
docker secret create maxscale_cnf_v2 ~/maxscale-prep/maxscale-v2.cnf        # 비밀번호가 든 설정 파일을 secret 으로 (이름 v2: 수정 불가라 번호를 올림)
shred -u ~/maxscale-prep/maxscale.cnf ~/maxscale-prep/maxscale-v2.cnf ~/maxscale-prep/users.sql   # 원본 파일 삭제 (12-17 삭제 확인: `ls ~/maxscale-prep` 가 "No such file or directory")
cd /home/kevin/stack
docker stack deploy -c maxscale-stack.yml maxscale --with-registry-auth --detach=false   # worker4 에 proxy 1개
docker stack services maxscale                                              # 1/1
```

**[worker4]** (MaxScale 상태 확인 — maxctrl 은 컨테이너 안에 있음)

```bash
# 접속: ssh kevin@192.168.0.219   (worker4 는 manager 에서 ssh 키가 없을 수 있어 별도 접속)
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list servers      # mariadb Master·Running / mariadb-slave Slave·Running
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list services     # RW-Service, RO-Service
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list listeners    # 3306, 4007
```

- **MaxScale 로그는 stdout 이 아니라 `/var/log/maxscale/maxscale.log`** 이고 시각이 **UTC** 입니다(KST −9시간). `docker logs` 는 비어 있습니다.
- **DB 가 올라온 뒤에 MaxScale 을 올립니다.** master 가 없는 상태로 시작하면 GTID 도메인을 못 읽어 master 판단을 못 합니다(50 스크립트는 DB 확인 뒤 4/8 단계에서 올림).

### 13-5. 앱을 MaxScale 로 연결

| 대상 | 파일 | 바뀐 값 |
| --- | --- | --- |
| be-user | `~/stack/app-stack.yml` 77행 | `MARIADB_HOST: maxscale` (쓰기·읽기 모두 maxscale 3306) |
| be-content | `~/stack/app-stack.yml` 102행 | `MARIADB_HOST: maxscale` (`MARIADB_READ_HOST` 는 `mariadb-slave` 그대로) |
| refiner | `~/stack/jobs/job-refiner.yml` 29행 (+ 수동용 `~/stack/job-refiner.yml`) | `MARIADB_HOST: maxscale` |
- 이미지는 **다시 올리지 않습니다.** 접속 주소가 환경변수라서 스택 파일만 고쳐 `docker stack deploy` 하면 서비스 정의가 바뀌고 롤링 재시작됩니다(`stack rm` 은 db 스택에 절대 쓰지 않음).
- 백업 파일: `app-stack.yml.bak-maxscale`, `job-refiner.yml.bak-maxscale`.

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack
cp app-stack.yml app-stack.yml.bak-maxscale
sed -i 's/^\( *MARIADB_HOST: \)mariadb$/\1maxscale/' app-stack.yml          # MARIADB_READ_HOST 는 건드리지 않음 (줄 끝이 mariadb 인 것만)
diff app-stack.yml.bak-maxscale app-stack.yml                               # 바뀐 줄이 2개(be-user, be-content)인지
docker stack deploy -c app-stack.yml app --with-registry-auth --detach=false
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list services      # (worker4 에서) connections 가 늘었는지
```

### 13-6. 자동 승격 시연 (12-17 실측)

시연 스크립트 `~/stack/failover-test.sh` (manager) 의 흐름:

1. 시작 상태 확인: `mariadb` 가 Master 인지(**아니면 중단** — 역할이 뒤바뀐 상태에서 돌리면 오탐이 남. 이 검사는 제안만 하고 적용 여부 미확인).
2. `docker service scale db_mariadb-master=0` 으로 master 를 내림 → 60초 대기(장애 감지 6초 + 승격 + 여유).
3. `mariadb-slave` 가 Master 가 됐는지 확인(아니면 되돌리고 종료).
4. `scale db_mariadb-master=1` 로 복구 → slave 로 자동 재합류 + GTID 일치까지 대기(최대 3분).
5. (`SKIP_SWITCHOVER=1` 이 아니면) `switchover` 로 원래 master 에게 역할 반환.

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
bash ~/stack/failover-test.sh                    # 승격 → 복구 → 재합류 → 원복까지
SKIP_SWITCHOVER=1 bash ~/stack/failover-test.sh  # 승격·재합류까지만 (원복은 아래 수동)
```

**[worker4]** (원복을 수동으로 할 때)

```bash
# 접속: ssh kevin@192.168.0.219
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl call command mariadbmon switchover Monitor mariadb mariadb-slave   # 새 master(mariadb) ← 현재 master(mariadb-slave)
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list servers
docker exec $(docker ps -qf name=maxscale_proxy) tail -30 /var/log/maxscale/maxscale.log   # 승격 로그 (UTC)
```

**실측 결과 (확인, 로그 근거):** master 정지 → slave 승격 약 **4초**(17:49:57 → 17:50:01 KST), 살아난 옛 master 자동 재합류, switchover 로 되돌리기 약 2초. Grafana 알림 (MariaDB 접속 불가·복제 중단) 과 Slack 알림 정상 도착. 이 구간에서 be-user 로그에 DB 오류는 없었으나 **쓰기 성공까지 증명한 것은 아닙니다**(미확인).

- 첫 시도 실패 원인과 수정은 13-2절. DNS 이름은 서비스의 태스크가 0개가 되면 풀리지 않는다는 점도 승격 실패 요인이었습니다.

### 13-7. 한계

- 승격된 slave 컨테이너를 **재시작하면** `--read-only=ON` 이 다시 적용돼 master 가 없는 상태가 될 수 있음 → 시연 중 새 master 를 재시작하지 말 것. 영구 수정 방법: stack 의 `--read-only=ON` 인자 제거(MaxScale 의 `enforce_read_only_slaves` 가 대신 처리).

---

## 14. 모니터링 연동 (db-monitor, Grafana 알림)

- db-monitor 스택(`/home/kevin/stack/monitoring/db-monitor/db-monitor.yml`, 담당 팀장): alloy + MySQL(sql)·JSON exporter + Mongo exporter. 계정 `monitor`(MariaDB: PROCESS, BINLOG MONITOR, performance_schema SELECT / Mongo: clusterMonitor + local 읽기).
- Grafana 알림(규칙 그룹 `p4-데이터`): MariaDB 접속 불가, 복제 중단, 복제 지연, 연결 수 80% 등 → Slack. 승격 시연에서 도착 확인.
- **알려진 문제 (보류, 요청 시 적용):** Mongo 패널에 3멤버가 모두 PRIMARY 로 나옴. 원인 가설: Alloy 의 `prometheus.exporter.mongodb` 가 레플리카셋 전체로 연결해 같은 primary 를 세 번 보는 것. 수정안은 `m1·m2·m3` 각 블록에 `direct_connect = true` 추가. (적용 전, 효과 미확인)

**[swarm-manager]** (적용 시 — 지금은 적용하지 않음)

```bash
# 접속: ssh kevin@192.168.0.210
cd /home/kevin/stack/monitoring/db-monitor
cp config.alloy config.alloy.bak-direct; cp db-monitor.yml db-monitor.yml.bak-direct   # 사본
cp config.alloy.new config.alloy                                                       # direct_connect 가 들어간 새 설정
sed -i 's/dbmon_alloy_v6/dbmon_alloy_v7/g' db-monitor.yml                              # config 는 수정 불가라 v6 → v7 이름만 바꿈
docker stack deploy -c db-monitor.yml db-monitor --with-registry-auth                  # 같은 폴더에서 (상대 경로)
# 확인: Grafana Explore 에서 mongodb_mongod_replset_my_state → 1(PRIMARY)·2(SECONDARY)·2
# 되돌리기: cp db-monitor.yml.bak-direct db-monitor.yml 후 같은 deploy
```

**비밀번호 정리 (발표 뒤):** `bk`·`monitor` 계정을 무작위 값으로 재설정 → 새 secret 이름(`_v3`) 생성 → 스택·백업 설정 교체. 임시 쉬운 값은 발표 전까지만 허용된 결정입니다.

---

## 15. 백업과의 연계 (인프라 워크북 6-7절)

| 대상 | 방법 | 보관 | 비고 |
| --- | --- | --- | --- |
| MariaDB 전체 | worker2 에서 매일 03:00 `mariadb-dump`(slave) | 로컬 3일 / NFS 14일 | 승격 후에도 slave 컨테이너 기준으로 계속 돎(**주의: 승격하면 slave 가 master 가 되므로 그 시점의 덤프는 master 를 덤프**) |
| MariaDB binlog | worker1 에서 매시 15분 NFS 로 복사 | 7일 | **승격 후 새 master(worker2)에는 이 타이머가 없음** → 같은 service/timer 를 worker2 에도 설치 필요(root + 백업 담당 협의, 발표 후) |
| Mongo scenespot_raw | worker2 에서 매일 03:00 secondary 에서 `mongodump` | 로컬 3일 / NFS 14일 | search DB·ES·Kafka 는 백업 안 함 |
| Kafka | **백업 없음** | 토픽 7일 | 데이터는 Mongo 가 원본. 단 `scenespot.dlq`(30일)는 Kafka 에만 있음 → DLQ 백업은 남은 일 |
| ES | 백업 안 함 | — | Mongo `scenespot_search` 에서 Monstache 가 다시 채움 |

**복원 리허설(12-16, 인프라 워크북 7-7절):** 덤프 복원 MariaDB 5초·Mongo 6초, 시점 복구(덤프 + binlog) 7초, 운영과 건수 동일.

---

## 16. 확인 명령 모음 (현재 상태 점검)

**[swarm-manager]**

```bash
# 접속: ssh kevin@192.168.0.210
docker stack ls                                                        # db, data-app, maxscale, app, edge, monitoring, mon-agent, db-monitor, portainer
docker service ls --filter name=db_ --filter name=data-app_ --filter name=maxscale_   # 모두 n/n
docker service ps db_mariadb-master --format '{{.Name}} {{.Node}} {{.CurrentState}}' | head -3
```

**[worker1]**

```bash
# 접속: ssh kevin@192.168.0.211
docker exec $(docker ps -q -f name=db_mongo1) mongosh --quiet -u root -p "$(docker exec $(docker ps -q -f name=db_mongo1) cat /run/secrets/mongo_root_pw_v1)" --authenticationDatabase admin --eval 'rs.status().members.forEach(m=>print(m.name,m.stateStr))'   # PRIMARY 1 + SECONDARY 2 (명령줄에 비밀번호가 잠깐 보임 — 개선 대상)
docker exec $(docker ps -q -f name=db_kafka1) /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe --under-replicated-partitions   # 아무것도 안 나와야 정상
docker exec $(docker ps -q -f name=db_kafka1) /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group connect-scenespot-mongo-sink   # LAG 0
```

**[worker2]**

```bash
# 접속: ssh kevin@192.168.0.212
docker exec $(docker ps -q -f name=db_mariadb-slave) sh -c 'MYSQL_PWD="$(cat /run/secrets/mariadb_root_pw_v1)" mariadb -uroot -e "SHOW SLAVE STATUS\G"' | grep -E 'Running|Behind|Last_Error'   # Yes/Yes/0/없음 (승격으로 역할이 바뀌었으면 이 서버가 master)
```

**[worker4]**

```bash
# 접속: ssh kevin@192.168.0.219
docker exec $(docker ps -qf name=maxscale_proxy) maxctrl list servers      # 누가 Master 인지
```

---

---

## 부록: 스크립트·파일 원문

> 로컬 작업 사본(`scenespot/` 폴더)을 그대로 붙였습니다. 서버에 적용된 파일과 다를 수 있으니 실행 전에 서버 쪽과 비교하세요.
> 

### A-1. `kafka/topics.sh` (토픽 8개)

```bash
#!/usr/bin/env bash
# SceneSpot Kafka 토픽 생성. 이미 있는 토픽은 건너뛴다(--if-not-exists) → 여러 번 돌려도 된다.
#
# 실행
#   test 서버 (broker 1대):  RF=1 bash topics.sh
#   스웜 (broker 3대):       bash topics.sh            (기본 RF=3, min.insync.replicas=2)
set -euo pipefail

RF="${RF:-3}"
if [ "$RF" -ge 3 ]; then MIN_ISR=2; else MIN_ISR=1; fi   # broker 1대에서 2를 쓰면 acks=all 쓰기가 전부 실패한다
PARTITIONS="${PARTITIONS:-3}"
RETENTION_MS=604800000       # 7일: Kafka는 통로, 원본 보관은 MongoDB
DLQ_RETENTION_MS=2592000000  # 30일

C="${KAFKA_CONTAINER:-}"
[ -z "$C" ] && C=$(docker ps -q --filter label=com.docker.compose.service=kafka | head -1)
[ -z "$C" ] && C=$(docker ps -q --filter label=com.docker.swarm.service.name=p4_kafka | head -1)
[ -z "$C" ] && { echo "kafka 컨테이너를 찾지 못했습니다 (KAFKA_CONTAINER 로 지정)"; exit 1; }
echo "kafka 컨테이너:$(docker inspect -f '{{.Name}}' "$C")  RF=$RF min.insync.replicas=$MIN_ISR partitions=$PARTITIONS"

kt() { docker exec "$C" /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 "$@"; }

for t in raw.csv.kcisa raw.csv.kofa raw.csv.poi raw.tmdb.search raw.tmdb.detail raw.tmdb.providers raw.kmdb; do
  kt --create --if-not-exists --topic "$t" --partitions "$PARTITIONS" --replication-factor "$RF" \
     --config min.insync.replicas="$MIN_ISR" --config retention.ms="$RETENTION_MS" --config cleanup.policy=delete
done
kt --create --if-not-exists --topic scenespot.dlq --partitions 1 --replication-factor "$RF" \
   --config min.insync.replicas="$MIN_ISR" --config retention.ms="$DLQ_RETENTION_MS"

echo "== 결과 =="
kt --describe --topics-with-overrides | grep -E '^Topic: (raw\.|scenespot\.dlq)' || true
```

- 스웜에서는 컨테이너 이름이 `p4_kafka` 가 아니라 `db_kafka1` 이므로 `KAFKA_CONTAINER=$(docker ps -q -f name=db_kafka1) bash topics.sh` 로 지정하는 편이 안전합니다(스웜 컨테이너 이름이 `db_kafka1.1.<해시>` 형태인 것은 worker1 에서 확인, 12-17).

### A-2. `kafka/connect/Dockerfile` · `entrypoint.sh` (Kafka Connect + Mongo Sink)

`Dockerfile`:

```docker
# Kafka Connect (distributed, 1대) + MongoDB Sink 커넥터. Kafka 토픽 7개 → MongoDB scenespot_raw
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/kafka:4.3.2

ARG MONGO_CONNECTOR_VERSION=3.1.3
ARG MAVEN=https://repo1.maven.org/maven2/org/mongodb/kafka/mongo-kafka-connect

USER root
# curl: 기동 후 커넥터 등록(REST PUT)·헬스체크용
RUN apk add --no-cache curl \
 && mkdir -p /opt/connect-plugins/mongo-kafka-connect \
 && cd /opt/connect-plugins/mongo-kafka-connect \
 && JAR=mongo-kafka-connect-${MONGO_CONNECTOR_VERSION}-all.jar \
 && curl -fsSLO ${MAVEN}/${MONGO_CONNECTOR_VERSION}/${JAR} \
 && echo "$(curl -fsSL ${MAVEN}/${MONGO_CONNECTOR_VERSION}/${JAR}.sha1)${JAR}" | sha1sum -c - \
 && chown -R appuser:appuser /opt/connect-plugins

COPY --chown=appuser:appuser entrypoint.sh /opt/scenespot/entrypoint.sh
RUN chmod 755 /opt/scenespot/entrypoint.sh

USER appuser
EXPOSE 8083
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD curl -fs http://127.0.0.1:8083/connectors/scenespot-mongo-sink/status | grep -q '"state":"RUNNING"' || exit 1
ENTRYPOINT ["/opt/scenespot/entrypoint.sh"]
```

`entrypoint.sh`:

```bash
#!/bin/bash
# Kafka Connect 워커를 띄우고, REST가 열리면 MongoDB Sink 커넥터를 등록(PUT = 있으면 갱신)한다.
# 설정은 모두 환경변수 → test·스웜에서 같은 이미지를 쓴다. 비밀번호가 든 MONGO_URI 는 로그에 찍지 않는다.
set -euo pipefail

BOOTSTRAP="${CONNECT_BOOTSTRAP:-kafka:9092}"
RF="${CONNECT_RF:-3}"                       # test 서버(broker 1대)는 1
TASKS="${CONNECT_TASKS:-3}"                 # 토픽 파티션 수와 같게
DB="${MONGO_DATABASE:-scenespot_raw}"
if [ -n "${MONGO_URI_FILE:-}" ]; then MONGO_URI="$(cat "$MONGO_URI_FILE")"; fi
: "${MONGO_URI:?MONGO_URI 또는 MONGO_URI_FILE 이 필요합니다}"

PROPS=/tmp/connect-distributed.properties
cat > "$PROPS" <<EOF
bootstrap.servers=${BOOTSTRAP}
group.id=scenespot-connect
key.converter=org.apache.kafka.connect.storage.StringConverter
value.converter=org.apache.kafka.connect.json.JsonConverter
value.converter.schemas.enable=false
config.storage.topic=connect-configs
offset.storage.topic=connect-offsets
status.storage.topic=connect-status
config.storage.replication.factor=${RF}
offset.storage.replication.factor=${RF}
status.storage.replication.factor=${RF}
offset.storage.partitions=25
status.storage.partitions=5
listeners=http://0.0.0.0:8083
rest.advertised.host.name=$(hostname)
plugin.path=/opt/connect-plugins
EOF

/opt/kafka/bin/connect-distributed.sh "$PROPS" &
PID=$!
trap 'kill -TERM "$PID" 2>/dev/null; wait "$PID"' TERM INT

echo "[entrypoint] Connect REST 대기"
for i in $(seq 1 90); do
  if curl -fs http://127.0.0.1:8083/ >/dev/null; then break; fi
  if !kill -0 "$PID" 2>/dev/null; then echo "[entrypoint] Connect 워커가 종료됨"; exit 1; fi
  sleep 2
done

TOPICS="raw.csv.kcisa,raw.csv.kofa,raw.csv.poi,raw.tmdb.search,raw.tmdb.detail,raw.tmdb.providers,raw.kmdb"
URI_JSON=$(printf '%s' "$MONGO_URI" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')
BODY=$(mktemp)
cat > "$BODY" <<EOF
{
  "connector.class": "com.mongodb.kafka.connect.MongoSinkConnector",
  "tasks.max": "${TASKS}",
  "topics": "${TOPICS}",
  "connection.uri": "${URI_JSON}",
  "database": "${DB}",
  "topic.override.raw.csv.kcisa.collection": "raw_kcisa",
  "topic.override.raw.csv.kofa.collection": "raw_kofa",
  "topic.override.raw.csv.poi.collection": "raw_poi",
  "topic.override.raw.tmdb.search.collection": "raw_tmdb_search",
  "topic.override.raw.tmdb.detail.collection": "raw_tmdb_detail",
  "topic.override.raw.tmdb.providers.collection": "raw_tmdb_providers",
  "topic.override.raw.kmdb.collection": "raw_kmdb",
  "key.converter": "org.apache.kafka.connect.storage.StringConverter",
  "value.converter": "org.apache.kafka.connect.json.JsonConverter",
  "value.converter.schemas.enable": "false",
  "document.id.strategy": "com.mongodb.kafka.connect.sink.processor.id.strategy.ProvidedInValueStrategy",
  "writemodel.strategy": "com.mongodb.kafka.connect.sink.writemodel.strategy.ReplaceOneDefaultStrategy",
  "errors.tolerance": "all",
  "errors.retry.timeout": "300000",
  "errors.deadletterqueue.topic.name": "scenespot.dlq",
  "errors.deadletterqueue.topic.replication.factor": "${RF}",
  "errors.deadletterqueue.context.headers.enable": "true",
  "errors.log.enable": "true"
}
EOF
code=$(curl -s -o /tmp/put.out -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
       --data @"$BODY" http://127.0.0.1:8083/connectors/scenespot-mongo-sink/config)
rm -f "$BODY"
if [ "$code" = "200" ] || [ "$code" = "201" ]; then
  echo "[entrypoint] 커넥터 scenespot-mongo-sink 등록 완료 (HTTP$code)"
else
  echo "[entrypoint] 커넥터 등록 실패 (HTTP$code):"; sed 's/mongodb:\/\/[^"]*/mongodb:\/\/***/g' /tmp/put.out; echo
fi
rm -f /tmp/put.out

wait "$PID"
```

| 설정 | 뜻 |
| --- | --- |
| `ProvidedInValueStrategy` | value 안의 `_id` 를 그대로 Mongo `_id` 로 |
| `ReplaceOneDefaultStrategy` | 같은 `_id` 면 교체, 없으면 삽입 (upsert) → 같은 데이터를 다시 받아도 중복 문서가 안 생김 |
| `errors.tolerance=all` + `retry.timeout=300000` | 실패해도 멈추지 않고 5분 재시도 후 DLQ 로 |
| `tasks.max=3` | 토픽 7개 × 파티션 3 = 21개를 task 3개가 7개씩 |

### A-3. `monstache/config.toml`

```toml
# Monstache: MongoDB scenespot_search → Elasticsearch 복사
# 접속 정보(비밀번호 포함)는 이 파일에 쓰지 않는다. 환경변수로 준다:
#   MONSTACHE_MONGO_URL, MONSTACHE_ES_URLS, MONSTACHE_ES_USER, MONSTACHE_ES_PASS
# 인덱스(매핑)는 미리 만들어 둔다: data/schema/es/*.json → contents_v2, locations_v2
# 백엔드는 별칭 contents / locations 로 읽는다. 재색인할 때는 새 인덱스를 만들고 별칭만 옮긴다.

# 시작할 때 컬렉션 전체를 한 번 읽어 ES 와 맞춘다 (빠진 문서 보충)
direct-read-namespaces = ["scenespot_search.search_content", "scenespot_search.search_location"]
# 그 뒤로는 변경 스트림으로 추가·수정·삭제를 따라간다 (정제기가 다시 돌면 바로 반영)
change-stream-namespaces = ["scenespot_search.search_content", "scenespot_search.search_location"]
# 원본 scenespot_raw 등 다른 DB 는 절대 복사하지 않는다
namespace-regex = '^scenespot_search\.(search_content|search_location)$'

# 재시작해도 이어서 받는다 (위치는 Mongo 'monstache' DB 에 저장)
resume = true
resume-name = "scenespot"

# 오류를 로그로 남기되 멈추지 않는다
fail-fast = false
verbose = false
stats = false
gzip = true

[[mapping]]
namespace = "scenespot_search.search_content"
index = "contents_v2"

[[mapping]]
namespace = "scenespot_search.search_location"
index = "locations_v2"
```

### A-4. `db/mongodb_init.js` (Mongo 컬렉션·인덱스 초기화)

```jsx
// SceneSpot MongoDB 원본 저장소 초기화
// 실행: mongosh "mongodb://<계정>@mongo1:27017,mongo2:27017,mongo3:27017/?replicaSet=rs0" mongodb_init.js
//
// 규칙
//  - Kafka 토픽 1개 = 컬렉션 1개
//  - 모든 문서는 같은 껍데기: { _id, source, source_key, collected_at, payload }
//  - _id = Kafka 메시지 키 = 원본 행 키. 같은 키가 다시 오면 덮어쓴다(upsert).
//  - payload 안은 원본 CSV 행 / API 응답을 손대지 않고 그대로 둔다.

const dbRaw = db.getSiblingDB("scenespot_raw");

const envelope = {
  $jsonSchema: {
    bsonType: "object",
    required: ["_id", "source", "source_key", "collected_at", "payload"],
    properties: {
      _id:          { bsonType: "string" },
      source:       { bsonType: "string" },
      source_key:   { bsonType: "string" },
      collected_at: { bsonType: ["date", "string"] },  // Connect가 ISO 문자열로 넣을 수 있음
      payload:      { bsonType: "object" }
    }
  }
};

// 컬렉션          토픽                 _id 예시
const collections = [
  ["raw_kcisa",          "raw.csv.kcisa",       "kcisa:1"],
  ["raw_kofa",           "raw.csv.kofa",        "kofa:K17686-A-011"],
  ["raw_poi",            "raw.csv.poi",         "poi:KCMPLPO26N000000001"],
  ["raw_tmdb_search",    "raw.tmdb.search",     "tmdb_search:tv:이태원클라쓰:none"],
  ["raw_tmdb_detail",    "raw.tmdb.detail",     "tmdb:tv:96162"],
  ["raw_tmdb_providers", "raw.tmdb.providers",  "tmdb_prov:tv:96162"],
  ["raw_kmdb",           "raw.kmdb",            "kmdb:K17686"]
];

const existing = dbRaw.getCollectionNames();
for (const [name] of collections) {
  if (!existing.includes(name)) {
    dbRaw.createCollection(name, {
      validator: envelope,
      validationLevel: "moderate",
      validationAction: "error"
    });
  }
  // 정제기가 "마지막 실행 이후 들어온 문서"만 읽을 때 사용
  dbRaw[name].createIndex({ collected_at: 1 });
}

// 출처별 추가 인덱스
dbRaw.raw_kcisa.createIndex({ "payload.제목": 1 });
dbRaw.raw_kcisa.createIndex({ "payload.미디어타입": 1 });
dbRaw.raw_kofa.createIndex({ "payload.영화작품코드": 1 });
dbRaw.raw_tmdb_search.createIndex({ "query.title": 1, "query.media_type": 1 });
dbRaw.raw_tmdb_detail.createIndex({ "payload.id": 1 });
dbRaw.raw_tmdb_providers.createIndex({ "payload.id": 1 });

// 검색용 DB: 정제기가 MariaDB에 넣을 때 같이 만든다. Monstache는 이 DB만 감시해서 ES로 보낸다.
//   search_content  : _id = content_id (숫자 문자열). 작품 검색용
//   search_location : _id = location_id (숫자 문자열). 장소 검색용
const dbSearch = db.getSiblingDB("scenespot_search");
const searchExisting = dbSearch.getCollectionNames();
for (const name of ["search_content", "search_location"]) {
  if (!searchExisting.includes(name)) dbSearch.createCollection(name);
}
dbSearch.search_content.createIndex({ updated_at: 1 });
dbSearch.search_location.createIndex({ updated_at: 1 });
dbSearch.search_location.createIndex({ location: "2dsphere" });   // { type: "Point", coordinates: [lng, lat] }

print("scenespot_search collections:");
printjson(dbSearch.getCollectionNames().sort());
print("scenespot_raw collections:");
printjson(dbRaw.getCollectionNames().sort());
```

### A-5. `db/es/contents_v2.json` (ES 매핑: 작품)

```json
{
  "settings": {
    "number_of_shards": 1,
    "number_of_replicas": 0,
    "max_ngram_diff": 1,
    "analysis": {
      "char_filter": {
        "nospace": { "type": "pattern_replace", "pattern": "\\s+", "replacement": "" }
      },
      "filter": {
        "gram23": { "type": "ngram", "min_gram": 2, "max_gram": 3 }
      },
      "analyzer": {
        "ko_bigram": {
          "type": "custom",
          "tokenizer": "standard",
          "filter": ["cjk_width", "lowercase", "cjk_bigram"]
        },
        "ko_compact": {
          "type": "custom",
          "char_filter": ["nospace"],
          "tokenizer": "keyword",
          "filter": ["cjk_width", "lowercase", "gram23"]
        }
      }
    }
  },
  "mappings": {
    "dynamic": false,
    "properties": {
      "content_id":      { "type": "integer" },
      "title":           { "type": "search_as_you_type", "analyzer": "ko_bigram", "max_shingle_size": 2,
                           "fields": { "compact": { "type": "text", "analyzer": "ko_compact" } } },
      "original_title":  { "type": "search_as_you_type", "analyzer": "ko_bigram", "max_shingle_size": 2 },
      "content_type":    { "type": "keyword" },
      "release_year":    { "type": "short" },
      "poster_path":     { "type": "keyword", "index": false },
      "kmdb_poster_url": { "type": "keyword", "index": false },
      "popularity":      { "type": "float" },
      "genres":          { "type": "keyword" },
      "cast":            { "type": "text", "analyzer": "ko_bigram" },
      "ott":             { "type": "keyword" },
      "location_count":  { "type": "integer" },
      "updated_at":      { "type": "date" }
    }
  }
}
```

- `locations_v2.json` 은 같은 폴더(`scenespot/db/es/`)에 있습니다.

### A-6. MariaDB 수동 승격 (MaxScale 이 망가졌을 때만 쓰는 비상용 요약)

전문은 `docs/MariaDB_수동승격_절차서.md` 와 `jobs/promote_mariadb.sh` 에 있습니다. 순서만:

1. (manager) `docker service scale db_mariadb-master=0` — 옛 master 가 되살아나지 못하게 막음(split-brain 방지)
2. (worker2) slave 컨테이너에서 relay log 를 다 적용했는지 확인 후 `STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only=0;` (MariaDB 11.4 에서는 `STOP REPLICA; RESET REPLICA ALL;` 도 동작)
3. (manager) 쓰기 서비스의 `MARIADB_HOST` 를 새 master 로 변경 — **MaxScale 이 살아 있으면 이 단계는 필요 없음**(MaxScale 이 알아서 라우팅)
4. 옛 master 는 **그냥 올리지 말고** 새 master 의 덤프로 다시 만들어 slave 로 붙임

이 절차는 test 서버 임시 컨테이너로 SQL 만 리허설했고, **운영에서 실행한 적은 없습니다.**

---

## 참고 자료

공식 문서

- MaxScale MariaDB Monitor (auto_failover, auto_rejoin, switchover): [https://mariadb.com/docs/maxscale/reference/maxscale-monitors/mariadb-monitor](https://mariadb.com/docs/maxscale/reference/maxscale-monitors/mariadb-monitor)
- MaxScale readconnroute: [https://mariadb.com/docs/maxscale/reference/maxscale-routers/maxscale-readconnroute](https://mariadb.com/docs/maxscale/reference/maxscale-routers/maxscale-readconnroute)
- MariaDB GTID: [https://mariadb.com/docs/server/ha-and-performance/standard-replication/gtid](https://mariadb.com/docs/server/ha-and-performance/standard-replication/gtid)
- Kafka KRaft: [https://kafka.apache.org/documentation/#kraft](https://kafka.apache.org/documentation/#kraft)
- Kafka Connect 오류 처리(DLQ): [https://kafka.apache.org/documentation/#connect_errorhandling](https://kafka.apache.org/documentation/#connect_errorhandling)
- MongoDB Kafka Connector (Sink): [https://www.mongodb.com/docs/kafka-connector/current/sink-connector/](https://www.mongodb.com/docs/kafka-connector/current/sink-connector/)
- MongoDB 레플리카셋 설정: [https://www.mongodb.com/docs/manual/tutorial/deploy-replica-set/](https://www.mongodb.com/docs/manual/tutorial/deploy-replica-set/)
- Monstache: [https://rwynn.github.io/monstache-site/](https://rwynn.github.io/monstache-site/)
- Elasticsearch 별칭 재색인: [https://www.elastic.co/guide/en/elasticsearch/reference/current/aliases.html](https://www.elastic.co/guide/en/elasticsearch/reference/current/aliases.html)
- Docker Swarm 서비스 DNS·healthcheck: [https://docs.docker.com/engine/swarm/networking/](https://docs.docker.com/engine/swarm/networking/)

팀 내부 문서

- 인프라 워크북 `SceneSpot_인프라_워크북.md` (노드·망·방화벽·NFS·백업·50·51 스크립트)
- `docs/Kafka_정리.md` · `docs/데이터_명세서.md` · `docs/DB_설계.md` · `docs/MariaDB_수동승격_절차서.md`