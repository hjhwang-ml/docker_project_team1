-- SceneSpot MariaDB 스키마
-- 실행: mariadb -u root -p < mariadb_schema.sql
-- 좌표 규칙: lat = 위도(y), lng = 경도(x). geo 컬럼은 POINT(lng, lat) 순서로 넣는다.

CREATE DATABASE IF NOT EXISTS scenespot
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE scenespot;

-- =========================================================
-- 1. 지역
-- =========================================================

-- 시군구 기준표 (현재 행정구역 기준, 지역별 촬영지 집계용)
CREATE TABLE region_sgg (
  sgg_code    CHAR(5)      NOT NULL,              -- 법정동코드 앞 5자리
  sido_name   VARCHAR(30)  NOT NULL,              -- 서울특별시
  sido_short  VARCHAR(10)  NOT NULL,              -- 서울
  sgg_name    VARCHAR(30)  NOT NULL,              -- 용산구 (중구처럼 이름이 겹치니 조인은 코드로)
  updated_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (sgg_code),
  KEY idx_sido (sido_short)
) ENGINE=InnoDB;

-- =========================================================
-- 2. 작품
-- =========================================================

-- 작품 본체. 출처마다 키가 달라서 자체 키(content_id)를 쓰고 외부 키는 따로 둔다.
CREATE TABLE content (
  content_id        INT UNSIGNED      NOT NULL AUTO_INCREMENT,
  content_type      ENUM('drama','show','movie') NOT NULL,
  title             VARCHAR(200)      NOT NULL,   -- 한국어 제목
  original_title    VARCHAR(200)      NULL,
  release_year      SMALLINT UNSIGNED NULL,       -- 영화: 개봉(제작)연도, TV: 첫 방영연도
  release_date      DATE              NULL,       -- TMDB release_date / first_air_date ("" 이면 NULL)
  director          VARCHAR(100)      NULL,       -- 영화: crew job=Director, TV: created_by 또는 Director
  overview          TEXT              NULL,
  runtime           SMALLINT UNSIGNED NULL,       -- 분
  number_of_seasons SMALLINT UNSIGNED NULL,
  poster_path       VARCHAR(200)      NULL,       -- TMDB 이미지 경로만 저장
  kmdb_poster_url   VARCHAR(300)      NULL,       -- TMDB 포스터가 없을 때 쓰는 KMDb 포스터 (posters의 첫 번째 URL)
  backdrop_path     VARCHAR(200)      NULL,
  trailer_key       VARCHAR(20)       NULL,       -- YouTube 영상 키 (videos 중 Trailer, official 우선)
  vote_average      DECIMAL(3,1)      NULL,
  popularity        DECIMAL(10,3)     NULL,
  watch_link        VARCHAR(500)      NULL,       -- TMDB watch/providers KR 링크
  tmdb_type         ENUM('movie','tv') NULL,
  tmdb_id           INT UNSIGNED      NULL,
  kmdb_id           VARCHAR(12)       NULL,       -- KMDb DOCID = movieId+movieSeq (예: K17686, 외국 영화는 F41631)
  in_service        TINYINT(1)        NOT NULL DEFAULT 1,
  created_at        DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (content_id),
  UNIQUE KEY uq_tmdb (tmdb_type, tmdb_id),        -- NULL은 여러 개 허용
  UNIQUE KEY uq_kmdb (kmdb_id),
  KEY idx_type_pop (content_type, popularity),
  KEY idx_title (title)
) ENGINE=InnoDB;

-- 출처 제목 → 작품 매칭표 (시즌 묶기, 매칭 상태, 수동 매칭 보존)
--   kcisa: source_ref = 'tv:' 또는 'movie:' + CSV 제목 (예: 'tv:1박2일 시즌4', 'movie:괴물'). 같은 제목의 영화·드라마를 구분
--   kofa : source_ref = 영화작품코드 (예: 'K17686')
--   match_status = 'manual' 인 행은 정제기가 덮어쓰지 않는다.
CREATE TABLE content_source (
  source        ENUM('kcisa','kofa') NOT NULL,
  source_ref    VARCHAR(200)      NOT NULL,
  source_title  VARCHAR(200)      NOT NULL,
  source_year   SMALLINT UNSIGNED NULL,          -- kcisa는 연도 없음
  content_id    INT UNSIGNED      NULL,
  season_no     SMALLINT UNSIGNED NULL,          -- '시즌4' → 4
  match_status  ENUM('matched','multiple','not_found','manual') NOT NULL DEFAULT 'not_found',
  match_note    VARCHAR(500)      NULL,          -- 후보 수, 고른 이유, 수동 메모
  updated_at    DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (source, source_ref),
  KEY idx_content (content_id),
  KEY idx_status (match_status),
  CONSTRAINT fk_cs_content FOREIGN KEY (content_id) REFERENCES content (content_id)
    ON DELETE SET NULL
) ENGINE=InnoDB;

