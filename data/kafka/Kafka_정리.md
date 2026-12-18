# SceneSpot Kafka 정리

> 기준: 2026-12-10. **스웜(운영) 설계값**과 **test 서버(192.168.0.217) 현재값**을 같이 적는다. 표에 값이 하나만 있으면 둘이 같다.

## 1. 한 줄 요약

수집기(producer)가 원본 데이터를 출처별 topic 7개에 넣고, Kafka Connect MongoDB sink(consumer)가 그것을 꺼내 MongoDB `scenespot_raw`의 같은 이름 컬렉션에 upsert 한다. 실패한 메시지는 DLQ topic `scenespot.dlq`로 간다.

Kafka는 **원본을 MongoDB까지 옮기는 통로**다. 정제기, Monstache, FastAPI는 Kafka를 읽지 않는다.

## 2. 전체 흐름

```
[Worker1] 수집기 (producer, 한 번 돌고 끝나는 작업)
   │  key = _id (예: kcisa:1), value = 공통 껍데기 JSON
   │  acks=all, idempotence on, lz4 압축
   ▼
Kafka (KRaft, ZooKeeper 없음)
   │  스웜: broker 3대 / test: broker 1대
   │  topic 7개 × partition 3   (replica 스웜 3 / test 1)
   │  같은 key → 항상 같은 partition (순서 보장)
   ▼
Kafka Connect (distributed mode, 1대)
   │  connector 1개: scenespot-mongo-sink, tasks.max=3
   │  consumer group = connect-scenespot-mongo-sink
   │  ├─ 성공 → MongoDB에 upsert → offset commit
   │  └─ 5분 retry 후에도 실패 → scenespot.dlq
   ▼
MongoDB scenespot_raw (원본 7개 컬렉션)
   │
   ▼  (여기부터 Kafka 밖)
정제기 → MariaDB scenespot (테이블 19개)
      └→ MongoDB scenespot_search → Monstache(변경 스트림, 실시간) → Elasticsearch contents_v2 / locations_v2
```

## 3. 구성 요소별 역할

| 구성 요소 | 스웜 위치 | test 서버 | 역할 | 담당 |
|---|---|---|---|---|
| Producer (수집기) | Worker1 | `compose.jobs.yml` 의 `collector` (필요할 때만 `run --rm`) | CSV·API 원본을 공통 껍데기로 감싸 topic에 보냄 | 수집 파트 |
| Broker | Worker1, 2, 3 | `p4-kafka-1` 1대 (Kafka 4.3.2) | 메시지 저장·복제 | 적재 파트 |
| Consumer (Kafka Connect MongoDB sink) | Worker1 | `p4-kafka-connect-1` (이미지 `kafka-connect:v0.1.0` = Kafka 4.3.2 + mongo-kafka-connect 3.1.3) | topic 7개 구독, MongoDB에 upsert. 컨테이너가 뜰 때 커넥터를 자동 등록(PUT) | 적재 파트 |
| DLQ topic | broker 3대 | broker 1대 | 적재 실패 메시지 30일 보관 | 적재 파트 (원인 확인) / 수집 파트 (재수집) |

## 4. Topic

### 4-1. 데이터 topic 7개

| topic | 보내는 것 | 메시지 key (`_id`) | 적재 컬렉션 | 수집 주기 |
|---|---|---|---|---|
| raw.csv.kcisa | 문화정보원 CSV 한 행 | `kcisa:{연번}` | raw_kcisa | CSV 갱신 시 (수동) |
| raw.csv.kofa | 영상자료원 CSV 한 행 | `kofa:{사건일련번호}` | raw_kofa | CSV 갱신 시 (수동) |
| raw.csv.poi | 지역별 CSV 한 행 | `poi:{ID}` | raw_poi | CSV 갱신 시 (수동) |
| raw.tmdb.search | TMDB 검색 응답 전체 | `tmdb_search:{movie\|tv}:{정규화 제목}:{연도\|none}` | raw_tmdb_search | CSV 갱신 시 (수동) |
| raw.tmdb.detail | 상세 + credits + videos | `tmdb:{movie\|tv}:{TMDB id}` | raw_tmdb_detail | CSV 갱신 시 (검색 후보 중 한국어 작품 전부) |
| raw.tmdb.providers | OTT 제공처 응답 전체 (전 국가) | `tmdb_prov:{movie\|tv}:{TMDB id}` | raw_tmdb_providers | **매일 04:00 KST** (cron, 10장) |
| raw.kmdb | KMDb 작품 1건 | `kmdb:{영화작품코드}` | raw_kmdb | CSV 갱신 시 (하루 1,000건 한도) |

규칙: **topic 1개 = 컬렉션 1개**. topic 이름의 `.`을 `_`로 바꾸고 `csv` 부분을 뺀 것이 컬렉션 이름이다.

