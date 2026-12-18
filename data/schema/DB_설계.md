# SceneSpot DB 설계

## 1. 적용한 결정

이전 프로젝트(이거더봐유) 기능 중 이번에 구현하는 것은 찜 기능뿐이다. 날씨별 추천, 숨은 명작 발굴기, 검색 실패 관리, 예정작은 구현하지 않는다.


| # | 결정 |
|---|---|
| A1 | `artist`는 MongoDB 원본에만 두고 MariaDB에는 넣지 않음 |
| A2 | `show`(예능) 포함. TMDB 매칭 실패 시 포스터 없이 제목만 사용 |
| A3 | 지역별 CSV는 `location.is_landmark = 1` 촬영 명소 레이어. 작품과 연결하지 않음 |
| A4 | 시즌은 TMDB 작품 하나로 묶고 `season_no`로 구분 |
| B1 | 작품 키는 자체 `content_id`. `tmdb_type`+`tmdb_id`, `kmdb_id`는 별도 컬럼 |
| B1-1 | 팀 README의 ID 규칙(`{source}:{type}:{source_id}`, MariaDB PK = Mongo `_id` = ES `_id`) 중 "세 저장소가 같은 값으로 찾기"는 지키고, 작품·장소 값만 숫자로 한다 (2026-12-09 확정). 작품 하나가 여러 출처(kcisa·kofa·TMDB·KMDb)를 합친 결과라 출처 하나로 키를 정할 수 없고, TMDB에 없는 예능도 있기 때문. MongoDB 원본 `_id`는 README 규칙 그대로 (`kcisa:1`, `tmdb:tv:96162`) |
| B2 | 장소(`location`)와 작품-장소(`content_location`) N:M 분리 |
| B3 | 원본 행 키 `출처:행번호`를 MongoDB `_id`, Kafka 메시지 키, `content_location.source_key`로 공통 사용 |
| C1 | 수집기에서 CP949 → UTF-8 변환 후 Kafka 전송 |
| C3 | 수집기는 TMDB 검색 후보를 그대로 저장, 정제기가 하나를 고름 |
| C3-1 | 상세·OTT는 수집기가 후보 전부 미리 수집 (방식 A). 정제기는 외부 API를 호출하지 않고 MongoDB 원본만 읽음 |
| E1 | 백엔드 연동 (2026-12-09): 로그인 ID는 `app_users.email`, 방문 인증은 `location_visit.distance_m` + 하루 1회 UNIQUE, 장소 사진·설명은 수집하지 않음(화면 기본 표시), 작품 종류는 drama/show/movie 3종 그대로 내보냄(화면에 "예능" 표시 추가), `location (lat, lng)` 인덱스 추가 |
| C5 | 포스터는 경로만 저장 |
| C7 | 매칭 상태는 `content_source.match_status`. `manual`은 정제기가 덮어쓰지 않음 |
| C8 | OTT 제공처는 하루 1회 `raw.tmdb.providers`로 재수집 |
| D1~D3 | 토픽 1개 = 컬렉션 1개, 공통 껍데기, `_id` 기준 upsert |

## 2. 전체 흐름

```
CSV 3종 ─┐
TMDB ────┼─ 수집기 ─▶ Kafka(raw.*) ─▶ Kafka Connect ─▶ MongoDB scenespot_raw ─▶ 정제기 ─┬▶ MariaDB scenespot
KMDb ────┘   (UTF-8 변환, 키 부여)        (적재)            (원본 그대로)              (매칭·정규화) └▶ MongoDB scenespot_search ─▶ Monstache ─▶ Elasticsearch
수집기·정제기 실행 결과 ─▶ MariaDB etl_log / Connect 적재 실패 ─▶ DLQ 토픽
```

## 3. MongoDB `scenespot_raw` (원본)

