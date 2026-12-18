# 정제기 (refiner)

MongoDB `scenespot_raw`(수집 원본)를 읽어서 MariaDB `scenespot`(서비스 19개 테이블)와 MongoDB `scenespot_search`(검색용 문서)를 채우는 **한 번 돌고 끝나는 작업**이다.
외부 API와 Kafka는 쓰지 않는다 (방식 A: 상세·OTT는 수집기가 이미 받아 둠). 여러 번 돌려도 결과가 같다 (키 기준으로 갱신).

```
수집기 → Kafka → Kafka Connect → Mongo scenespot_raw → [정제기] → MariaDB scenespot
                                                              └→ Mongo scenespot_search → Monstache → ES
```

## 실행 (test 서버, `~/p4-compose`)

```bash
docker compose -f compose.jobs.yml run --rm --pull never -T refiner </dev/null
```

* 끝나면 요약 JSON 한 줄을 출력한다. 성공하면 종료 코드 0, 실패하면 1.
* 실행 기록은 MariaDB `etl_log`에 `job='refine'` 행으로 남는다 (running → success/fail).
* 수집(csv·tmdb·kmdb)이 끝난 뒤에 돌린다. 매일 OTT만 다시 받은 날(`collector providers`)에도 다시 돌리면 된다.

## 환경 변수

| 이름 | 기본값 | 설명 |
|---|---|---|
| `MARIADB_HOST` / `MARIADB_PORT` / `MARIADB_DATABASE` | `mariadb` / `3306` / `scenespot` | |
| `MARIADB_USER`, `MARIADB_PASSWORD` (또는 `_FILE`) | | 비밀값은 .env·secret 으로만 넣는다 |
| `MONGO_URI` (또는 `MONGO_URI_FILE`) | | replicaSet 주소 |
| `RAW_DB` / `SEARCH_DB` | `scenespot_raw` / `scenespot_search` | |
| `REGION_CSV` | 이미지 안 `data/region_sgg.csv` | 시군구 기준표 |

## 단계 (단계마다 commit)

1. **시군구**: `data/region_sgg.csv`(2026 행정구역, 256개)를 `region_sgg`에 넣는다.
2. **작품 매칭**: kcisa(제목·미디어타입)와 kofa(영화작품코드)를 TMDB 검색 결과·KMDb와 맞춘다.
   * TMDB: 한국어 작품만, 정규화한 제목이 같고 TMDB 연도 − 출처 연도가 −1 ~ +3 이내여야 하며(출처는 제작연도라 개봉이 늦음), 드라마·예능은 애니·키즈 장르를 뺀다. 후보가 하나면 `matched`, 1등 인기도가 2등의 5배 이상이면 `matched`, 아니면 1등에 연결하고 `multiple`, 없으면 `not_found`.
   * 시즌 표기("1박2일 시즌4")는 시즌 번호를 떼어 같은 작품에 연결하고, 시즌은 `content_source`에 남긴다.
   * 검색 문서는 수집기와 같은 순서(`search_tries`: 제목+연도 → 다른 표기 → 앞부분 넓게)로 찾고, **제목이 맞는 한국어 결과가 있는 첫 문서**를 쓴다. 부제만 다른 후보(화양연화 ↔ 화양연화 - 삶이 …)는 `multiple`(확인 필요)로 남긴다. 규칙은 `collector/tmdb.py`와 글자 그대로 같아야 한다 (DB_설계.md '검색 순서').
   * KMDb는 kofa 코드로 찾고, kcisa 영화는 제목 + 대한민국 + 제작연도 기준 같은 규칙(−1 ~ +3)으로 하나만 나올 때 쓴다. TMDB에 없는 값만 채운다.
   * `match_status='manual'`인 행은 건드리지 않는다 (사람이 고친 값 보호).
   * 매칭표 키: kofa는 영화작품코드, kcisa는 `tv:제목` / `movie:제목` (영화 「괴물」과 드라마 「괴물」을 구분).
   * 이번 원본에 없는 출처 행은 지우고(manual 제외), 어느 출처에도 연결되지 않은 작품은 `in_service=0`으로 서비스에서 뺀다.
3. **작품·장르·출연**: `content`, `genre`, `content_genre`, `person`, `content_cast`. 출연은 순서대로 상위 10명.
4. **OTT**: TMDB의 한국(KR) 제공처로 `content_provider`를 작품마다 지우고 다시 넣는다. `ott_provider.is_main`은 주요 OTT 목록 기준.
5. **장소**: poi(랜드마크) → kofa → kcisa 순서. kcisa 장소가 이미 kofa/poi 로 있으면(이름+주소가 같거나, 공백·괄호를 뺀 이름이 같고 좌표가 약 110m 안) 새 행을 만들지 않고 그 행에 연결한다. 같은 키에 kofa 와 poi 가 함께 있으면 kofa 를 우선하고, 번호 없는 기존 kcisa 행과도 같은 기준(공백·괄호를 뺀 이름 + 좌표 110m)으로 알아봐서 주소 표기만 다른 같은 장소를 새로 만들지 않는다. 같은 순위 후보가 둘 이상이면 애매하므로 붙이지 않는다. 좌표가 한국 범위(위도 30~45, 경도 120~135)를 벗어나면 버린다.
6. **작품-장소**: `content_location`을 `source_key`(`kofa:사건일련번호`, `kcisa:연번`) 기준으로 갱신. 회차는 "6회", "1화"에서 뽑는다.
7. **검색용 문서**: `search_content`, `search_location`을 통째로 다시 쓰고, 없어진 문서는 지운다.

## 주소 → 시군구

kcisa·kofa 주소는 2022년 기준이라 2026 기준표와 이름이 다르다.

* 옛 시도 이름 → 새 이름: 강원도 → 강원특별자치도, 전라북도 → 전북특별자치도, 전라남도·광주광역시 → 전남광주통합특별시
* 옛 시군구 이름: 인천 남구 → 미추홀구
* 나뉜 곳은 주소의 동·읍·면 이름으로 고른다:
  * 인천 중구 → 영종구 또는 제물포구
  * 인천 동구 → 제물포구
  * 인천 서구 → 검단구 또는 서해구
  * 부천시, 화성시 → 일반구
* 세종은 시군구가 하나뿐이라 시도만 맞으면 된다.
* 도로명만 있어 구를 못 고르면(예: "부천시 신흥로 140"), 같은 시의 구들 중 **2km 안에서 가장 가까운 장소의 구**를 쓴다. 그래도 없으면 `sgg_code`는 NULL.
* PC 시험 기준으로 주소만으로 못 찾은 건수는 kcisa 92/13,072, kofa 13/13,761 이다 (좌표 보정 전).

## 이미지 빌드 (test 서버에서만, Harbor push 안 함)

```bash
cd ~/docker_project_team1/data/refiner
docker build -t harbor.internal:8443/p4/refiner:v0.1.0 .
```
