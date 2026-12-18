# SceneSpot DB ERD · 테이블 명세

기준: `mariadb_schema.sql`, `mongodb_init.js` (2026-12-10). test 서버 MariaDB `scenespot`와 컬럼이 같은 것을 확인했고, 실제 데이터를 넣어 시험했다.

## 0. 백엔드가 읽는 곳

| 저장소 | 무엇 | 백엔드 |
|---|---|---|
| MariaDB `scenespot` | 아래 19개 테이블 | **읽고 씀** (작품·장소 상세, 회원, 찜, 방문, 추천) |
| Elasticsearch `contents`, `locations` | 검색·자동완성 | **읽음** (Monstache가 Mongo `scenespot_search`에서 복사) |
| MongoDB `scenespot_raw`, `scenespot_search` | 수집 원본, 검색용 문서 | 읽지 않음 (수집기·정제기 전용) |

- 같은 DB에 있는 `contents`, `locations`, `content_locations`, `content_genres`, `users`, `visits`, `favorites`(복수형)는 예전 샘플 테이블이다. SQL을 아래 테이블로 바꾼 뒤 지운다.
- 시각은 모두 한국시간이다. 모든 컨테이너가 `TZ=Asia/Seoul`이고, `NOW()`도 KST다.
- 좌표는 `lat`이 위도, `lng`가 경도다. `geo`에는 `POINT(lng lat)` 순서로 들어 있다.

## 1. ERD (MariaDB)

```mermaid
erDiagram
    region_sgg ||--o{ location : "sgg_code"
    region_sgg ||--o{ app_users : "sgg_code"

    content ||--o{ content_source : "content_id"
    content ||--o{ content_genre : "content_id"
    genre   ||--o{ content_genre : "genre_id"
    content ||--o{ content_cast : "content_id"
    person  ||--o{ content_cast : "person_id"
    content ||--o{ content_provider : "content_id"
    ott_provider ||--o{ content_provider : "provider_id"

    content  ||--o{ content_location : "content_id"
    location ||--o{ content_location : "location_id"

    app_users ||--o{ user_ott : "user_id"
    ott_provider ||--o{ user_ott : "provider_id"
    app_users ||--o{ user_genre : "user_id"
    genre ||--o{ user_genre : "genre_id"
    app_users ||--o{ wishlist_content : "user_id"
    content ||--o{ wishlist_content : "content_id"
    app_users ||--o{ wishlist_location : "user_id"
    location ||--o{ wishlist_location : "location_id"
    app_users ||--o{ location_visit : "user_id"
    location ||--o{ location_visit : "location_id"

    content {
        int content_id PK
        enum content_type "drama|show|movie"
        varchar title
        enum tmdb_type "UK(tmdb_type,tmdb_id)"
        int tmdb_id
        varchar kmdb_id UK
        tinyint in_service
    }
    content_source {
        enum source PK "kcisa|kofa"
        varchar source_ref PK
        int content_id FK
        smallint season_no
        enum match_status
    }
    genre {
        int genre_id PK "TMDB 장르 번호"
        varchar name
    }
    content_genre {
        int content_id PK,FK
        int genre_id PK,FK
    }
    person {
        int person_id PK
        int tmdb_person_id UK
        varchar kmdb_person_id UK
        varchar name
    }
    content_cast {
        int content_id PK,FK
        smallint ord PK "0~9"
        int person_id FK
        varchar character_name
    }
    ott_provider {
        int provider_id PK "TMDB 제공처 번호"
        varchar name
        tinyint is_main
    }
    content_provider {
        int content_id PK,FK
        int provider_id PK,FK
        enum offer_type PK "flatrate|rent|buy|free|ads"
        datetime collected_at
    }
    location {
        int location_id PK
        varchar name
        varchar category
        tinyint is_landmark
        char sgg_code FK
        decimal lat
        decimal lng
        point geo "SPATIAL"
        varchar kofa_place_no UK
        varchar poi_id UK
    }
    content_location {
        int cl_id PK
        int content_id FK
        int location_id FK
        smallint season_no
        smallint episode_no
        varchar source_key UK
    }
    region_sgg {
        char sgg_code PK "5자리"
        varchar sido_name
        varchar sido_short
        varchar sgg_name
    }
    app_users {
        int user_id PK
        varchar email UK
        varchar nickname
        enum role "user|admin"
        char sgg_code FK
    }
    user_ott {
        int user_id PK,FK
        int provider_id PK,FK
    }
    user_genre {
        int user_id PK,FK
        int genre_id PK,FK
    }
    wishlist_content {
        int user_id PK,FK
        int content_id PK,FK
    }
    wishlist_location {
        int user_id PK,FK
        int location_id PK,FK
    }
    location_visit {
        bigint visit_id PK
        int user_id FK
        int location_id FK
        datetime visited_at
        date visit_date "자동 계산, UK(user,location,date)"
    }
    click_events {
        bigint event_id PK
        int user_id "FK 없음"
        int content_id "FK 없음"
        int location_id "FK 없음"
        varchar event_type
    }
    etl_log {
        bigint log_id PK
        varchar job
        enum status
    }
```