| 컬렉션 | 토픽 | `_id` | payload |
|---|---|---|---|
| raw_kcisa | raw.csv.kcisa | `kcisa:{연번}` | 문화정보원 CSV 한 행 |
| raw_kofa | raw.csv.kofa | `kofa:{사건일련번호}` | 영상자료원 CSV 한 행 |
| raw_poi | raw.csv.poi | `poi:{ID}` | 지역별 CSV 한 행 |
| raw_tmdb_search | raw.tmdb.search | `tmdb_search:{movie\|tv}:{정규화 제목}:{연도\|none}` | TMDB 검색 응답 전체 |
| raw_tmdb_detail | raw.tmdb.detail | `tmdb:{movie\|tv}:{TMDB id}` | 상세 + credits + videos (`append_to_response=credits,videos`) |
| raw_tmdb_providers | raw.tmdb.providers | `tmdb_prov:{movie\|tv}:{TMDB id}` | `/{movie\|tv}/{id}/watch/providers` 응답 전체 (전 국가) |
| raw_kmdb | raw.kmdb | `kmdb:{영화작품코드}` | KMDb 응답의 작품 1건 |

공통 문서 형식:

```json
{
  "_id": "kofa:K17686-A-011",
  "source": "kofa",
  "source_key": "K17686-A-011",
  "collected_at": "2026-12-08T10:00:00+09:00",
  "payload": { "사건일련번호": "K17686-A-011", "촬영장소명": "용인경찰체력단련장(구 용인경찰대학교)", "...": "..." }
}
```

`raw_tmdb_search`만 검색 조건을 `query`에 같이 둔다:

```json
{
  "_id": "tmdb_search:tv:이태원클라쓰:none",
  "source": "tmdb",
  "source_key": "search:tv:이태원클라쓰:none",
  "collected_at": "2026-12-08T10:05:00+09:00",
  "query": { "title": "이태원 클라쓰", "year": null, "media_type": "tv", "from": "kcisa" },
  "payload": { "page": 1, "results": [ { "id": 96162, "name": "이태원 클라쓰", "original_language": "ko" } ] }
}
```

정규화 제목: 공백·특수문자 제거, 소문자. 같은 제목이 여러 CSV 행에 나와도 검색은 한 번만 한다.

## 3-1. MongoDB `scenespot_search` (검색용, ES 방법 A)

정제기가 MariaDB에 쓸 때 같이 만든다. Monstache는 이 DB만 감시해서 Elasticsearch로 보낸다. 원본 `scenespot_raw`는 ES로 가지 않는다.

| 컬렉션 | `_id` | 주요 필드 | ES 인덱스 |
|---|---|---|---|
| search_content | content_id | title, original_title, content_type, release_year, genres[], cast[], ott[], poster_path, kmdb_poster_url, location_count, popularity, updated_at | content (nori) |
| search_location | location_id | name, category, is_landmark, address_road, sido_short, sgg_name, location(GeoJSON Point), contents[{content_id, title}], updated_at | location (geo_point, nori) |

Monstache 설정: `namespace-regex = '^scenespot_search\\.(search_content|search_location)$'`

## 4. MariaDB `scenespot` (서비스)

| 구분 | 테이블 | 설명 |
|---|---|---|
| 지역 | region_sgg | 시군구 기준표 (현재 행정구역 코드 5자리) |
| 작품 | content | 작품 본체 (자체 키 + TMDB/KMDb 키) |
| | content_source | 출처 제목 → 작품 매칭표, 시즌 번호, 매칭 상태 |
| | genre / content_genre | 장르 |
| | person / content_cast | 인물 / 작품별 출연진 |
| | ott_provider / content_provider | OTT 제공처 |
| 촬영지 | location | 장소 (좌표, 주소, 영업 정보, POINT 공간 인덱스, 위경도 범위 인덱스) |
| | content_location | 작품-장소 연결 (회차, 장면 설명, 원본 행 키) |
| 회원·행동 | app_users | 회원 (로그인 ID = email) |
| | user_ott / user_genre | 구독 OTT / 선호 장르 |
| | wishlist_content / wishlist_location | 작품 찜 / 장소 찜 |
| | location_visit | 다녀온 곳 (방문 인증 거리, 같은 장소 하루 1회) |
| | click_events | 행동 로그 |
| 운영 | etl_log | 수집·정제 실행 기록 |