-- 장르 (genre_id = TMDB 장르 번호. KMDb 장르명은 정제기가 이름으로 맞춰 넣는다)
CREATE TABLE genre (
  genre_id  INT UNSIGNED NOT NULL,
  name      VARCHAR(50)  NOT NULL,                -- 영화·TV 장르 번호가 섞여 있어 이름 중복 가능
  PRIMARY KEY (genre_id)
) ENGINE=InnoDB;

CREATE TABLE content_genre (
  content_id  INT UNSIGNED NOT NULL,
  genre_id    INT UNSIGNED NOT NULL,
  PRIMARY KEY (content_id, genre_id),
  KEY idx_genre (genre_id, content_id),
  CONSTRAINT fk_cgen_content FOREIGN KEY (content_id) REFERENCES content (content_id) ON DELETE CASCADE,
  CONSTRAINT fk_cgen_genre   FOREIGN KEY (genre_id)   REFERENCES genre (genre_id)
) ENGINE=InnoDB;

-- 인물 (배우 정보를 한 번만 저장. TMDB·KMDb 키 중 있는 것으로 같은 사람을 찾음)
CREATE TABLE person (
  person_id       INT UNSIGNED      NOT NULL AUTO_INCREMENT,
  tmdb_person_id  INT UNSIGNED      NULL,
  kmdb_person_id  VARCHAR(10)       NULL,        -- KMDb actorId/staffId (예: 00000099). 빈 값이면 NULL
  name            VARCHAR(100)      NOT NULL,
  profile_path    VARCHAR(200)      NULL,        -- 배우 사진 경로
  updated_at      DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (person_id),
  UNIQUE KEY uq_tmdb_person (tmdb_person_id),
  UNIQUE KEY uq_kmdb_person (kmdb_person_id),
  KEY idx_name (name)
) ENGINE=InnoDB;

-- 출연진 (작품-인물 연결)
CREATE TABLE content_cast (
  content_id      INT UNSIGNED      NOT NULL,
  ord             SMALLINT UNSIGNED NOT NULL,    -- 출연 순서 (0~9)
  person_id       INT UNSIGNED      NOT NULL,
  character_name  VARCHAR(200)      NULL,        -- TMDB는 ko-KR 요청에도 영문 표기로 옴 (예: Park Sae-ro-yi)
  PRIMARY KEY (content_id, ord),
  KEY idx_person (person_id, content_id),
  CONSTRAINT fk_cc_content FOREIGN KEY (content_id) REFERENCES content (content_id) ON DELETE CASCADE,
  CONSTRAINT fk_cc_person  FOREIGN KEY (person_id)  REFERENCES person (person_id)
) ENGINE=InnoDB;

-- OTT 제공처 (provider_id = TMDB 제공처 번호)
CREATE TABLE ott_provider (
  provider_id  INT UNSIGNED NOT NULL,
  name         VARCHAR(50)  NOT NULL,
  logo_path    VARCHAR(200) NULL,
  is_main      TINYINT(1)   NOT NULL DEFAULT 0,
  PRIMARY KEY (provider_id)
) ENGINE=InnoDB;

-- 작품별 OTT (하루 1회 갱신. 갱신 때 작품 단위로 지우고 다시 넣는다)
CREATE TABLE content_provider (
  content_id        INT UNSIGNED NOT NULL,
  provider_id       INT UNSIGNED NOT NULL,
  offer_type        ENUM('flatrate','rent','buy','free','ads') NOT NULL,
  display_priority  SMALLINT UNSIGNED NULL,
  collected_at      DATETIME     NOT NULL,
  PRIMARY KEY (content_id, provider_id, offer_type),
  KEY idx_provider (provider_id),
  CONSTRAINT fk_cp_content  FOREIGN KEY (content_id)  REFERENCES content (content_id) ON DELETE CASCADE,
  CONSTRAINT fk_cp_provider FOREIGN KEY (provider_id) REFERENCES ott_provider (provider_id)
) ENGINE=InnoDB;

