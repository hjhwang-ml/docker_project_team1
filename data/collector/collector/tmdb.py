"""TMDB 검색·상세·OTT (방식 A, DB_설계.md 5장)

- 검색: CSV의 작품 제목마다 1번 (정규화 제목 + 연도가 같으면 한 번만)
- 상세: 검색 후보 중 original_language = ko 전부 (정제기가 무엇을 고를지 모르므로 미리 전부)
- OTT : 상세를 받은 작품 전부. providers 모드(하루 1회)는 검색만 다시 해서 대상 목록을 만들고 OTT만 보낸다
"""
import logging
import re

from .common import envelope, norm_title
from .api import Api, NotFound

log = logging.getLogger("collector")
BASE = "https://api.themoviedb.org/3"
MEDIA = {"drama": "tv", "show": "tv", "movie": "movie"}   # kcisa 미디어타입 → TMDB 종류 (artist 는 수집 안 함)


def make_api(key, rps):
    # v4 읽기 토큰(eyJ...)이면 Bearer, v3 키면 api_key 파라미터
    if key.startswith("eyJ"):
        return Api("TMDB", rps, headers={"Authorization": f"Bearer {key}"}), {}
    return Api("TMDB", rps), {"api_key": key}


# ---- 여기부터 ko_hits 까지는 정제기(refiner/matching.py)와 같은 규칙. 바꾸면 양쪽을 같이 바꾼다. ----
# 부제 구분자: '멈추고 싶은 순간: 어바웃 타임', '스위치 - 세상을 바꿔라', '맨홀-이상한 나라의 필' ('A-Teen' 은 안 나눔)
SEP = re.compile(r"\s*[:：]\s*|\s+[-–~]\s+|(?<=[가-힣])\s*[-–]\s*(?=[가-힣])")


def title_variants(title):
    """같은 작품의 다른 표기 (검색 결과의 제목이 이것과 같아도 같은 작품으로 본다).
    예) '1박2일 시즌4' → '1박2일', '보이스2' → '보이스', '하백의 신부 2017' → '하백의 신부',
        'MBC파워매거진' → '파워매거진', 'A-Teen (에이틴)' → 'A-Teen', '에이틴'"""
    out = []

    def add(t):
        t = re.sub(r"\s+", " ", t).strip()
        if t and t != title and t not in out and len(norm_title(t)) >= 2:
            out.append(t)

    no_season = re.sub(r"\s*(시즌|season)\s*\d+\s*$", "", title, flags=re.I)
    if no_season != title:
        add(no_season)
    else:   # 끝 숫자 1~2자리 (보이스2, 검법남녀 2). '1987'은 그대로 둔다
        add(re.sub(r"(?<=\D)\s*\d{1,2}\s*$", "", title))
    add(re.sub(r"(?<=\S)\s+(19|20)\d{2}\s*$", "", title))          # 끝 연도: '하백의 신부 2017'
    add(re.sub(r"^\s*(KBS\s*2?|2TV|KBS1|MBC|SBS|EBS|tvN|JTBC|MBN|TV조선|채널A)\s*", "", title, flags=re.I))
    m = re.match(r"^(.*?)\s*\((.+?)\)\s*(.*)$", title)
    if m:
        rest = f"{m.group(1)} {m.group(3)}"
        if m.group(2).strip() in ("속", "續"):    # 속편 표시: '엄마없는 하늘아래(속)' → '속 엄마없는 하늘아래' (떼면 1편과 섞임)
            add(f"속 {rest}")
        else:
            add(rest)
            add(m.group(2))
    return out


def broad_queries(title, variants):
    """위 제목들로 검색해도 안 나올 때 앞부분으로 넓게 검색한다. TMDB 는 띄어쓰기가 다르면 못 찾기 때문
    ('식객허영만의백반기행' → '식객', '니 부모 얼굴이 보고싶다' → '니 부모 얼굴이').
    넓게 찾은 결과는 제목 전체가 같을 때만 쓴다 (search_tries 의 비교 집합)."""
    out, done = [], {norm_title(title)} | {norm_title(v) for v in variants}   # 이미 검색한 것은 빼기
    for t in variants + [title, SEP.split(title)[0]]:
        words = t.split()
        if len(words) >= 2:
            cands = [" ".join(words[:-1]), words[0]]
        else:
            n = re.sub(r"[\W_]+", "", t)
            cands = [n[:3], n[:2]] if len(n) >= 4 and not n.isdigit() else []   # '1987' 같은 숫자 제목은 안 함
        for c in cands:
            if len(norm_title(c)) >= 2 and norm_title(c) not in done:
                done.add(norm_title(c))
                out.append(c)
    return out[:4]


def result_keys(r):
    """검색 결과 한 건의 비교용 정규화 제목: 제목·원제, 부제를 뗀 앞부분 ('화양연화 - 삶이 꽃이 될 때' → 화양연화)."""
    keys = set()
    for t in (r.get("name") or r.get("title"), r.get("original_name") or r.get("original_title")):
        if t:
            keys.add(norm_title(t))
            keys.add(norm_title(SEP.split(t)[0]))
    keys.discard("")
    return keys