`click_events`와 `etl_log`는 FK가 없다. `click_events`는 많이 쌓이는 로그라 일부러 FK를 걸지 않았다.

## 2. 관계와 삭제 규칙

| 자식 → 부모 | 관계 | 부모 행을 지우면 |
|---|---|---|
| content_source → content | N:1 (작품 하나에 출처 여러 개, 시즌별) | `content_id`가 NULL이 됨 |
| content_genre, content_cast, content_provider, content_location → content | N:1 | 같이 지워짐 (CASCADE) |
| content_genre → genre, content_cast → person, content_provider → ott_provider | N:1 | 지울 수 없음 (RESTRICT) |
| content_location → location | N:1 | 같이 지워짐 |
| location → region_sgg, app_users → region_sgg | N:1, NULL 가능 | 지울 수 없음 |
| user_ott, user_genre, wishlist_content, wishlist_location, location_visit → app_users | N:1 | 같이 지워짐 (탈퇴 시 정리) |
| wishlist_content → content, wishlist_location·location_visit → location | N:1 | 같이 지워짐 |

## 3. 테이블 명세

표기: **PK** 기본키, **FK** 외래키, **UK** 유니크. "누가 씀"에서 정제기는 수집 파트의 정제기, 백엔드는 API다.

### 3-1. 작품 (정제기가 씀, 백엔드는 읽기만)

**content**: 작품 본체. 출처마다 키가 달라 자체 키를 쓴다.

| 컬럼 | 타입 | 키·NULL | 설명 |
|---|---|---|---|
| content_id | INT UNSIGNED | PK, AUTO | |
| content_type | ENUM('drama','show','movie') | NOT NULL | |
| title | VARCHAR(200) | NOT NULL | 한국어 제목 |
| original_title | VARCHAR(200) | | |
| release_year | SMALLINT | | 영화 개봉(제작)연도, TV 첫 방영연도 |
| release_date | DATE | | |
| director | VARCHAR(100) | | 영화 감독, TV는 created_by |
| overview | TEXT | | 줄거리 |
| runtime | SMALLINT | | 분 |
| number_of_seasons | SMALLINT | | TV만 |
| poster_path | VARCHAR(200) | | TMDB 이미지 경로 (`/abc.jpg`) |
| kmdb_poster_url | VARCHAR(300) | | TMDB 포스터가 없을 때 쓰는 KMDb 전체 URL |
| backdrop_path | VARCHAR(200) | | TMDB 배경 이미지 경로 |
| trailer_key | VARCHAR(20) | | YouTube 영상 키 |
| vote_average | DECIMAL(3,1) | | |
| popularity | DECIMAL(10,3) | | NULL 가능 → `COALESCE(popularity,0)` |
| watch_link | VARCHAR(500) | | TMDB 한국 OTT 안내 링크 |
| tmdb_type, tmdb_id | ENUM('movie','tv'), INT | UK(둘을 묶어서) | |
| kmdb_id | VARCHAR(12) | UK | KMDb DOCID (예: K17686) |
| in_service | TINYINT(1) | NOT NULL, 기본 1 | 0이면 화면에 내지 않음 |
| created_at, updated_at | DATETIME | NOT NULL | |

**content_source**: 출처 제목 → 작품 매칭표. PK `(source, source_ref)`.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| source | ENUM('kcisa','kofa') | |
| source_ref | VARCHAR(200) | kcisa는 `tv:제목` / `movie:제목`, kofa는 영화작품코드 |
| source_title, source_year | | 출처에 적힌 제목·연도 |
| content_id | INT, FK, NULL 가능 | 못 찾으면 NULL |
| season_no | SMALLINT | '1박2일 시즌4' → 4 |
| match_status | ENUM('matched','multiple','not_found','manual') | `manual`은 정제기가 덮어쓰지 않음 |
| match_note | VARCHAR(500) | 고른 이유, 후보 수 |

**genre**: `genre_id`(PK, TMDB 장르 번호), `name`.
**content_genre**: PK `(content_id, genre_id)`.
**person**: `person_id`(PK), `tmdb_person_id`(UK), `kmdb_person_id`(UK), `name`, `profile_path`(TMDB 사진 경로).
**content_cast**: PK `(content_id, ord)`, `person_id`(FK), `character_name`. `ord`는 출연 순서 0~9.
**ott_provider**: `provider_id`(PK, TMDB 제공처 번호), `name`, `logo_path`, `is_main`(주요 OTT 8개면 1).
**content_provider**: PK `(content_id, provider_id, offer_type)`, `display_priority`, `collected_at`. 하루 한 번 작품 단위로 지우고 다시 넣는다. `offer_type='flatrate'`가 구독형이다.

### 3-2. 촬영지 (정제기가 씀)

**location**: 장소. 여러 작품이 같은 장소를 쓰므로 작품과 분리했다.

