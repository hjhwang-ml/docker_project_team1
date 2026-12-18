import re

# 작품·장소 ID 형식: MariaDB content_id / location_id (숫자). ES _id 도 같은 값을 문자열로 쓴다.
# (예전 샘플 형식 'sample:tv:1' 은 2026-12-10 수집 파트 테이블로 전환하면서 쓰지 않는다)
ID_PATTERN = r"^[0-9]{1,10}$"
ID_RE = re.compile(ID_PATTERN)

# 장소 분류: DB 에는 원본(한국문화정보원 CSV) 영문 코드로 저장 → 화면에는 한글로 내보낸다.
# 프론트는 이 값을 그대로 표시하고 지도 필터 칩으로도 쓴다.
CATEGORY_KO = {
    "landmark": "명소", "playground": "관광지", "restaurant": "식당", "cafe": "카페",
    "stay": "숙소", "store": "상점", "station": "역", "cvs": "편의점", "etc": "기타",
}


def category_sql(col: str = "l.category") -> str:
    """SELECT 에 넣을 한글 분류 식. 예) category_sql() → CASE l.category WHEN ... END AS category"""
    whens = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in CATEGORY_KO.items())
    return f"CASE {col} {whens} ELSE {col} END AS category"