def search_tries(title, year):
    """[(검색어, 연도, 같은 작품으로 볼 정규화 제목 집합)] — 앞에서부터 검색해서,
    제목이 맞는 한국어 결과가 나오는 첫 검색을 쓴다."""
    src = norm_title(title)
    variants = title_variants(title)
    tries = [(title, year, {src})] + ([(title, None, {src})] if year else [])
    tries += [(v, None, {src, norm_title(v)}) for v in variants]
    wide = {src} | {norm_title(v) for v in variants}
    tries += [(q, None, wide) for q in broad_queries(title, variants)]
    return tries


def ko_hits(results, names):
    """제목 전체가 맞는 한국어 결과. 없을 때만 부제를 뗀 앞부분까지 본다
    ('여교사' 가 '여교사: ...' 같은 다른 작품을 끌어오지 않게)."""
    ko = [r for r in results if r.get("original_language") == "ko"]
    full = [r for r in ko if full_keys(r) & names]
    return full or [r for r in ko if result_keys(r) & names]


def full_keys(r):
    return {norm_title(r.get("name") or r.get("title")), norm_title(r.get("original_name") or r.get("original_title"))}
# ---- 정제기와 같은 규칙 끝 ----


class Tmdb:
    def __init__(self, sink, key, rps, publish_search=True):
        self.sink = sink
        self.api, self.auth = make_api(key, rps)
        self.publish_search = publish_search
        self.searched = {}     # search _id -> 검색 결과 목록 (같은 검색은 다시 호출하지 않음)
        self.targets = {}      # (media, id) -> True  (상세·OTT 대상, 순서 유지)
        self.not_found = 0

    def _get(self, path, params, label):
        return self.api.get_json(BASE + path, {**self.auth, **params}, label)

    def search(self, media, title, year, origin):
        """한 번 검색하고 결과 목록을 돌려준다. 같은 검색은 다시 호출하지 않는다."""
        n = norm_title(title)
        y = str(year) if year else "none"
        sid = f"tmdb_search:{media}:{n}:{y}"
        if sid in self.searched:
            return self.searched[sid]
        params = {"query": title, "language": "ko-KR", "include_adult": "false", "page": 1}
        if year:
            params["year" if media == "movie" else "first_air_date_year"] = year
        data = self._get(f"/search/{media}", params, f"search {media} {title} {y}")
        if data is None:
            self.searched[sid] = []
            return []
        results = data.get("results", [])
        self.searched[sid] = results
        if self.publish_search:
            q = {"title": title, "year": int(year) if year else None, "media_type": media, "from": origin}
            self.sink.send("raw.tmdb.search", envelope(sid, "tmdb", sid[len("tmdb_"):], data, query=q))
        return results

    def find(self, media, title, year, origin):
        """제목(+연도) → 연도 없이 → 변형 제목 → 앞부분 넓게 순서로 찾는다.
        제목이 맞는 한국어 결과가 나오면 멈추고 그 결과만 상세·OTT 대상에 넣는다 (정제기가 고르는 후보와 같음)."""
        for t, y, names in search_tries(title, year):
            hits = ko_hits(self.search(media, t, y, origin), names)
            if hits:
                for r in hits:
                    self.targets.setdefault((media, r["id"]), True)
                return
        log.info("TMDB 제목이 맞는 한국어 후보 없음: %s %s %s", media, title, year or "")

    def add_extra(self, spec):
        """TMDB_EXTRA_IDS='tv:123,movie:456' — 수동 매칭(manual)으로 후보 밖 작품을 지정했을 때."""
        for item in filter(None, (s.strip() for s in (spec or "").split(","))):
            media, _, tid = item.partition(":")
            if media in ("tv", "movie") and tid.isdigit():
                self.targets.setdefault((media, int(tid)), True)
            else:
                log.warning("TMDB_EXTRA_IDS 형식 오류: %s", item)

    def details(self):
        for media, tid in list(self.targets):
            try:
                data = self._get(f"/{media}/{tid}", {"language": "ko-KR", "append_to_response": "credits,videos"},
                                 f"detail {media} {tid}")
            except NotFound:            # TMDB에서 지워진 작품: OTT 대상에서도 뺀다
                self.not_found += 1
                del self.targets[(media, tid)]
                continue
            if data is not None:
                self.sink.send("raw.tmdb.detail", envelope(f"tmdb:{media}:{tid}", "tmdb", f"{media}:{tid}", data))

    def providers(self):
        for media, tid in list(self.targets):
            try:
                data = self._get(f"/{media}/{tid}/watch/providers", {}, f"providers {media} {tid}")
            except NotFound:
                self.not_found += 1
                continue
            if data is not None:
                self.sink.send("raw.tmdb.providers",
                               envelope(f"tmdb_prov:{media}:{tid}", "tmdb", f"prov:{media}:{tid}", data))


def collect_titles(data):
    """CSV에서 TMDB로 찾을 (종류, 제목, 연도, 출처) 목록. 같은 조합은 한 번만."""
    seen, out = set(), []
    for row in data["kcisa"]:
        media = MEDIA.get((row.get("미디어타입") or "").strip())
        title = (row.get("제목") or "").strip()
        if media and title and (media, title) not in seen:
            seen.add((media, title))
            out.append((media, title, None, "kcisa"))
    for row in data["kofa"]:
        title = (row.get("작품명") or "").strip()
        year = (row.get("제작연도") or "").strip()
        year = int(year) if year.isdigit() else None
        if title and ("movie", title, year) not in seen:
            seen.add(("movie", title, year))
            out.append(("movie", title, year, "kofa"))
    return out
