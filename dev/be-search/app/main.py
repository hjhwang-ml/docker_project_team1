"""be-search: 자동완성·검색 API.

Elasticsearch 별칭(contents, locations)으로 조회한다. 재색인할 때 별칭만 옮기면 코드는 그대로다.
ES 문서는 Monstache가 Mongo 원본(봉투 형식)을 그대로 복사한 것이라, 필드는 payload.* 아래에 있다.
원본 필드 이름은 데이터 소스마다 다를 수 있어서(TMDB 영화는 title, TV는 name) 검색 필드를
환경변수로 바꿀 수 있게 했다. 매핑이 확정되면 기본값만 맞추면 된다.
"""
import logging

from fastapi import HTTPException, Query, Request

from scenespot_common.app import create_app
from scenespot_common.cache import hkey
from scenespot_common.settings import env

app = create_app("be-search", {"es", "valkey"})

CONTENT_INDEX = env("ES_CONTENT_ALIAS", "contents")
LOCATION_INDEX = env("ES_LOCATION_ALIAS", "locations")
# 검색 필드와 가중치(^N). 제목이 일치하는 결과를 원제·주소보다 위로 올린다.
# TMDB는 영화 제목이 title, TV 제목이 name이라 둘 다 같은 가중치를 준다.
CONTENT_SEARCH = env("ES_CONTENT_FIELDS",
                     "payload.title^3,payload.name^3,payload.original_title^2,payload.original_name^2").split(",")
LOCATION_SEARCH = env("ES_LOCATION_FIELDS", "payload.name^3,payload.title^2,payload.address").split(",")
# 화면 표시용 이름은 가중치를 뗀 필드 순서대로 처음 값이 있는 것을 쓴다.
CONTENT_FIELDS = [f.split("^")[0] for f in CONTENT_SEARCH]
LOCATION_FIELDS = [f.split("^")[0] for f in LOCATION_SEARCH]

TTL_SUGGEST = 300   # 자동완성: 5분 — 입력 한 글자마다 호출돼 요청 수가 가장 많고, 같은 접두어가 반복됨
TTL_SEARCH = 120    # 검색: 2분 — 조합(검색어·종류·페이지)이 많아 적중률이 낮으므로 짧게
TMDB_IMG = "https://image.tmdb.org/t/p/w185"


def first(src: dict, dotted_fields: list[str]):
    for f in dotted_fields:
        cur = src
        for part in f.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur:
            return cur
    return None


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


def content_hit(h: dict) -> dict:
    s = h["_source"]
    poster = (s.get("payload") or {}).get("poster_path")
    return {
        "kind": "content", "id": h["_id"], "type": s.get("type"),
        "title": first(s, CONTENT_FIELDS),
        "poster_url": (TMDB_IMG + poster) if poster and poster.startswith("/") else poster,
        "score": h.get("_score"),
    }


def location_hit(h: dict) -> dict:
    s = h["_source"]
    p = s.get("payload") or {}
    return {
        "kind": "location", "id": h["_id"], "name": first(s, LOCATION_FIELDS),
        "address": p.get("address"), "region": p.get("region"), "title": p.get("title"),
        "score": h.get("_score"),
    }


# 8. 자동완성 ----------------------------------------------------------------
@app.get("/api/v1/search/suggest", summary="검색어 자동완성 (작품·장소 각 5개)")
async def suggest(req: Request, q: str = Query(..., min_length=1, max_length=50)):
    q = norm(q)

    async def load():
        es = req.app.state.stores.es
        # bool_prefix: 마지막 단어를 접두어로 본다("도깨" → "도깨비"). 일반 text 필드에서도 동작하고
        # search_as_you_type 매핑이면 더 빨라진다. 두 인덱스를 msearch 한 번으로 조회해 왕복을 줄인다.
        body = []
        for index, fields in ((CONTENT_INDEX, CONTENT_SEARCH), (LOCATION_INDEX, LOCATION_SEARCH)):
            body += [{"index": index}, {
                "size": 5, "_source": ["type", "payload"],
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
            targets.append(("contents", CONTENT_INDEX, CONTENT_SEARCH, content_hit))
        if kind in ("all", "location"):
            targets.append(("locations", LOCATION_INDEX, LOCATION_SEARCH, location_hit))
        body = []
        for _, index, fields, _ in targets:
            body += [{"index": index}, {
                "from": (page - 1) * size, "size": size, "_source": ["type", "payload"],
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
        for (name, _, _, shape), r in zip(targets, responses(res)):
            hits = r.get("hits", {})
            out[name] = {"total": hits.get("total", {}).get("value", 0),
                         "items": [shape(h) for h in hits.get("hits", [])]}
        return out

    return await req.app.state.cache.get_or_load(
        "search", f"{kind}:{page}:{size}:{hkey(q)}", TTL_SEARCH, load)