관계:

```
region_sgg 1─N location 1─N content_location N─1 content 1─N content_source
                                                       ├─N content_genre N─1 genre
                                                       ├─N content_cast N─1 person
                                                       └─N content_provider N─1 ott_provider
app_users 1─N wishlist_content / wishlist_location / location_visit
app_users 1─N user_ott N─1 ott_provider
app_users 1─N user_genre N─1 genre
```

### 원본 → 테이블

| 원본 | 들어가는 테이블 |
|---|---|
| raw_kcisa (drama·show·movie) | content_source(kcisa, 제목), location, content_location |
| raw_kcisa (artist) | 넣지 않음 |
| raw_kofa | content_source(kofa, 영화작품코드), location(kofa_place_no), content_location |
| raw_poi | location (is_landmark = 1, poi_id) |
| raw_tmdb_detail | content, content_genre, person, content_cast |
| raw_tmdb_providers | content_provider, ott_provider, content.watch_link |
| raw_kmdb | content (kmdb_id, 개봉일·감독·줄거리·포스터 보강), content_genre (장르 번호 변환), person (kmdb_person_id), content_cast (한글 배역명) |

### 자주 쓸 쿼리

```sql
-- 작품의 촬영지 (회차순)
SELECT cl.season_no, cl.episode_no, l.name, l.category, l.lat, l.lng, cl.scene_desc
FROM content_location cl JOIN location l USING (location_id)
WHERE cl.content_id = ? ORDER BY cl.season_no, cl.episode_no;

-- 지역별 촬영지 수
SELECT r.sido_short, COUNT(DISTINCT l.location_id) AS n
FROM location l JOIN region_sgg r USING (sgg_code)
WHERE l.is_landmark = 0 GROUP BY r.sido_short ORDER BY n DESC;

-- 같은 작품의 다른 촬영지와 거리 (m)
SELECT l2.name, ROUND(ST_Distance_Sphere(l1.geo, l2.geo)) AS dist_m
FROM location l1
JOIN content_location c1 ON c1.location_id = l1.location_id
JOIN content_location c2 ON c2.content_id = c1.content_id AND c2.location_id <> l1.location_id
JOIN location l2 ON l2.location_id = c2.location_id
WHERE l1.location_id = ? AND c1.content_id = ?
ORDER BY dist_m;
```

### 정규화

- 1~3정규형 기준. 한 칸 여러 값(구독 OTT, 선호 장르)은 `user_ott`, `user_genre`로, 배우 정보 중복은 `person`으로 분리.
- 의도적 반정규화: `content.release_year`(연도만 있는 영화), `location.lat/lng`와 `geo`(지도 API용 / 공간 인덱스용), `content_location.source`(출처별 조회).
- `click_events`는 조인은 되지만 FK 없음. 로그는 원본이 지워져도 남고, 대량 입력 속도를 지키기 위함.

### 지도·좌표 (테이블 없음)

| 대상 | DB 반영 |
| --- | --- |
| 카카오맵 JS SDK | 화면에서 지도를 그리는 용도. `location.lat`, `lng`를 읽어 핀을 찍는다. 수집·저장하는 데이터 없음 |
| V-World 지오코더 | 이용약관상 결과를 DB에 저장할 수 없어 수집 대상에서 제외. 좌표 오류 6건 확인용 |
| 시군구 코드 | 지오코더 없이 채운다. poi는 `LEGALDONG_CD` 앞 5자리, kofa는 `시도`+`시군구`, kcisa는 `주소` 앞부분을 `region_sgg` 이름과 맞춘다 |

## 5. TMDB 실제 응답 기준 정리 (2026-12-07 확인)

확인한 응답: 이태원 클라쓰 검색·상세(tv 96162), 런닝맨 검색, 기생충 검색·상세(movie 496243), 만추(1966) 검색.

### 수집기 호출