TMDB 상세·OTT는 수집기가 정제기의 선택을 기다리지 않고 후보 전부를 미리 보낸다(방식 A, DB_설계.md 5장). 그래서 데이터 흐름은 수집기 → Kafka → MongoDB → 정제기 한 방향이고, 정제기는 Kafka와 외부 API 모두 쓰지 않는다.

### 4-2. 공통 topic 설정

| 설정 | 스웜 | test 서버 | 이유 |
|---|---|---|---|
| partitions | 3 | 3 | broker 3대에 leader를 1개씩 나눠 부하 분산. Connect task 3개와 1:1 |
| replication.factor | 3 | **1** | 스웜: broker 3대 모두에 복사본, 1대가 죽어도 데이터 유지. test: broker가 1대뿐 |
| min.insync.replicas | 2 | **1** | `acks=all`일 때 최소 몇 대에 써져야 성공인지. broker 1대에서 2를 쓰면 모든 쓰기가 실패한다 |
| retention.ms | 604800000 (7일) | 같음 | Kafka는 통로이고 원본 보관은 MongoDB가 한다. 7일 안에는 MongoDB 장애 후 다시 읽어 복구 가능 |
| cleanup.policy | delete | 같음 | 기간이 지나면 삭제 |

topic은 `data/kafka/topics.sh`로 만든다. 이미 있으면 건너뛰므로 여러 번 돌려도 된다. test 서버는 `RF=1 bash topics.sh`, 스웜은 `bash topics.sh`.

### 4-3. DLQ topic

| 설정 | 값 |
|---|---|
| 이름 | `scenespot.dlq` |
| partitions / replication.factor | 1 / 3 (test 1). 양이 적고 순서대로 보기 편함 |
| retention.ms | 2592000000 (30일) |
| 메시지 헤더 | 원래 topic, partition, offset, 예외 메시지 (`errors.deadletterqueue.context.headers.enable=true`) |

### 4-4. Kafka Connect 내부 topic (Connect가 자동 생성)

| topic | 용도 | 설정 |
|---|---|---|
| connect-configs | connector 설정 저장 | partition 1, RF 3 (test 1), compact |
| connect-offsets | sink는 consumer group offset을 쓰므로 거의 안 씀 | partition 25, RF 3 (test 1), compact |
| connect-status | connector·task 상태 | partition 5, RF 3 (test 1), compact |

RF는 Connect 컨테이너 환경변수 `CONNECT_RF`로 정한다 (스웜 3, test 1).

## 5. Producer (수집기)

### 5-1. 메시지 형식

- key: `_id`와 같은 문자열 (예: `kofa:K17686-A-011`)
- value: 공통 껍데기 JSON (UTF-8)

```json
{
  "_id": "kofa:K17686-A-011",
  "source": "kofa",
  "source_key": "K17686-A-011",
  "collected_at": "2026-12-08T10:00:00+09:00",
  "payload": { "사건일련번호": "K17686-A-011", "촬영장소명": "용인경찰체력단련장(구 용인경찰대학교)" }
}
```

`raw.tmdb.search`만 `query` 필드(검색어·연도·타입)가 추가된다.

### 5-2. Producer 설정 (Python `confluent-kafka`, `collector/common.py`)

| 설정 | 값 | 이유 |
|---|---|---|
| bootstrap.servers | 환경변수 `KAFKA_BOOTSTRAP` (기본 `kafka:9092`) | test·스웜 같은 이미지 |
| client.id | `scenespot-collector` | broker 로그에서 수집기 요청 구분 |
| acks | all | min.insync.replicas 만큼 써져야 성공 처리 |
| enable.idempotence | true | 네트워크 재시도로 같은 메시지가 두 번 들어가는 것 방지 |
| compression.type | lz4 | TMDB 응답(credits·전 국가 OTT)이 커서 압축 |
| linger.ms | 50 | 50ms 모아서 한 번에 보냄 (요청 수 감소) |
| message.max.bytes | 1048576 (1MB) | 수집기가 보내기 전에 1,000,000 바이트를 넘는 메시지는 보내지 않고 결과 요약의 `failed`에 센다 |
| key / value | UTF-8 문자열 / JSON 문자열 | Connect의 StringConverter·JsonConverter와 맞춤 |

### 5-3. 수집기가 하는 일 순서

1. CSV를 CP949 → UTF-8로 읽거나 API를 호출한다.
2. 한 행(한 응답)마다 `_id`를 만들고 공통 껍데기로 감싼다.
3. `key=_id`로 해당 topic에 보낸다.
4. 끝나면 `flush()`로 모두 전송됐는지 확인한다.
5. 실행 결과(토픽별 보낸 건수, 실패 건수, 시작·종료 시각)를 JSON 한 줄로 컨테이너 로그에 출력하고, 실패가 있으면 종료 코드 1로 끝난다. 수집기는 MariaDB에 연결하지 않는다(방식 A, DB_설계.md C3-1). `etl_log`는 정제기만 쓴다.