-- =========================================================
-- 3. 촬영지
-- =========================================================

-- 장소 (여러 작품이 같은 장소를 쓰므로 작품과 분리)
CREATE TABLE location (
  location_id    INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  name           VARCHAR(200)  NOT NULL,
  category       VARCHAR(20)   NOT NULL,          -- restaurant, cafe, playground, stay, station, store, landmark ...
  is_landmark    TINYINT(1)    NOT NULL DEFAULT 0, -- 1 = 촬영 명소 레이어 (지역별 CSV)
  address_road   VARCHAR(300)  NULL,
  address_jibun  VARCHAR(300)  NULL,
  sgg_code       CHAR(5)       NULL,
  lat            DECIMAL(10,7) NOT NULL,
  lng            DECIMAL(10,7) NOT NULL,
  geo            POINT         NOT NULL,          -- POINT(lng, lat), 주변 촬영지 거리 검색용
  phone          VARCHAR(30)   NULL,
  open_hours     VARCHAR(200)  NULL,
  break_time     VARCHAR(100)  NULL,
  holiday        VARCHAR(100)  NULL,
  kofa_place_no  VARCHAR(20)   NULL,              -- 영상자료원 장소일련번호 (예: GG-P-1113)
  poi_id         VARCHAR(30)   NULL,              -- 지역별 CSV ID
  created_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (location_id),
  UNIQUE KEY uq_kofa_place (kofa_place_no),
  UNIQUE KEY uq_poi (poi_id),
  KEY idx_sgg_cat (sgg_code, category),
  KEY idx_landmark (is_landmark),
  KEY idx_lat_lng (lat, lng),                       -- 지도 영역(bbox)·주변 촬영지: 위경도 범위로 먼저 좁힘 (백엔드 SQL)
  SPATIAL KEY sp_geo (geo),
  CONSTRAINT fk_loc_sgg FOREIGN KEY (sgg_code) REFERENCES region_sgg (sgg_code)
) ENGINE=InnoDB;

