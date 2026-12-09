-- SceneSpot MariaDB 스키마 (안) — 백엔드가 읽고 쓰는 테이블
-- 최종 컬럼·인덱스는 DB 설계 담당(데이터 수집)이 확정한다. 바뀌면 백엔드 SQL도 같이 고친다.
--
-- 핵심 규칙: 작품·장소 PK는 '{source}:{type}:{source_id}' 문자열이다.
--   Mongo _id, ES _id와 같은 값이라, 세 저장소를 별도 매핑 테이블 없이 같은 키로 바로 찾는다.
--   예) tmdb:movie:496243, tmdb:tv:67915, kcisa:location:881
-- 문자셋은 utf8mb4(한글·이모지), 엔진은 InnoDB(트랜잭션·FK·복제 안정성).

CREATE TABLE IF NOT EXISTS contents (
  id             VARCHAR(64)  NOT NULL,
  type           ENUM('movie','tv') NOT NULL,
  title          VARCHAR(255) NOT NULL,
  original_title VARCHAR(255) NULL,
  overview       TEXT         NULL,
  poster_url     VARCHAR(500) NULL COMMENT 'TMDB poster_path(/abc.jpg) 또는 전체 URL',
  release_date   DATE         NULL,
  popularity     DECIMAL(10,3) NOT NULL DEFAULT 0 COMMENT 'TMDB popularity — 인기 작품 정렬',
  ott_providers  JSON         NULL COMMENT '[{"name":"Netflix","url":"..."}]',
  updated_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_contents_popularity (popularity),
  CONSTRAINT chk_ott_json CHECK (ott_providers IS NULL OR JSON_VALID(ott_providers))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS content_genres (
  content_id VARCHAR(64) NOT NULL,
  genre      VARCHAR(50) NOT NULL,
  PRIMARY KEY (content_id, genre),
  KEY idx_genre (genre),                     -- 같은 장르 추천 조회용
  CONSTRAINT fk_cg_content FOREIGN KEY (content_id) REFERENCES contents(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS locations (
  id          VARCHAR(64)  NOT NULL,
  name        VARCHAR(255) NOT NULL,
  address     VARCHAR(500) NULL,
  region      VARCHAR(20)  NOT NULL COMMENT '시도: 서울, 부산, 강원 ...',
  sigungu     VARCHAR(40)  NULL,
  lat         DECIMAL(9,6) NOT NULL,
  lng         DECIMAL(9,6) NOT NULL,
  description TEXT         NULL,
  category      VARCHAR(20)  NULL COMMENT '식당, 명소, 역, 카페 ... (지도 필터·목록 표시)',
  opening_hours VARCHAR(100) NULL COMMENT '예: 매일 18:00 - 05:00',
  phone         VARCHAR(30)  NULL,
  image_url     VARCHAR(500) NULL COMMENT '스틸컷·대표 사진',
  updated_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_region (region),                   -- 지역별 촬영지·지역 통계
  KEY idx_lat_lng (lat, lng)                 -- 지도 영역(bbox)·주변 촬영지: 범위 검색으로 먼저 좁힌다
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS content_locations (
  content_id  VARCHAR(64) NOT NULL,
  location_id VARCHAR(64) NOT NULL,
  scene       VARCHAR(500) NULL COMMENT '어떤 장면인지 (예: 1화 첫 만남)',
  episodes    VARCHAR(100) NULL COMMENT '등장 회차, 쉼표 구분 (예: 2,3,4,6). 영화는 NULL',
  PRIMARY KEY (content_id, location_id),
  KEY idx_cl_location (location_id),         -- 장소 → 작품 역방향 조회
  CONSTRAINT fk_cl_content  FOREIGN KEY (content_id)  REFERENCES contents(id)  ON DELETE CASCADE,
  CONSTRAINT fk_cl_location FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---- 사용자 데이터 (be-user가 쓴다) ----------------------------------------
CREATE TABLE IF NOT EXISTS users (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  email         VARCHAR(255) NOT NULL,
  password_hash VARCHAR(255) NOT NULL COMMENT 'Argon2id',
  nickname      VARCHAR(40)  NOT NULL,
  created_at    TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_email (email)          -- 중복 가입을 DB가 최종 차단(동시 가입 경쟁 상태 방지)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS favorites (
  user_id     BIGINT UNSIGNED NOT NULL,
  location_id VARCHAR(64)     NOT NULL,
  created_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, location_id),        -- 같은 장소 중복 찜 불가 → PUT을 여러 번 해도 1건
  KEY idx_fav_location (location_id),        -- 협업 필터링: 같은 장소를 찜한 다른 사용자 찾기
  CONSTRAINT fk_fav_user     FOREIGN KEY (user_id)     REFERENCES users(id)     ON DELETE CASCADE,
  CONSTRAINT fk_fav_location FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS visits (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id     BIGINT UNSIGNED NOT NULL,
  location_id VARCHAR(64)     NOT NULL,
  visit_date  DATE            NOT NULL,
  distance_m  INT UNSIGNED    NOT NULL COMMENT '인증 시점 촬영지까지 거리',
  created_at  TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_visit_daily (user_id, location_id, visit_date),   -- 같은 장소는 하루 1회
  KEY idx_visit_location (location_id),
  CONSTRAINT fk_visit_user     FOREIGN KEY (user_id)     REFERENCES users(id)     ON DELETE CASCADE,
  CONSTRAINT fk_visit_location FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
