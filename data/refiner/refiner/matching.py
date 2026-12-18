"""출처 제목 → TMDB 작품 고르기 (DB_설계.md 5장 '검색 후보 고르기').

수집기는 검색 결과를 그대로 저장했다. 정제기는 수집기와 같은 순서로 검색 문서를 찾아(제목+연도 → 연도 없이 → 변형 제목)
그 안에서 한 작품을 고른다. 고른 결과는 content_source.match_status 로 남긴다.
"""
import re

from .common import norm_title

KIDS_ANIME = {16, 10762}   # 애니메이션, 키즈: 드라마·예능에서 제외


# ---- 여기부터 search_tries 까지는 수집기(collector/tmdb.py)와 같은 규칙. 바꾸면 양쪽을 같이 바꾼다. ----
# 부제 구분자: '멈추고 싶은 순간: 어바웃 타임', '스위치 - 세상을 바꿔라', '맨홀-이상한 나라의 필' ('A-Teen' 은 안 나눔)
SEP = re.compile(r"\s*[:：]\s*|\s+[-–~]\s+|(?<=[가-힣])\s*[-–]\s*(?=[가-힣])")


def title_variants(title):
    """같은 작품의 다른 표기 (검색 결과의 제목이 이것과 같아도 같은 작품으로 본다)."""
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
# ---- 수집기와 같은 규칙 끝 ----


def season_of(source_title, used_title):
    """변형 제목으로 찾았을 때 시즌 번호: '1박2일 시즌4' → 4, '보이스2' → 2. 아니면 None."""
    if used_title == source_title:
        return None
    m = re.search(r"(?:시즌|season)\s*(\d+)\s*$", source_title, flags=re.I) or re.search(r"(?<=\D)\s*(\d{1,2})\s*$", source_title)
    return int(m.group(1)) if m else None


def find_search(searches, media, title, year):
    """수집기와 같은 순서로 검색 문서를 찾는다. 제목이 맞는 한국어 후보가 있는 첫 문서, 그때 쓴 검색어, 비교 집합.
    (예전에는 한국어 후보만 있으면 제목이 달라도 거기서 멈춰서 뒤의 변형 제목을 못 썼다)"""
    for t, y, names in search_tries(title, year):
        doc = searches.get(f"tmdb_search:{media}:{norm_title(t)}:{y if y else 'none'}")
        if doc and ko_hits(doc.get("results", []), names):
            return doc, t, names
    return None, None, None


def _year(r):
    d = r.get("first_air_date") or r.get("release_date") or ""
    return int(d[:4]) if d[:4].isdigit() else None


def release_near(release_year, made_year):
    """출처 연도(영상자료원 '제작연도')와 TMDB 개봉·방영 연도가 같은 작품으로 볼 만큼 가까운가.
    개봉은 제작 뒤 1~3년 걸리는 경우가 많다 (예: 지푸라기라도 잡고 싶은 짐승들 2018 제작 → 2020 개봉).
    예전 규칙(±1년)은 이런 작품을 놓쳐 포스터·줄거리 없는 작품이 생겼다 (2026-12-10)."""
    return release_year is None or -1 <= release_year - made_year <= 3


def pick(results, names, year, exclude_kids):
    """→ (status, 고른 결과 또는 None, 메모). names 는 search_tries 의 비교 집합."""
    c = ko_hits(results, names)
    if year:
        c = [r for r in c if release_near(_year(r), year)]
    if exclude_kids:
        c = [r for r in c if not (set(r.get("genre_ids") or []) & KIDS_ANIME)]
    if not c:
        return "not_found", None, "조건에 맞는 후보 없음"
    c.sort(key=lambda r: r.get("popularity") or 0, reverse=True)
    if not any(full_keys(r) & names for r in c):     # 부제 앞부분만 같음 ('화양연화' ↔ '화양연화 - 삶이 …')
        ids = ",".join(f"{r['id']} {r.get('name') or r.get('title')}" for r in c[:3])
        return "multiple", c[0], f"부제 앞부분만 일치, 임시 연결 ({ids}) → 확인 필요"
    if len(c) == 1:
        return "matched", c[0], "후보 1개"
    top, second = c[0].get("popularity") or 0, c[1].get("popularity") or 0
    ids = ",".join(str(r["id"]) for r in c[:5])
    if top >= 5 * second and top > 0:
        return "matched", c[0], f"후보 {len(c)}개 중 인기도 5배 이상 1위 ({ids})"
    return "multiple", c[0], f"후보 {len(c)}개, 인기도 1위로 임시 연결 ({ids}) → 확인 필요"


def clean_kmdb_title(t):
    return re.sub(r"\s+", " ", (t or "").replace("!HS", "").replace("!HE", "")).strip()


def pick_kmdb(kmdb_docs, title, year):
    """kcisa 영화 제목 → KMDb 1건: 제목 완전 일치 + 대한민국 + KMDb 제작연도가 TMDB 개봉 연도와 가까움
    (제작 1년 뒤 ~ 3년 전, release_near 와 같은 기준). 여러 개면 None."""
    n = norm_title(title)
    c = [d for d in kmdb_docs if norm_title(clean_kmdb_title(d.get("title"))) == n and "대한민국" in (d.get("nation") or "")]
    if year:
        c = [d for d in c if (d.get("prodYear") or "").isdigit() and release_near(year, int(d["prodYear"]))]
    return c[0] if len(c) == 1 else None
