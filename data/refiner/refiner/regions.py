"""시군구 기준표(region_sgg) 적재와 주소 → 시군구 코드 찾기.

기준표: data/region_sgg.csv (2026년 행정구역, 5자리 코드). poi CSV의 LEGALDONG_CD 앞 5자리와 같은 체계다.
kcisa(2022)·kofa(2022) 주소는 옛 시도 이름(강원도, 전라남도, 광주광역시 …)을 쓰므로 새 이름으로 바꿔서 찾는다.
"""
import csv
import logging
import os
import re

log = logging.getLogger("refiner")

# 옛·줄인 시도 이름 → 기준표 시도 이름
SIDO_ALIAS = {
    "서울": "서울특별시", "서울시": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시",
    "광주": "전남광주통합특별시", "광주광역시": "전남광주통합특별시", "전라남도": "전남광주통합특별시", "전남": "전남광주통합특별시",
    "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시", "세종시": "세종특별자치시",
    "경기": "경기도", "강원": "강원특별자치도", "강원도": "강원특별자치도",
    "충북": "충청북도", "충남": "충청남도", "전북": "전북특별자치도", "전라북도": "전북특별자치도",
    "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도", "제주도": "제주특별자치도",
}
# 이름이 바뀐 시군구: (기준표 시도, 옛 이름) → 새 이름
SGG_ALIAS = {("인천광역시", "남구"): "미추홀구"}

# 나뉘거나 합쳐진 시군구: (기준표 시도, 옛 이름) → ([(새 이름, 동·읍·면 이름 앞부분들)], 못 고르면 쓸 이름)
# 주소에 일반구 없이 '부천시 중동'처럼 동 이름만 있을 때도 여기서 고른다. 못 고르면 None(지역 미상)으로 둔다.
SPLIT = {
    ("인천광역시", "중구"): ([("영종구", ("운서", "운남", "운북", "중산", "을왕", "남북", "덕교", "무의", "영종", "용유"))], "제물포구"),
    ("인천광역시", "동구"): ([], "제물포구"),
    ("인천광역시", "서구"): ([("검단구", ("검단", "마전", "당하", "원당", "대곡", "불로", "오류", "왕길", "금곡", "아라"))], "서해구"),
    ("경기도", "부천시"): ([
        ("부천시소사구", ("소사본", "심곡본", "범박", "괴안", "송내", "옥길", "계수")),
        ("부천시오정구", ("오정", "여월", "작동", "원종", "고강", "대장", "삼정", "내동")),
        ("부천시원미구", ("원미", "심곡", "춘의", "도당", "약대", "소사동", "역곡", "중동", "중1", "중2", "중3", "중4", "상동", "상1", "상2", "상3")),
    ], None),
    ("경기도", "화성시"): ([
        ("화성시동탄구", ("동탄", "석우", "반송", "능동", "청계", "영천", "오산동", "방교", "목동", "산척", "장지", "송동", "신동", "여울")),
        ("화성시효행구", ("봉담", "매송", "비봉", "정남", "기배")),
        ("화성시병점구", ("병점", "진안", "반월", "기산", "반정", "기안", "황계", "안녕", "송산동", "화산", "배양", "태안")),
        ("화성시만세구", ("우정", "향남", "남양", "마도", "송산면", "서신", "팔탄", "장안", "양감", "새솔")),
    ], None),
}
_PLACE_TOKEN = re.compile(r"(동|읍|면|가)$")   # 동·읍·면 이름만 본다 ('소사로' 같은 도로명은 제외)
ROAD_HINTS = {"동탄": "화성시동탄구", "영종": "영종구", "검단": "검단구"}


