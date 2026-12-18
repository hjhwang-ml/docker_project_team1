"""be-search: 자동완성·검색 API.

Elasticsearch 별칭(contents, locations)으로 조회한다. 재색인할 때 별칭만 옮기면 코드는 그대로다.
ES 문서는 Monstache가 Mongo scenespot_search(정제기가 MariaDB에서 만든 검색용 문서)를 그대로 복사한 것이다.
필드는 평평하다 (data/schema/ERD.md 부록, data/schema/es/*.json 매핑):
  contents : content_id, title, original_title, content_type, release_year, poster_path, kmdb_poster_url,
             popularity, genres[], cast[], ott[], location_count
  locations: location_id, name, category, is_landmark, address_road, sido_short, sgg_name,
             location(geo_point), contents[{content_id, title}]
_id 는 MariaDB content_id / location_id 를 문자열로 바꾼 값이다 → be-content 상세 조회에 그대로 쓴다.
"""
import logging

from fastapi import HTTPException, Query, Request

from scenespot_common import CATEGORY_KO
from scenespot_common.app import create_app
from scenespot_common.cache import hkey
from scenespot_common.settings import env

app = create_app("be-search", {"es", "valkey"})

CONTENT_INDEX = env("ES_CONTENT_ALIAS", "contents")
LOCATION_INDEX = env("ES_LOCATION_ALIAS", "locations")
# 검색 필드와 가중치(^N). 제목이 일치하는 결과를 원제·출연자·주소보다 위로 올린다.
# 제목·장소명·주소는 search_as_you_type(2글자 단위 분석) → 접두어("도깨")·중간 글자("깨비") 둘 다 찾는다.
# *.compact 는 띄어쓰기를 지우고 2~3글자로 자른 필드 → "1박2일"로 "1박 2일"을, "예쁜누나"로 "예쁜 누나"를 찾는다.
CONTENT_SEARCH = env("ES_CONTENT_FIELDS", "title^3,title.compact,original_title^2,cast").split(",")
LOCATION_SEARCH = env("ES_LOCATION_FIELDS", "name^3,name.compact,contents.title^2,address_road").split(",")
# 자동완성은 이름만 본다 (출연자·주소까지 보면 입력 한두 글자에 엉뚱한 결과가 많이 걸린다)
CONTENT_SUGGEST = env("ES_CONTENT_SUGGEST_FIELDS", "title^3,title.compact,original_title^2").split(",")
LOCATION_SUGGEST = env("ES_LOCATION_SUGGEST_FIELDS", "name^3,name.compact").split(",")
# 응답에 필요한 필드만 받는다 (cast·ott 같은 큰 배열은 빼서 전송량을 줄인다)
CONTENT_SOURCE = ["content_type", "title", "original_title", "release_year", "poster_path",
                  "kmdb_poster_url", "genres", "location_count"]
LOCATION_SOURCE = ["name", "category", "address_road", "sido_short", "sgg_name", "location", "contents"]

TTL_SUGGEST = 300   # 자동완성: 5분 — 입력 한 글자마다 호출돼 요청 수가 가장 많고, 같은 접두어가 반복됨
TTL_SEARCH = 120    # 검색: 2분 — 조합(검색어·종류·페이지)이 많아 적중률이 낮으므로 짧게
TMDB_IMG = "https://image.tmdb.org/t/p/w185"


log = logging.getLogger("be-search")


def responses(res) -> list[dict]:
    """msearch는 인덱스가 없어도 전체 200을 주고 항목별로 error를 담는다.
    빈 결과로 오해하고 캐시하지 않도록 오류면 503으로 끊는다(인덱스·별칭이 아직 없을 때 흔함)."""
    out = res["responses"]
    for r in out:
        if "error" in r:
            log.error("ES 오류", extra={"extra_fields": {"error": str(r["error"])[:300]}})
            raise HTTPException(503, "검색 인덱스를 사용할 수 없습니다")
    return out


def norm(q: str) -> str:
    return " ".join(q.split()).lower()


def poster_url(s: dict):
    # TMDB 포스터(경로만 저장)를 우선 쓰고, 없으면 KMDb 포스터(전체 URL)를 쓴다
    p = s.get("poster_path")
    if p:
        return TMDB_IMG + p if p.startswith("/") else p
    return s.get("kmdb_poster_url")