수집 모드: `all`(csv → tmdb → kmdb), `csv`, `tmdb`, `kmdb`, `providers`(TMDB OTT만. 대상 목록을 만들려고 검색은 다시 하지만 검색 결과는 보내지 않는다).

### 5-4. Partition 배정

- partition = key 해시 % 3 (librdkafka 기본 partitioner, key의 CRC32)
- 같은 `_id`는 항상 같은 partition으로 간다. 같은 행을 다시 수집해도 순서가 지켜져 **나중 것이 마지막에 덮어쓴다**.

## 6. Consumer (Kafka Connect MongoDB sink)

### 6-1. 구조

| 항목 | 값 |
|---|---|
| Connect 대수 | 1대 (distributed mode, worker `group.id=scenespot-connect`) |
| connector | 1개 `scenespot-mongo-sink` (topic 7개 구독). 컨테이너 시작 스크립트(`data/kafka/connect/entrypoint.sh`)가 REST가 열리면 PUT으로 등록 → 설정이 바뀌어도 재시작만 하면 반영 |
| tasks.max | 3 (환경변수 `CONNECT_TASKS`) |
| consumer group | `connect-scenespot-mongo-sink` (Connect가 `connect-` + connector 이름으로 자동 생성) |
| 배정 | task 0 ← 각 topic의 P0, task 1 ← P1, task 2 ← P2 (topic 7개 × partition 3 = 21개를 3개 task가 7개씩) |

### 6-2. Connector 설정

| 설정 | 값 | 뜻 |
|---|---|---|
| connector.class | `com.mongodb.kafka.connect.MongoSinkConnector` | MongoDB sink |
| topics | 7개 topic 쉼표 구분 | 구독 대상 |
| connection.uri | 스웜: `MONGO_URI_FILE` (Docker secret, raw 쓰기 전용 계정) / test: 환경변수 `MONGO_URI` (root 계정) | 비밀번호가 든 URI는 로그에 찍지 않는다 |
| database | `scenespot_raw` | 적재 DB |
| topic.override.<topic>.collection | 4-1 표의 컬렉션 | topic별 컬렉션 지정 |
| key.converter | `org.apache.kafka.connect.storage.StringConverter` | key는 문자열 |
| value.converter | `org.apache.kafka.connect.json.JsonConverter` | value는 JSON |
| value.converter.schemas.enable | false | 스키마 없는 JSON |
| document.id.strategy | `...id.strategy.ProvidedInValueStrategy` | value 안의 `_id`를 그대로 MongoDB `_id`로 |
| writemodel.strategy | `...writemodel.strategy.ReplaceOneDefaultStrategy` | 같은 `_id`면 교체, 없으면 삽입 (upsert) |
| errors.tolerance | all | 실패해도 멈추지 않고 DLQ로 |
| errors.retry.timeout | 300000 (5분) | 5분 동안 재시도 |
| errors.deadletterqueue.topic.name | `scenespot.dlq` | DLQ |
| errors.deadletterqueue.topic.replication.factor | 3 (test 1) | DLQ를 Connect가 만들 때의 RF |
| errors.deadletterqueue.context.headers.enable | true | 실패 원인을 헤더에 기록 |
| errors.log.enable | true | Connect 로그에도 남김 |

### 6-3. Offset commit

1. task가 메시지를 묶어(batch) MongoDB에 upsert 한다.
2. 성공하면 consumer group offset을 commit 한다.
3. commit 전에 Connect가 죽으면 재시작 후 마지막 commit 다음부터 다시 읽는다. 일부는 두 번 쓰이지만 `_id` 기준 upsert라 **중복 문서가 생기지 않는다**.

예: `raw.tmdb.providers`는 매일 같은 `_id`로 다시 보내므로 topic 메시지 수는 계속 늘지만(7일 뒤 삭제), MongoDB 문서 수는 작품 수(2,943)로 그대로다.

## 7. 실패 처리