| 단계 | 호출 | 토픽 |
|---|---|---|
| 검색 | `/search/{movie\|tv}?query=&year=&language=ko-KR` (영화는 `year`, TV는 `first_air_date_year`) | raw.tmdb.search |
| 상세 | `/{movie\|tv}/{id}?language=ko-KR&append_to_response=credits,videos` | raw.tmdb.detail |
| OTT | `/{movie\|tv}/{id}/watch/providers` (하루 1회) | raw.tmdb.providers |

상세에 `watch/providers`를 붙이지 않는다. 전 국가(약 120개) 목록이라 상세 문서가 커지고, OTT는 따로 매일 갱신하기 때문이다.

### 상세·OTT 수집 범위 (방식 A, 2026-12-09 결정)

수집기는 정제기가 어떤 후보를 고를지 모르는 상태에서, 검색 후보의 상세를 **미리 전부** 가져온다.

```
수집기: 검색 → 후보 중 original_language=ko 전부 상세·OTT 호출 ─▶ Kafka ─▶ MongoDB raw
정제기: 후보 중 1건을 골라 그 작품의 상세·OTT만 MariaDB에 반영 (나머지는 원본에만 남음)
```

| 항목 | 내용 |
|---|---|
| 상세 호출 대상 | 검색 후보 중 `original_language = ko`인 것 전부. 나머지 조건(제목·연도·장르)은 정제기만 판단 |
| OTT 매일 재수집 대상 | 수집기가 상세를 받은 tmdb_id 전부. 목록을 저장하지 않고 매일 검색을 다시 해서 만든다 (검색 결과는 Kafka로 보내지 않음). `run --rm` 작업이고 앱 컨테이너는 `/DATA`·새 볼륨을 쓰지 않는 팀 규칙 때문 (2026-12-09 수집기 구현 시 변경) |
| 정제기 | 외부 API 호출 없음 → 정제기용 외부 네트워크 불필요 |
| 수집기 | MariaDB에 연결하지 않음 → 수집기용 DB 계정 불필요 |
| 수동 매칭(`manual`) | 후보에 없던 tmdb_id를 지정하면 상세가 없으므로, 그 tmdb_id를 수집기 목록에 넣고 한 번 더 수집 |

선택 이유: 쓰지 않는 후보까지 받아 호출량은 약 1~2배 늘지만, TMDB는 일일 한도가 없고 상세 1건이 수십 KB라 부담이 작다. 대신 수집기 → 정제기 한 방향으로 끝나고 DB 변경·계정 추가가 없다.

비교한 방식 B: 정제기가 고른 뒤 수집기가 MariaDB를 읽어 고른 작품만 상세 수집. 호출은 적지만 `content.detail_synced_at` 컬럼과 수집기 읽기 계정이 필요하고, 수집기 → 정제기를 두 번 거쳐야 완성된다. 데이터가 크게 늘면 B로 바꾼다.

### 정제기 매핑

| TMDB 필드 | movie | tv | MariaDB |
|---|---|---|---|
| 제목 | `title` | `name` | content.title |
| 원제 | `original_title` | `original_name` | content.original_title |
| 날짜 | `release_date` | `first_air_date` | content.release_date, release_year (`""`면 NULL) |
| 상영시간 | `runtime` | `episode_run_time[0]`, 비었으면 `last_episode_to_air.runtime` | content.runtime |
| 시즌 수 | - | `number_of_seasons` | content.number_of_seasons |
| 감독 | `credits.crew[job=Director]` 첫 번째 | `created_by[0]`, 없으면 crew Director | content.director |
| 예고편 | `videos.results` 중 site=YouTube, type=Trailer, official=true, 최신 | 같음 | content.trailer_key |
| 장르 | `genres[].id/name` | 같음 | genre, content_genre |
| 출연진 | `credits.cast` 중 `order` 0~9 | 같음 | person (tmdb_person_id=id, name, profile_path), content_cast (ord=order, character_name) |
| 포스터 등 | `poster_path`, `backdrop_path`(null 가능), `vote_average`, `popularity`, `overview` | 같음 | content 같은 이름 컬럼 |
| OTT | `results.KR.{flatrate,rent,buy,ads,free}[]` | 같음 | content_provider, ott_provider |
| OTT 링크 | `results.KR.link` | 같음 | content.watch_link |

