-- v0.3.0 UI(회차·분류·영업시간·스틸컷)용 컬럼 추가. 이미 만든 DB에 적용한다. 여러 번 실행해도 안전(IF NOT EXISTS).
ALTER TABLE locations
  ADD COLUMN IF NOT EXISTS category      VARCHAR(20)  NULL COMMENT '식당, 명소, 역, 카페 ...' AFTER description,
  ADD COLUMN IF NOT EXISTS opening_hours VARCHAR(100) NULL AFTER category,
  ADD COLUMN IF NOT EXISTS phone         VARCHAR(30)  NULL AFTER opening_hours,
  ADD COLUMN IF NOT EXISTS image_url     VARCHAR(500) NULL COMMENT '스틸컷·대표 사진' AFTER phone;
ALTER TABLE content_locations
  ADD COLUMN IF NOT EXISTS episodes VARCHAR(100) NULL COMMENT '등장 회차, 쉼표 구분 (예: 2,3,4,6)' AFTER scene;