-- 작품-장소 연결 (CSV 한 행 = 한 줄. source_key로 다시 넣어도 중복되지 않음)
CREATE TABLE content_location (
  cl_id         INT UNSIGNED      NOT NULL AUTO_INCREMENT,
  content_id    INT UNSIGNED      NOT NULL,
  location_id   INT UNSIGNED      NOT NULL,
  season_no     SMALLINT UNSIGNED NULL,
  episode_no    SMALLINT UNSIGNED NULL,          -- '6회에서' → 6 (없으면 NULL)
  scene_desc    TEXT              NULL,
  characters    VARCHAR(300)      NULL,
  source        ENUM('kcisa','kofa') NOT NULL,
  source_key    VARCHAR(40)       NOT NULL,      -- kcisa:연번 / kofa:사건일련번호
  source_url    VARCHAR(300)      NULL,
  created_at    DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (cl_id),
  UNIQUE KEY uq_source_key (source_key),
  KEY idx_content_ep (content_id, season_no, episode_no),
  KEY idx_location (location_id, content_id),
  CONSTRAINT fk_cloc_content  FOREIGN KEY (content_id)  REFERENCES content (content_id)  ON DELETE CASCADE,
  CONSTRAINT fk_cloc_location FOREIGN KEY (location_id) REFERENCES location (location_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- =========================================================
-- 4. 회원 · 행동
-- =========================================================

CREATE TABLE app_users (
  user_id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
  email            VARCHAR(255) NOT NULL,          -- 로그인 ID (백엔드 회원가입·로그인 기준)
  password_hash    VARCHAR(255) NOT NULL,
  nickname         VARCHAR(50)  NOT NULL,
  role             ENUM('user','admin') NOT NULL DEFAULT 'user',
  sgg_code         CHAR(5)      NULL,
  is_dummy         TINYINT(1)   NOT NULL DEFAULT 0,
  signup_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id),
  UNIQUE KEY uq_email (email),                     -- 중복 가입을 DB에서 막음
  CONSTRAINT fk_user_sgg FOREIGN KEY (sgg_code) REFERENCES region_sgg (sgg_code)
) ENGINE=InnoDB;

-- 구독 OTT (회원 1명이 여러 OTT)
CREATE TABLE user_ott (
  user_id      INT UNSIGNED NOT NULL,
  provider_id  INT UNSIGNED NOT NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, provider_id),
  KEY idx_provider (provider_id),
  CONSTRAINT fk_uo_user     FOREIGN KEY (user_id)     REFERENCES app_users (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_uo_provider FOREIGN KEY (provider_id) REFERENCES ott_provider (provider_id)
) ENGINE=InnoDB;

-- 선호 장르 (회원 1명이 여러 장르)
CREATE TABLE user_genre (
  user_id     INT UNSIGNED NOT NULL,
  genre_id    INT UNSIGNED NOT NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, genre_id),
  KEY idx_genre (genre_id),
  CONSTRAINT fk_ug_user  FOREIGN KEY (user_id)  REFERENCES app_users (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_ug_genre FOREIGN KEY (genre_id) REFERENCES genre (genre_id)
) ENGINE=InnoDB;

-- 작품 찜
CREATE TABLE wishlist_content (
  user_id     INT UNSIGNED NOT NULL,
  content_id  INT UNSIGNED NOT NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, content_id),
  KEY idx_content (content_id),
  CONSTRAINT fk_wc_user    FOREIGN KEY (user_id)    REFERENCES app_users (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_wc_content FOREIGN KEY (content_id) REFERENCES content (content_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- 장소 찜
CREATE TABLE wishlist_location (
  user_id      INT UNSIGNED NOT NULL,
  location_id  INT UNSIGNED NOT NULL,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, location_id),
  KEY idx_location (location_id),
  CONSTRAINT fk_wl_user     FOREIGN KEY (user_id)     REFERENCES app_users (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_wl_location FOREIGN KEY (location_id) REFERENCES location (location_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- 다녀온 곳 (방문 인증. 맞춤 추천 입력)
CREATE TABLE location_visit (
  visit_id     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id      INT UNSIGNED    NOT NULL,
  location_id  INT UNSIGNED    NOT NULL,
  visited_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  visit_date   DATE            AS (DATE(visited_at)) STORED,  -- 하루 1회 제한용 (visited_at에서 자동 계산)
  distance_m   INT UNSIGNED    NULL,                          -- 인증 시점 촬영지까지 거리
  PRIMARY KEY (visit_id),
  UNIQUE KEY uq_visit_daily (user_id, location_id, visit_date), -- 같은 장소는 하루 1회
  KEY idx_user_time (user_id, visited_at),
  KEY idx_location (location_id),
  CONSTRAINT fk_lv_user     FOREIGN KEY (user_id)     REFERENCES app_users (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_lv_location FOREIGN KEY (location_id) REFERENCES location (location_id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- 행동 로그 (검색, 상세 보기, 지도 핀 클릭, OTT 이동, 길찾기 클릭 등)
CREATE TABLE click_events (
  event_id      BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT,
  user_id       INT UNSIGNED     NULL,
  session_id    VARCHAR(64)      NOT NULL,
  ts            DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP,
  event_type    VARCHAR(30)      NOT NULL,
  content_id    INT UNSIGNED     NULL,
  location_id   INT UNSIGNED     NULL,
  query         VARCHAR(200)     NULL,
  result_count  INT UNSIGNED     NULL,
  provider_id   INT UNSIGNED     NULL,
  device        VARCHAR(20)      NULL,
  is_dummy      TINYINT(1)       NOT NULL DEFAULT 0,
  PRIMARY KEY (event_id),
  KEY idx_type_ts (event_type, ts),
  KEY idx_user_ts (user_id, ts),
  KEY idx_content (content_id),
  KEY idx_location (location_id)
) ENGINE=InnoDB;

-- =========================================================
-- 5. 운영
-- =========================================================

-- 정제기·수집기 실행 기록
CREATE TABLE etl_log (
  log_id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  job            VARCHAR(50)     NOT NULL,       -- refine_kcisa, refine_kofa, refine_tmdb, refresh_providers ...
  started_at     DATETIME        NOT NULL,
  finished_at    DATETIME        NULL,
  status         ENUM('running','success','fail') NOT NULL,
  rows_affected  INT UNSIGNED    NULL,
  message        VARCHAR(1000)   NULL,
  PRIMARY KEY (log_id),
  KEY idx_job_time (job, started_at)
) ENGINE=InnoDB;