- `results.KR`가 없으면 그 작품의 content_provider를 비운다.
- `watch_link`는 OTT 직접 링크가 아니라 TMDB 안내 페이지다. 데이터 출처가 JustWatch라 화면에 "JustWatch 제공" 표기를 같이 둔다.
- 배우 배역명(`character`)은 `language=ko-KR`이어도 영문 표기로 온다.
- `credits.cast`는 기생충 85명, crew 150명 이상이라 상위 10명만 넣고 나머지는 MongoDB에만 둔다.

### 검색 순서 (수집기·정제기 같은 규칙: collector/tmdb.py, refiner/matching.py `search_tries`)

제목이 맞는 한국어 결과가 나오는 첫 검색을 쓴다 (2026-12-10부터. 예전에는 한국어 결과만 있으면 제목이 달라도 멈췄다).

| 순서 | 검색어 | 예 | 같은 작품으로 보는 제목 |
|---|---|---|---|
| 1 | 출처 제목 + 연도 → 연도 없이 | 기생충 2019 | 출처 제목 |
| 2 | 다른 표기: 시즌·끝 숫자, 끝 연도, 방송사, 괄호 안팎 | 검법남녀 2 → 검법남녀, 하백의 신부 2017 → 하백의 신부, MBC파워매거진 → 파워매거진, 곡성(哭聲) → 곡성, 엄마없는 하늘아래(속) → 속 엄마없는 하늘아래 (괄호가 '속'이면 떼지 않음: 떼면 1편과 섞임) | 출처 제목 + 그 표기 |
| 3 | 앞부분 넓게 (최대 4번) | 식객허영만의백반기행 → 식객허, 식객 / 니 부모 얼굴이 보고싶다 → 니 부모 얼굴이 | 출처 제목 + 2번 표기 전부 (띄어쓰기는 정규화로 무시) |

TMDB 는 띄어쓰기가 다르면 0건이라 3번이 필요하다. 넓게 찾은 결과는 제목 전체(정규화)가 같을 때만 쓴다.

### 검색 후보 고르기 (정제기)

1. `original_language = ko`
2. 정규화 제목이 위 '같은 작품으로 보는 제목'과 같음 (`name`/`title` 또는 `original_*`). 전체가 같은 후보가 없을 때만 부제(`:`, ` - `)를 뗀 앞부분을 비교하고, 이렇게 붙은 것은 `multiple`(확인 필요)로 남긴다 (예: 화양연화 ↔ 화양연화 - 삶이 꽃이 되는 순간)
3. 출처에 연도가 있으면 TMDB 연도 − 출처 연도가 −1 ~ +3 (출처 연도는 제작연도라 개봉·방영이 1~3년 늦는 경우가 많음. 2026-12-10에 ±1에서 바꿈)
4. 예능·드라마는 장르 16(애니메이션), 10762(키즈) 제외
5. 남은 후보가 1개면 `matched`. 여러 개면 `popularity` 1위가 2위의 5배 이상일 때 `matched`, 아니면 `multiple`
6. 0개면 `not_found`

예: 런닝맨 검색은 같은 제목 4건이 온다. 1~4번 조건으로 예능 런닝맨(33238, popularity 595)과 2건이 남고, 33238의 popularity가 압도적이라 `matched`.

| 응답 특이점 | 처리 |
|---|---|
| `first_air_date: ""` (빈 문자열) | NULL |
| `origin_country: []` | 1번 조건(`original_language`)으로 판단 |
| `backdrop_path: null` (만추) | NULL 그대로 |
| `softcore` 필드 (문서에 없음) | 사용 안 함, 원본에만 보관 |
| 1966년 만추도 TMDB에 있음 | 그래도 KMDb로 한국 영화 정보 보강 |

### 수집기 실제 호출 시험 (2026-12-09, 제목 20개 + KMDb 5건)