def content_hit(h: dict) -> dict:
    s = h["_source"]
    return {
        "kind": "content", "id": h["_id"], "type": s.get("content_type"),   # movie | drama | show
        "title": s.get("title"), "original_title": s.get("original_title"),
        "year": s.get("release_year"), "genres": s.get("genres") or [],
        "poster_url": poster_url(s), "location_count": s.get("location_count") or 0,
        "score": h.get("_score"),
    }


def location_hit(h: dict) -> dict:
    s = h["_source"]
    contents = s.get("contents") or []
    lng, lat = ((s.get("location") or {}).get("coordinates") or [None, None])[:2]
    return {
        "kind": "location", "id": h["_id"], "name": s.get("name"),
        "category": CATEGORY_KO.get(s.get("category"), s.get("category")),   # 영문 코드 → 한글 (be-content 와 같은 표)
        "address": s.get("address_road"), "region": s.get("sido_short"), "sigungu": s.get("sgg_name"),
        "title": contents[0].get("title") if contents else None,   # 대표 작품(인기순 첫 번째)
        "lat": lat, "lng": lng, "score": h.get("_score"),
    }


# 8. 자동완성 ----------------------------------------------------------------
@app.get("/api/v1/search/suggest", summary="검색어 자동완성 (작품·장소 각 5개)")
async def suggest(req: Request, q: str = Query(..., min_length=1, max_length=50)):
    q = norm(q)

    async def load():
        es = req.app.state.stores.es
        # bool_prefix: 마지막 단어를 접두어로 본다("도깨" → "도깨비"). search_as_you_type 매핑이라 빠르다.
        # 두 인덱스를 msearch 한 번으로 조회해 왕복을 줄인다.
        body = []
        for index, fields, source in ((CONTENT_INDEX, CONTENT_SUGGEST, CONTENT_SOURCE),
                                      (LOCATION_INDEX, LOCATION_SUGGEST, LOCATION_SOURCE)):
            body += [{"index": index}, {
                "size": 5, "_source": source,
                "query": {"multi_match": {"query": q, "type": "bool_prefix", "fields": fields}},
            }]
        res = await es.msearch(searches=body)
        contents, locs = responses(res)
        return {
            "contents": [content_hit(h) for h in contents.get("hits", {}).get("hits", [])],
            "locations": [location_hit(h) for h in locs.get("hits", {}).get("hits", [])],
        }

    return await req.app.state.cache.get_or_load("suggest", hkey(q), TTL_SUGGEST, load)


# 9. 검색 --------------------------------------------------------------------
@app.get("/api/v1/search", summary="작품·장소 검색")
async def search(req: Request, q: str = Query(..., min_length=1, max_length=100),
                 kind: str = Query("all", pattern="^(all|content|location)$"),
                 page: int = Query(1, ge=1, le=50), size: int = Query(10, ge=1, le=30)):
    q = norm(q)

    async def load():
        es = req.app.state.stores.es
        targets = []
        if kind in ("all", "content"):
            targets.append(("contents", CONTENT_INDEX, CONTENT_SEARCH, CONTENT_SOURCE, content_hit))
        if kind in ("all", "location"):
            targets.append(("locations", LOCATION_INDEX, LOCATION_SEARCH, LOCATION_SOURCE, location_hit))
        body = []
        for _, index, fields, source, _ in targets:
            body += [{"index": index}, {
                "from": (page - 1) * size, "size": size, "_source": source,
                "track_total_hits": True,
                "query": {"bool": {"should": [
                    # 정확히 일치하는 구가 맨 위로 오게 하고, 나머지는 단어 일치로 넓게 잡는다.
                    {"multi_match": {"query": q, "type": "phrase", "fields": fields, "boost": 2}},
                    {"multi_match": {"query": q, "type": "best_fields", "fields": fields,
                                     "operator": "and"}},
                    {"multi_match": {"query": q, "type": "bool_prefix", "fields": fields}},
                ], "minimum_should_match": 1}},
            }]
        res = await es.msearch(searches=body)
        out = {"q": q, "page": page, "size": size}
        for (name, _, _, _, shape), r in zip(targets, responses(res)):
            hits = r.get("hits", {})
            out[name] = {"total": hits.get("total", {}).get("value", 0),
                         "items": [shape(h) for h in hits.get("hits", [])]}
        return out

    return await req.app.state.cache.get_or_load(
        "search", f"{kind}:{page}:{size}:{hkey(q)}", TTL_SEARCH, load)