| 상황 | 동작 | 기록 | 후속 조치 |
|---|---|---|---|
| 수집기가 API 호출·CSV 읽기 실패 | Kafka에 안 보냄 | 수집기 로그 (결과 요약 JSON, 종료 코드 1) | 수집 파트가 수집기 재실행. cron 작업이면 정제기는 돌지 않는다 |
| broker 1대 장애 | 스웜: 나머지 2대로 계속 (min.insync.replicas=2) / test: broker가 1대라 쓰기 전부 실패 | Grafana 알림 / 수집기 로그 | 적재 파트가 broker 복구 |
| broker 2대 장애 (스웜) | producer 쓰기 실패 (acks=all) | 수집기 로그 (`failed` 건수) | broker 복구 후 수집기 재실행 |
| MongoDB 잠시 장애 | Connect가 5분 retry | Connect 로그 | 5분 안에 복구되면 자동 처리 |
| 5분 지나도 실패, JSON 깨짐 등 | `scenespot.dlq`로 이동 | DLQ 헤더 | Slack 알림 → 적재 파트 원인 확인 → 데이터 문제면 수집 파트 재수집 |
| Connect 장애 | 메시지는 topic에 7일 보관 | consumer lag 증가 | Connect 재시작 시 commit된 offset부터 이어서 적재 |

실행 기록과 DLQ의 차이: **수집기 로그 요약·정제기 etl_log는 실행 1회당 결과 1건**, **DLQ는 MongoDB에 적재 못 한 메시지 원본**이다.

## 8. 모니터링

| 지표 | 확인 방법 | 알림 (스웜, VM5) |
|---|---|---|
| consumer lag | kafka-exporter → Prometheus → Grafana (`connect-scenespot-mongo-sink` group). test 서버는 9장 명령 | lag이 10분 이상 계속 증가 |
| DLQ 메시지 수 | `scenespot.dlq` offset 증가 | 1건이라도 들어오면 Slack |
| broker 상태 | under-replicated partition 수 | 0이 아니면 알림 |
| Connect task 상태 | REST `GET /connectors/scenespot-mongo-sink/status` | task가 FAILED면 알림 |

### test 서버 현재 상태 (2026-12-10 18시 확인)

| 항목 | 값 |
|---|---|
| connector / task | RUNNING / 3개 모두 RUNNING |
| consumer lag | 0 (모든 partition) |
| DLQ | 0건 |
| topic 누적 메시지 → MongoDB 문서 | kcisa 15,034 → 15,034 · kofa 13,761 → 13,761 · poi 201 → 201 · tmdb.search 3,273 → 3,273 · tmdb.detail 2,943 → 2,943 · tmdb.providers 5,884 (2회) → 2,943 · kmdb 900 → 900 |

## 9. 자주 쓰는 명령

`<kafka>`는 broker 컨테이너다. test 서버는 `p4-kafka-1`, 스웜은 `docker ps --filter name=kafka -q`로 찾은 ID. `<connect>`는 test 서버 `p4-kafka-connect-1`.

### topic 만들기

```bash
# [test 서버] ~/docker_project_team1/data/kafka
RF=1 bash topics.sh
# [스웜 Worker1] 같은 폴더
bash topics.sh
```

직접 하나씩 만들 때 (스웜 값):

```bash
docker exec <kafka> /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 \
  --create --topic raw.csv.kcisa --partitions 3 --replication-factor 3 \
  --config min.insync.replicas=2 --config retention.ms=604800000
```

### topic 확인

```bash
docker exec <kafka> /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker exec <kafka> /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe --topic raw.csv.kcisa
```

### topic별 누적 메시지 수

```bash
docker exec <kafka> /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092
```

### 메시지 몇 개 보기

```bash
docker exec <kafka> /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic raw.csv.kcisa --from-beginning --max-messages 3 --property print.key=true
```

### consumer lag 확인

```bash
docker exec <kafka> /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group connect-scenespot-mongo-sink
```

### DLQ 메시지와 실패 원인 보기

```bash
docker exec <kafka> /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic scenespot.dlq --from-beginning --timeout-ms 5000 --property print.headers=true --property print.key=true
```

### Connect 상태 확인

```bash
docker exec <connect> curl -s http://localhost:8083/connectors/scenespot-mongo-sink/status
```

## 10. 수집 실행과 일정 (test 서버)

| 작업 | 주기 | 명령 (`~/p4-compose`) |
|---|---|---|
| OTT 갱신 → 정제 | **매일 04:00 KST** (kevin crontab) | `jobs/daily_ott.sh` = `collector providers` → 성공하면 `refiner`. 겹치면 건너뜀(flock), 로그 `~/logs/scenespot/daily_ott.log` |
| 전체 수집 (CSV·TMDB·KMDb) → 정제 | 새 CSV가 나왔을 때 수동 | `docker compose -f compose.jobs.yml run --rm --pull never -T collector all </dev/null` 후 `... run --rm --pull never -T refiner </dev/null` |
| KMDb 이어 받기 | 하루 1,000건 한도 | `... run --rm --pull never -T -e KMDB_START=900 collector kmdb </dev/null` |

소요 시간 (2026-12-10 실측): `providers` 약 26분 (TMDB 6,214번 호출), 정제기 약 15초. ES 반영은 Monstache가 자동으로 한다.