| 컬럼 | 타입 | 키·NULL | 설명 |
|---|---|---|---|
| location_id | INT UNSIGNED | PK, AUTO | |
| name | VARCHAR(200) | NOT NULL | |
| category | VARCHAR(20) | NOT NULL | restaurant, cafe, stay, landmark, etc … |
| is_landmark | TINYINT(1) | NOT NULL, 기본 0 | 1 = 촬영 명소 레이어 |
| address_road, address_jibun | VARCHAR(300) | | 화면에는 `COALESCE(address_road, address_jibun)` |
| sgg_code | CHAR(5) | FK, NULL 가능 | 시군구 |
| lat, lng | DECIMAL(10,7) | NOT NULL | 위도, 경도 |
| geo | POINT | NOT NULL, SPATIAL | `POINT(lng lat)`, 거리 검색용 |
| phone, open_hours, break_time, holiday | VARCHAR | | kcisa 장소만 있음 |
| kofa_place_no | VARCHAR(20) | UK | 영상자료원 장소 번호 |
| poi_id | VARCHAR(30) | UK | 지역 명소 CSV ID |

**content_location**: 작품-장소 연결. CSV 한 행이 한 줄이다.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| cl_id | INT, PK | |
| content_id, location_id | INT, FK | |
| season_no, episode_no | SMALLINT | '6회' → 6. 없으면 NULL |
| scene_desc | TEXT | 장면 설명 |
| characters | VARCHAR(300) | 등장인물 (kofa) |
| source | ENUM('kcisa','kofa') | |
| source_key | VARCHAR(40), UK | `kcisa:연번` / `kofa:사건일련번호` |
| source_url | VARCHAR(300) | 출처 페이지 (kofa) |

**region_sgg**: `sgg_code`(PK, 5자리), `sido_name`(전남광주통합특별시), `sido_short`(전남광주), `sgg_name`(고양시일산서구). 2026년 행정구역 256개. 이름이 겹치는 곳(중구 등)이 있으니 조인은 코드로 한다.

### 3-3. 회원·행동 (백엔드가 씀)

| 테이블 | 키 | 컬럼 | 비고 |
|---|---|---|---|
| app_users | PK user_id, UK email | password_hash, nickname, role('user','admin'), sgg_code(FK), is_dummy, signup_at | 로그인 ID = email |
| user_ott | PK (user_id, provider_id) | created_at | 구독 OTT |
| user_genre | PK (user_id, genre_id) | created_at | 선호 장르 |
| wishlist_content | PK (user_id, content_id) | created_at | 작품 찜 |
| wishlist_location | PK (user_id, location_id) | created_at | 장소 찜 (샘플의 `favorites`) |
| location_visit | PK visit_id, UK (user_id, location_id, visit_date) | visited_at(기본 NOW()), visit_date(= DATE(visited_at), 자동), distance_m | 방문 인증. 같은 장소는 하루 1번. INSERT 때 visit_date를 넣지 않는다 |
| click_events | PK event_id | user_id, session_id, ts, event_type, content_id, location_id, query, result_count, provider_id, device, is_dummy | FK 없음 |

### 3-4. 운영

**etl_log**: `log_id`(PK), `job`(예: refine), `started_at`, `finished_at`, `status`('running','success','fail'), `rows_affected`, `message`. 정제기 실행 기록이다.

## 4. MongoDB (참고, 백엔드는 읽지 않음)

**scenespot_raw**: 수집 원본. Kafka 토픽 1개가 컬렉션 1개다. 모든 문서는 `{ _id, source, source_key, collected_at, payload }` 형태이고, payload는 원본 그대로 둔다.

| 컬렉션 | 토픽 | `_id` 예 |
|---|---|---|
| raw_kcisa | raw.csv.kcisa | `kcisa:1` |
| raw_kofa | raw.csv.kofa | `kofa:K17686-A-011` |
| raw_poi | raw.csv.poi | `poi:KCMPLPO26N000000001` |
| raw_tmdb_search | raw.tmdb.search | `tmdb_search:tv:이태원클라쓰:none` |
| raw_tmdb_detail | raw.tmdb.detail | `tmdb:tv:96162` |
| raw_tmdb_providers | raw.tmdb.providers | `tmdb_prov:tv:96162` |
| raw_kmdb | raw.kmdb | `kmdb:K17686` |

**scenespot_search**: 정제기가 MariaDB를 다 쓴 뒤 MariaDB에서 읽어 만든다. Monstache가 이 DB만 ES로 복사한다. `_id`는 MariaDB id를 문자열로 바꾼 값이다.

| 컬렉션 → ES | 필드 |
|---|---|
| search_content → `contents` | content_id, title, original_title, content_type, release_year, poster_path, kmdb_poster_url, popularity, genres[], cast[] (상위 5명), ott[] (구독형), location_count, updated_at |
| search_location → `locations` | location_id, name, category, is_landmark, address_road, sido_short, sgg_name, location `{type:"Point", coordinates:[lng, lat]}`, contents[] `{content_id, title}` (인기순 10개), updated_at |

`in_service=0`인 작품은 검색 문서에서 빠진다.
