# 수집기 (collector)

CSV 3종과 TMDB·KMDb API 원본을 공통 껍데기 JSON으로 감싸 Kafka 토픽 7개에 보낸다. 한 번 돌고 끝나는 작업이다 (`compose.jobs.yml`).

```
collector/
├── Dockerfile
├── requirements.txt          confluent-kafka, requests (버전 고정)
├── data/                     CSV 원본 (이미지에 포함, 파일 이름만 영문으로 바꿈)
│   ├── kcisa.csv             한국문화정보원_미디어콘텐츠 영상 촬영지 데이터_20221125 (CP949, 15,034행)
│   ├── kofa.csv              한국영상자료원_영화 로케이션 촬영이력_20221130 (CP949, 13,761행)
│   └── poi.csv               국내 지역별 영화&드라마 촬영장소 및 시설 데이터(2026) (UTF-8 BOM, 201행)
└── collector/
    ├── __main__.py           실행 모드, 결과 요약 출력
    ├── common.py             설정값, 공통 껍데기, Kafka 전송
    ├── api.py                외부 API 호출 (초당 호출 수 제한, 재시도)
    ├── csv_sources.py        CSV 3종 → raw.csv.*
    ├── tmdb.py               TMDB 검색·상세·OTT → raw.tmdb.*
    └── kmdb.py               KMDb → raw.kmdb
```

## 실행 모드

| 모드 | 하는 일 | 언제 |
|---|---|---|
| `all` (기본) | csv → tmdb → kmdb | 처음 적재, CSV 갱신 시 |
| `csv` | CSV 3종만 | CSV만 다시 넣을 때 |
| `tmdb` | TMDB 검색 → 한국어 후보 전부 상세 → OTT | 작품 정보 갱신 |
| `kmdb` | KMDb 코드 조회(kofa) + 제목 검색(kcisa 영화) | 영화 정보 보강 |
| `providers` | TMDB OTT만 다시 보냄 | 하루 1회 |

```bash
# [test 서버] ~/p4-compose  (kafka 가 healthy 인지 먼저 확인)
docker compose -f compose.jobs.yml run --rm collector             # all
docker compose -f compose.jobs.yml run --rm collector providers   # 하루 1회 OTT
```

끝나면 결과 요약을 JSON 한 줄로 출력한다 (`sent`: 토픽별 보낸 건수, `failed`, `tmdb.errors` …). 전송·API 오류가 있으면 종료 코드 1.

## 메시지

| 토픽 | key = `_id` | `source` / `source_key` |
|---|---|---|
| raw.csv.kcisa | `kcisa:{연번}` | `kcisa` / 연번 |
| raw.csv.kofa | `kofa:{사건일련번호}` | `kofa` / 사건일련번호 |
| raw.csv.poi | `poi:{ID}` | `poi` / ID |
| raw.tmdb.search | `tmdb_search:{movie\|tv}:{정규화 제목}:{연도\|none}` | `tmdb` / `search:...` (+ `query`) |
| raw.tmdb.detail | `tmdb:{movie\|tv}:{id}` | `tmdb` / `{movie\|tv}:{id}` |
| raw.tmdb.providers | `tmdb_prov:{movie\|tv}:{id}` | `tmdb` / `prov:{movie\|tv}:{id}` |
| raw.kmdb | `kmdb:{DOCID}` | `kmdb` / DOCID |

값: `{"_id", "source", "source_key", "collected_at"(KST ISO), "payload"}`. payload는 CSV 한 행 / API 응답을 손대지 않고 그대로 둔다.

## TMDB 검색 규칙 (수집기는 고르지 않고 후보를 모은다)

| 출처 | 검색 |
|---|---|
| kcisa drama·show | `/search/tv` 제목 (910개 제목 중 drama 803, show 62) |
| kcisa movie | `/search/movie` 제목 (48개) |
| kcisa artist | 수집 안 함 (A1) |
| kofa | `/search/movie` 작품명 + 제작연도 (1,694개) |

- 결과에 `original_language = ko`가 없으면 차례로 다시 찾는다: 연도 빼고 → 시즌 표기 뺀 제목(`1박2일 시즌4` → `1박2일`) 또는 끝 숫자 뺀 제목(`보이스2` → `보이스`) → 괄호 앞/안 제목(`A-Teen (에이틴)` → `A-Teen`, `에이틴`). 찾은 검색은 모두 raw.tmdb.search에 남는다.
- 상세·OTT는 한국어 후보 **전부** (방식 A). 고르는 일은 정제기가 한다.
- 정제기가 수동 매칭(`manual`)으로 후보 밖 작품을 지정했으면 `TMDB_EXTRA_IDS=tv:123,movie:456`으로 함께 수집한다.

## 환경변수

| 이름 | 기본값 | 설명 |
|---|---|---|
| `KAFKA_BOOTSTRAP` | `kafka:9092` | |
| `TMDB_API_KEY` / `TMDB_API_KEY_FILE` | — | v3 키 또는 v4 읽기 토큰(`eyJ...`). `_FILE`은 도커 secret 경로 |
| `KMDB_API_KEY` / `KMDB_API_KEY_FILE` | — | KMDb ServiceKey |
| `TMDB_RPS` | 20 | TMDB 초당 호출 수 |
| `KMDB_RPS` | 5 | KMDb 초당 호출 수 |
| `KMDB_MAX_CALLS` | 900 | 한 번에 보낼 KMDb 요청 수. 개발계정 하루 한도 1,000건보다 작게. 0이면 전부. 한도 초과(오류코드 22)가 오면 그 자리에서 멈춘다 |
| `KMDB_START` | 0 | 이어서 할 위치. 결과 요약의 `kmdb.next_start` 값을 다음 날 넣는다 |
| `TMDB_EXTRA_IDS` | — | 수동 매칭 작품 |
| `LIMIT_TITLES` | 0 | 시험용: 앞의 N개 제목만 |
| `DRY_RUN_FILE` | — | 시험용: Kafka 대신 이 파일에 기록 |

키 값은 저장소에 올리지 않는다. test 서버는 `~/p4-compose/.env`에 이름만 맞춰 넣는다.

`compose.jobs.yml`의 collector `environment:`에 넣을 것 (TODO 자리):

```yaml
      KAFKA_BOOTSTRAP: "kafka:9092"
      TMDB_API_KEY: ${TMDB_API_KEY}
      KMDB_API_KEY: ${KMDB_API_KEY}
      KMDB_START: ${KMDB_START:-0}
```

## 호출량 (전체 수집 1회)

| API | 호출 | 비고 |
|---|---|---|
| TMDB 검색 | 약 2,600 + 재검색 | 제목 2,604개 |
| TMDB 상세·OTT | 한국어 후보 수 × 2 | 일일 한도 없음. 20/s면 수 분 |
| KMDb | 1,742 (코드 1,694 + 제목 48) | 개발계정 하루 1,000건 한도 → 900건씩 2일 (1일차 `KMDB_START=0`, 2일차 `KMDB_START=900`) |

## 상태를 저장하지 않는 이유

OTT 하루 1회 갱신 대상(상세를 받은 작품 목록)을 파일·볼륨에 두지 않고 매번 검색으로 다시 만든다. `run --rm` 작업이라 컨테이너가 남지 않고, 팀 규칙상 앱 컨테이너는 `/DATA`를 쓰지 않으며 새 볼륨은 스웜 워커에도 맞춰야 하기 때문이다. 검색 2,600건이 더 들지만 TMDB는 일일 한도가 없다. 검색 결과는 providers 모드에서 Kafka로 보내지 않는다 (정제기가 매일 다시 매칭하지 않게).
