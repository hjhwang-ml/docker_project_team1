-- 사람이 확인해서 고친 작품 연결 (content_source.match_status = 'manual')
--
-- 언제 쓰나: DB를 덤프·복원으로 옮기면 이 값도 같이 옮겨지므로 필요 없다.
--           빈 DB에서 수집·정제를 처음부터 다시 할 때만 쓴다.
-- 순서    : 정제기 1회 → 이 파일 → 정제기 1회 (두 번째 실행에서 빈 중복 작품은 서비스에서 빠짐)
--           → 맨 아래 '빈 작품 정리' 실행
-- 원칙    : content_id 는 자동 번호라 DB마다 다르다. 그래서 '같이 묶을 다른 출처'로 대상 작품을 찾는다.
--           다시 실행해도 결과가 같다 (ON DUPLICATE KEY UPDATE).
-- 정제기는 manual 행을 건드리지 않는다 (refiner/contents.py resolve).

-- 2026-12-10 띄어쓰기·연도 차이로 둘로 갈라졌던 작품 4쌍
INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kcisa', 'movie:아이캔스피크', '아이캔스피크', NULL, t.content_id, 'manual', '2026-12-10 수동 병합: 띄어쓰기 차이 (= kofa K16480 아이 캔 스피크)'
  FROM content_source t WHERE t.source = 'kofa' AND t.source_ref = 'K16480'
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kcisa', 'movie:리틀포레스트', '리틀포레스트', NULL, t.content_id, 'manual', '2026-12-10 수동 병합: 띄어쓰기 차이 (= kofa K16928 리틀 포레스트)'
  FROM content_source t WHERE t.source = 'kofa' AND t.source_ref = 'K16928'
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kcisa', 'tv:여름 향기', '여름 향기', NULL, t.content_id, 'manual', '2026-12-10 수동 병합: 띄어쓰기 차이 (= kcisa tv:여름향기)'
  FROM content_source t WHERE t.source = 'kcisa' AND t.source_ref = 'tv:여름향기'
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kofa', 'K15711', '럭키', 2015, t.content_id, 'manual', '2026-12-10 수동 병합: 제작연도(2015)로 검색 0건 (= kcisa movie:럭키, TMDB 421928)'
  FROM content_source t WHERE t.source = 'kcisa' AND t.source_ref = 'movie:럭키'
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

-- 2026-12-10 어바웃타임: kcisa '어바웃타임'·'멈추고 싶은 순간: 어바웃 타임' 은 둘 다 tvN 2018 드라마 (TMDB tv 78742).
--   규칙으로는 '어바웃타임' 이 부제 앞부분만 같은 다른 작품(273421, 2020)에 붙는다 → 78742 로 고정.
--   정제기는 manual 출처가 가리키는 작품의 TMDB 키로 내용(포스터·줄거리)을 계속 갱신한다 (contents.py pinned).
UPDATE content c JOIN content_source s ON s.content_id = c.content_id AND s.source = 'kcisa' AND s.source_ref = 'tv:어바웃타임'
   SET c.tmdb_type = 'tv', c.tmdb_id = 78742
 WHERE NOT EXISTS (SELECT 1 FROM (SELECT content_id FROM content WHERE tmdb_type = 'tv' AND tmdb_id = 78742) x);
INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kcisa', r.ref, r.t, NULL, c.content_id, 'manual', '2026-12-10 수동: tvN 2018 멈추고 싶은 순간: 어바웃타임 (TMDB tv 78742)'
  FROM content c, (SELECT 'tv:어바웃타임' ref, '어바웃타임' t UNION ALL SELECT 'tv:멈추고 싶은 순간: 어바웃 타임', '멈추고 싶은 순간: 어바웃 타임') r
 WHERE c.tmdb_type = 'tv' AND c.tmdb_id = 78742
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

-- 2026-12-10 엄마없는 하늘아래 (병아리들의 잔칫날) 1978 (kofa K03262): 괄호를 떼면 1편(K03114)에 붙는다.
--   TMDB 에는 없고 KMDb(K03262)에 포스터·줄거리가 있다 → KMDb 작품으로 따로 고정.
INSERT INTO content (content_type, title, release_year, kmdb_id)
SELECT 'movie', '엄마없는 하늘아래 (병아리들의 잔칫날)', 1978, 'K03262'
 WHERE NOT EXISTS (SELECT 1 FROM content WHERE kmdb_id = 'K03262');
INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, match_status, match_note)
SELECT 'kofa', 'K03262', '엄마없는 하늘아래 (병아리들의 잔칫날)', 1978, c.content_id, 'manual', '2026-12-10 수동: 1편과 다른 작품, KMDb K03262'
  FROM content c WHERE c.kmdb_id = 'K03262'
ON DUPLICATE KEY UPDATE content_id = VALUES(content_id), match_status = 'manual', match_note = VALUES(match_note);

-- 촬영지 연결은 여기서 옮기지 않는다. 다음 정제기 실행(locations.save_links)이 출처 기준으로 다시 붙인다.

-- 빈 작품 정리: 어느 출처에도 안 붙고 찜도 없는 작품 (정제기를 한 번 더 돌린 뒤 실행)
-- DELETE c FROM content c
--  WHERE NOT EXISTS (SELECT 1 FROM content_source s WHERE s.content_id = c.content_id)
--    AND NOT EXISTS (SELECT 1 FROM wishlist_content w WHERE w.content_id = c.content_id);