class Regions:
    def __init__(self, csv_path):
        with open(csv_path, encoding="utf-8") as f:
            self.rows = list(csv.DictReader(f))
        self.sido_names = {r["sido_name"] for r in self.rows}
        self.by_name = {(r["sido_name"], r["sgg_name"]): r["sgg_code"] for r in self.rows}
        self.by_sgg = {}
        for r in self.rows:
            self.by_sgg.setdefault(r["sgg_name"], []).append(r["sgg_code"])
        self.codes = {r["sgg_code"] for r in self.rows}
        by_sido = {}
        for r in self.rows:
            by_sido.setdefault(r["sido_name"], []).append(r["sgg_code"])
        # 시군구가 하나뿐인 시도(세종): 시도만 맞으면 그 코드
        self.single = {s: c[0] for s, c in by_sido.items() if len(c) == 1}
        # 긴 이름부터 비교해야 '경기도여주시'처럼 붙어 있는 주소도 잘린다
        self._sido_keys = sorted(set(SIDO_ALIAS) | self.sido_names, key=len, reverse=True)
        self.misses = 0

    def load(self, cur):
        cur.executemany(
            "INSERT INTO region_sgg (sgg_code, sido_name, sido_short, sgg_name) VALUES (%s,%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE sido_name=VALUES(sido_name), sido_short=VALUES(sido_short), sgg_name=VALUES(sgg_name)",
            [(r["sgg_code"], r["sido_name"], r["sido_short"], r["sgg_name"]) for r in self.rows])
        return len(self.rows)

    def _sido(self, text):
        for k in self._sido_keys:
            if text.startswith(k):
                return SIDO_ALIAS.get(k, k), text[len(k):].strip()
        return None, text

    @staticmethod
    def _tokens(text):
        # 괄호 안 동 이름('… 12 (상동)')도 쓰려고 괄호·쉼표를 공백으로 바꾼다
        return [t for t in re.split(r"[\s(),]+", text) if t]

    def _split(self, sido, name, rest):
        rule = SPLIT.get((sido, name))
        if not rule:
            return None
        choices, default = rule
        places = [t for t in rest if _PLACE_TOKEN.search(t)]
        for new, prefixes in choices:
            if any(t.startswith(p) for t in places for p in prefixes):
                return self.by_name.get((sido, new))
        for hint, new in ROAD_HINTS.items():          # 동탄대로·영종대로·검단로 같은 도로명
            if any(t.startswith(hint) for t in rest) and (sido, new) in self.by_name:
                return self.by_name[(sido, new)]
        return self.by_name.get((sido, default)) if default else None

    def _sgg(self, sido, tokens):
        if sido in self.single:
            return self.single[sido]
        tokens = [t for t in tokens if t]
        if not tokens:
            return None
        first = SGG_ALIAS.get((sido, tokens[0]), tokens[0])
        cands = []
        if len(tokens) > 1:
            cands.append(first + tokens[1])          # 고양시 + 일산서구 → 고양시일산서구 (일반구)
        cands.append(first)
        for name in cands:
            if sido and (sido, name) in self.by_name:
                return self.by_name[(sido, name)]
        if sido:                                      # 나뉜 곳(인천 중구·서구, 부천시, 화성시 …)
            code = self._split(sido, first, tokens[1:])
            if code:
                return code
        for name in cands:                            # 시도가 바뀐 곳(군위군 경북→대구 등): 이름이 전국에 하나면 사용
            if len(self.by_sgg.get(name, [])) == 1:
                return self.by_sgg[name][0]
        return None

    def _from_text(self, text):
        sido, rest = self._sido(text.strip())
        return self._sgg(sido, self._tokens(rest)) if sido else None

    def candidates(self, address):
        """'경기도 부천시 신흥로 140' → 부천시 일반구 코드 3개. 도로명만 있어 구를 못 고른 주소의 후보 (좌표로 고른다)."""
        if not address:
            return []
        sido, rest = self._sido(address.strip())
        tokens = self._tokens(rest)
        if not sido or not tokens:
            return []
        first = tokens[0]
        names = [new for new, _ in SPLIT.get((sido, first), ([], None))[0]]
        if not names:
            names = [n for (s, n) in self.by_name if s == sido and n.startswith(first) and n != first]
        return [self.by_name[(sido, n)] for n in names if (sido, n) in self.by_name]

    def from_address(self, address):
        """'서울특별시 용산구 이태원로 1' → '11170'. 못 찾으면 None."""
        if not address:
            return None
        code = self._from_text(address)
        if code is None:
            self.misses += 1
        return code

    def from_names(self, sido, sgg, *addresses):
        """kofa: 주소(구까지 나옴)로 먼저 찾고, 안 되면 시도+시군구 이름으로."""
        for a in addresses:
            if a:
                code = self._from_text(a)
                if code:
                    return code
        s, _ = self._sido((sido or "").strip())
        code = self._sgg(s, self._tokens((sgg or "").strip()))
        if code is None:
            self.misses += 1
        return code


def default_path():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "region_sgg.csv")