| 확인한 것 | 결과 | 정제기 처리 |
|---|---|---|
| 호출·오류 | TMDB 55회, KMDb 5회, 오류 0 | — |
| 메시지 크기 | 상세 최대 41KB(1987), OTT 최대 31KB(130개국) | 1MB 한도와 거리 멂 |
| 시즌 제목 | `1박2일 시즌1`·`시즌4` 검색 0건 → `1박2일`로 다시 찾아 후보 2개(30801, 208960) | `content_source.season_no`에 시즌 번호, 작품은 30801 하나로 |
| TV 장르 이름 | `ko-KR`이어도 TV 전용 장르는 영문 (`Sci-Fi & Fantasy` 10765, `Reality` 10764, `Talk` 10767, `Action & Adventure` 10759, `War & Politics` 10768) | `genre.name`을 한글로 바꿔 넣는다 (SF·판타지, 리얼리티, 토크, 액션·모험, 전쟁·정치) |
| 배우 이름 | 대부분 한글, 일부 영문 (`No Eul`) | 그대로 |
| 예고편 | 17건 중 YouTube Trailer 있는 작품 5건 | 없으면 `trailer_key` NULL |
| OTT | 17건 중 KR 있음 13건, 없음 4건 (`results` 비어 있는 작품도 있음) | KR 없으면 content_provider 비움 |
| 방송사 이름 붙은 예능 | `2TV생생정보` 등 4개 제목은 0건 | 수집기가 `생생정보`로 다시 찾음 (제목 변형) |
| KMDb `A`코드 | kofa의 `A03058` 같은 코드도 `movieId=A`로 조회됨. 장르가 `지역`, `인권`, `뮤직`, `동성애`, `인물`처럼 아래 표에 없는 값 | 표에 없는 장르는 넣지 않고 etl_log에 남김 (기존 규칙) |
| KMDb 제목 | 앞 공백 있음 (`' 송환'`) | trim (기존 규칙) |

## 5-1. KMDb 실제 응답 기준 정리 (2026-12-08 확인: K17686 내안의 그놈, K01418 만추, 제목 "만추" 검색)

### 수집기 호출

| 용도 | 요청 | 토픽 |
|---|---|---|
| 코드로 1건 (kofa CSV의 영화작품코드) | `search_json2.jsp?collection=kmdb_new2&detail=Y&movieId=K&movieSeq=17686&ServiceKey=` | raw.kmdb |
| 제목 검색 (kcisa 영화) | `...&title=만추&listCount=10` | raw.kmdb (결과 `Result` 배열의 작품마다 1건씩) |

응답 구조: `Data[0].Result[]` 안에 작품. 작품 1건 필드 47개, 큰 작품(K17686)은 약 89KB.

### 정제기 매핑

| 화면 항목 | KMDb 필드 | 테이블.컬럼 | 처리 |
|---|---|---|---|
| 작품 키 | `DOCID` (`movieId`+`movieSeq`) | content.kmdb_id | `K17686`, 외국 영화는 `F41631` |
| 제목 | `title` | content.title | 앞뒤 공백 제거. 검색 결과는 강조 표시 ` !HS `, ` !HE ` 제거 |
| 제작연도 | `prodYear` | content.release_year | |
| 개봉일 | `repRlsDate` (`YYYYMMDD`) | content.release_date | `""`이면 NULL |
| 감독 | `directors.director[0].directorNm` | content.director | |
| 줄거리 | `plots.plot[]` 중 `plotLang="한국어"` | content.overview | TMDB 줄거리가 없을 때만 |
| 상영시간 | `runtime` (문자열) | content.runtime | 숫자로 변환 |
| 포스터 | `posters` (`|` 구분 URL) | content.kmdb_poster_url | 첫 번째 URL. TMDB 포스터가 없을 때만 화면에 사용 |
| 장르 | `genre` (`,` 구분, 예: `판타지,코메디`) | content_genre | 아래 표로 TMDB 장르 번호로 바꿈 |
| 출연진 | `staffs.staff[]` 중 `staffRoleGroup="출연"` 앞 10명 | person (kmdb_person_id=staffId, name=staffNm), content_cast (ord, character_name=staffRole) | `staffId`가 `""`이면 kmdb_person_id NULL. 배역명이 한글로 옴 |

KMDb 장르 → TMDB 장르 번호 (genre 테이블은 TMDB 번호 기준):

| KMDb | TMDB | KMDb | TMDB |
|---|---|---|---|
| 드라마 | 18 | 범죄 | 80 |
| 멜로/로맨스, 멜로드라마 | 10749 | 공포(호러) | 27 |
| 코메디 | 35 | 스릴러 | 53 |
| 판타지 | 14 | SF | 878 |
| 액션 | 28 | 전쟁 | 10752 |
| 어드벤처 | 12 | 미스터리 | 9648 |
| 가족 | 10751 | 애니메이션 | 16 |
| 다큐멘터리 | 99 | 역사 | 36 |

표에 없는 장르가 나오면 넣지 않고 etl_log.message에 남긴다.

원본에만 두는 필드: `actors`(출연 전체, 178명까지 있음), `staffs`의 출연 외 스태프, `keywords`, `rating`, `fLocation`(촬영지 자유 텍스트), `Awards1/2`, `stlls`, `company`, `nation`.

### 검색 후보 고르기 (정제기)

| 출처 | 방법 |
|---|---|
| kofa | CSV의 영화작품코드로 `movieId`·`movieSeq` 직접 조회. 후보 고르기 없음 |
| kcisa (영화) | 제목 검색. 제목 강조 표시 제거 후 완전히 같은 것 + `nation="대한민국"` + TMDB 연도와 `prodYear` 일치. 그래도 여러 개면 `match_status='multiple'` |
| kcisa (드라마·예능) | KMDb는 영화만 있음. 조회하지 않음 |

KMDb는 `detail=Y`라 검색 결과에 상세가 이미 들어 있다. TMDB처럼 상세를 따로 호출하지 않으므로 방식 A와 같은 구조다.

"만추" 검색: 6건 (1966 이만희, 1981 김수용, 2010 김태용, 2018 단편 17분, 대만 영화 "소림 만추" 등). 제목만으로는 고를 수 없어 연도·국가 조건이 필요.

### 응답 특이점

| 특이점 | 처리 |
|---|---|
| `title` 앞에 공백 (`" 만추"`) | trim |
| 배우 `actorId`/`staffId`가 `""`인 사람이 있음 (K17686 178명 중 66명) | kmdb_person_id NULL. 이런 사람은 이름이 같아도 같은 사람인지 알 수 없어 매번 새 행 |
| `posters`가 `http://` 주소 | HTTPS 화면에서 혼합 콘텐츠로 막힐 수 있음. 실제 화면에서 확인 필요 |
| `actors`에 같은 이름 중복 (만추 `이갑돌` 2번) | staffs 출연 목록 기준으로 사용 |

## 6. 적재 파트와 맞출 Kafka Connect 설정

| 항목 | 값 |
|---|---|
| 토픽 → 컬렉션 | 3장 표 그대로 (`topics` 또는 `topic.override.<토픽>.collection`) |
| 메시지 키 | `_id`와 같은 문자열 (StringConverter). 파티션 배분과 순서 보장용 |
| 메시지 값 | 공통 껍데기 JSON, `_id` 포함 (JsonConverter, `schemas.enable=false`) |
| `document.id.strategy` | `com.mongodb.kafka.connect.sink.processor.id.strategy.ProvidedInValueStrategy` (값 안의 `_id` 사용) |
| `writemodel.strategy` | `com.mongodb.kafka.connect.sink.writemodel.strategy.ReplaceOneDefaultStrategy` (upsert) |
| 토픽 설정 | 파티션 3, replication-factor 3 |

## 7. 파일

| 파일 | 용도 |
|---|---|
| `mariadb_schema.sql` | MariaDB DB·테이블 생성 |
| `mongodb_init.js` | MongoDB 컬렉션·검증 규칙·인덱스 생성 |
