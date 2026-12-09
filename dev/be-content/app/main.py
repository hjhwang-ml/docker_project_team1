"""be-content: 작품·장소 조회 API (읽기 전용).

MariaDB(정제 데이터, 읽기 주소) + MongoDB(이미지·출연진·예고편 같은 표시용 원본) + Valkey(캐시).
쓰기가 없으므로 MARIADB_READ_HOST(스웜에서는 slave)만 쓴다.
"""
import json
import logging
import math
import time
from typing import Annotated

from fastapi import HTTPException, Path, Query, Request
from pymongo.errors import ConnectionFailure
from sqlalchemy import text

from scenespot_common import ID_PATTERN
from scenespot_common.app import create_app

app = create_app("be-content", {"mariadb", "mongo", "valkey"})
log = logging.getLogger("be-content")

ContentId = Annotated[str, Path(pattern=ID_PATTERN, examples=["sample:tv:1"])]
LocationId = Annotated[str, Path(pattern=ID_PATTERN, examples=["sample:location:1"])]

# 캐시 TTL(초). 근거: 원천 데이터는 refiner가 배치로 갱신하므로 몇 분~1시간 늦어도 서비스에 문제가 없다.
TTL_LIST = 600       # 목록·통계: 10분 — 여러 행을 집계하는 무거운 쿼리, 홈 화면마다 호출됨
TTL_DETAIL = 3600    # 단건 상세: 1시간 — 거의 바뀌지 않음, 키 수가 많아도 TTL로 자연 정리
TMDB_IMG = "https://image.tmdb.org/t/p/"
mongo_skip_until = 0.0


def img(path: str | None, size: str) -> str | None:
    """TMDB는 /abc.jpg 같은 경로만 주므로 전체 URL로 바꾼다. 이미 URL이면 그대로."""
    if not path:
        return None
    return path if path.startswith("http") else f"{TMDB_IMG}{size}{path}"


async def rows(req: Request, sql: str, **params) -> list[dict]:
    async with req.app.state.stores.db_ro.connect() as conn:
        res = await conn.execute(text(sql), params)
        return [dict(r._mapping) for r in res]


def as_json(value):
    if value is None or isinstance(value, (list, dict)):
        return value or []
    return json.loads(value)


LOC_COLS = ("l.id, l.name, l.address, l.region, l.sigungu, CAST(l.lat AS DOUBLE) AS lat, CAST(l.lng AS DOUBLE) AS lng, "
            "l.category, l.opening_hours, l.image_url")
# 회차 정렬용: '2,3,4,6' → 2 (회차 없음은 맨 뒤)
FIRST_EP = "CAST(NULLIF(SUBSTRING_INDEX(cl.episodes, ',', 1), '') AS UNSIGNED)"


def episodes(value: str | None) -> list[int]:
    return [int(x) for x in (value or "").split(",") if x.strip().isdigit()]


# 1. 지역 통계 ---------------------------------------------------------------
@app.get("/api/v1/regions/stats", summary="지역별 촬영지 수 (홈 지도·차트)")
async def region_stats(req: Request):
    async def load():
        return await rows(req, """
            SELECT region, COUNT(*) AS location_count
            FROM locations GROUP BY region ORDER BY location_count DESC""")
    return await req.app.state.cache.get_or_load("regions", "stats", TTL_LIST, load)


# 2. 인기 작품 ---------------------------------------------------------------
@app.get("/api/v1/contents/popular", summary="인기 작품 (촬영지가 있는 작품만)")
async def popular(req: Request, limit: int = Query(12, ge=1, le=50),
                  type: str | None = Query(None, pattern="^(movie|tv)$")):
    async def load():
        # 화면에는 로케이션 정보가 있는 작품만 노출하기로 했으므로 EXISTS로 거른다.
        out = await rows(req, f"""
            SELECT c.id, c.type, c.title, c.poster_url, c.release_date, CAST(c.popularity AS DOUBLE) AS popularity,
                   (SELECT COUNT(*) FROM content_locations cl WHERE cl.content_id = c.id) AS location_count
            FROM contents c
            WHERE EXISTS (SELECT 1 FROM content_locations cl WHERE cl.content_id = c.id)
              {"AND c.type = :type" if type else ""}
            ORDER BY c.popularity DESC LIMIT :limit""", limit=limit, type=type)
        for r in out:
            r["poster_url"] = img(r["poster_url"], "w342")
        return out
    return await req.app.state.cache.get_or_load("popular", f"{type or 'all'}:{limit}", TTL_LIST, load)


# 3. 작품 상세 ---------------------------------------------------------------
@app.get("/api/v1/contents/{content_id}", summary="작품 상세 (MariaDB + Mongo 표시 데이터)")
async def content_detail(req: Request, content_id: ContentId):
    async def load():
        found = await rows(req, """
            SELECT c.id, c.type, c.title, c.original_title, c.overview, c.poster_url, c.release_date,
                   CAST(c.popularity AS DOUBLE) AS popularity, c.ott_providers,
                   (SELECT COUNT(*) FROM content_locations cl WHERE cl.content_id = c.id) AS location_count
            FROM contents c WHERE c.id = :id""", id=content_id)
        if not found:
            return None
        c = found[0]
        c["poster_url"] = img(c["poster_url"], "w500")
        c["ott_providers"] = as_json(c["ott_providers"])
        c["genres"] = [g["genre"] for g in await rows(
            req, "SELECT genre FROM content_genres WHERE content_id = :id ORDER BY genre", id=content_id)]

        # 정제가 필요 없는 표시용 데이터(배경 이미지·출연진·예고편)는 Mongo 원본에서 바로 읽는다.
        # Mongo가 장애여도 작품 기본 정보는 보여 준다(부분 응답). 대신 이 결과는 캐시하지 않는다.
        # 간단한 회로 차단기: 한 번 실패하면 30초 동안은 Mongo를 건너뛴다.
        # 장애 중에 요청마다 연결 대기(3초)를 반복해 응답이 느려지는 것을 막는다.
        global mongo_skip_until
        try:
            if time.monotonic() < mongo_skip_until:
                raise ConnectionFailure("circuit open")
            raw = await req.app.state.stores.mongo_db.raw_contents.find_one(
                {"_id": content_id},
                {"payload.backdrop_path": 1, "payload.credits.cast": {"$slice": 10}, "payload.videos.results": 1},
            ) or {}
            c["extras_available"] = True
        except ConnectionFailure as e:
            if str(e) != "circuit open":
                mongo_skip_until = time.monotonic() + 30
                log.warning("mongo 장애 — 30초간 기본 정보만 응답", extra={"extra_fields": {"id": content_id}})
            raw, c["extras_available"], c["_nocache"] = {}, False, True
        p = raw.get("payload", {})
        c["backdrop_url"] = img(p.get("backdrop_path"), "w1280")
        c["cast"] = [{"name": a.get("name"), "character": a.get("character"),
                      "profile_url": img(a.get("profile_path"), "w185")}
                     for a in p.get("credits", {}).get("cast", [])]
        trailer = next((v for v in p.get("videos", {}).get("results", [])
                        if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser")), None)
        c["trailer_youtube_key"] = trailer.get("key") if trailer else None
        return c

    data = await req.app.state.cache.get_or_load("content", content_id, TTL_DETAIL, load)
    if data is None:
        raise HTTPException(404, "작품을 찾을 수 없습니다")
    return data


# 4. 작품별 촬영지 ------------------------------------------------------------
@app.get("/api/v1/contents/{content_id}/locations", summary="작품별 촬영지 목록 (회차순 또는 지역순)")
async def content_locations(req: Request, content_id: ContentId,
                            sort: str = Query("episode", pattern="^(episode|region)$")):
    order = (f"{FIRST_EP} IS NULL, {FIRST_EP}, l.name" if sort == "episode"
             else "l.region, l.sigungu, l.name")

    async def load():
        out = await rows(req, f"""
            SELECT {LOC_COLS}, cl.scene, cl.episodes
            FROM content_locations cl JOIN locations l ON l.id = cl.location_id
            WHERE cl.content_id = :id ORDER BY {order}""", id=content_id)
        for r in out:
            r["episodes"] = episodes(r["episodes"])
            r["image_url"] = img(r["image_url"], "w300")
        return out
    return await req.app.state.cache.get_or_load("content_locations", f"{content_id}:{sort}", TTL_DETAIL, load)


# 5. 장소 상세 ---------------------------------------------------------------
@app.get("/api/v1/locations/{location_id}", summary="장소 상세 (이곳에서 촬영한 작품 포함)")
async def location_detail(req: Request, location_id: LocationId):
    async def load():
        found = await rows(req, f"SELECT {LOC_COLS}, l.description, l.phone FROM locations l WHERE l.id = :id",
                           id=location_id)
        if not found:
            return None
        loc = found[0]
        loc["image_url"] = img(loc["image_url"], "w780")
        # 상세 패널의 'OTT에서 보기' 버튼을 위해 작품별 제공처도 함께 준다
        loc["contents"] = await rows(req, """
            SELECT c.id, c.type, c.title, c.poster_url, c.ott_providers, cl.scene, cl.episodes
            FROM content_locations cl JOIN contents c ON c.id = cl.content_id
            WHERE cl.location_id = :id ORDER BY c.popularity DESC""", id=location_id)
        for c in loc["contents"]:
            c["poster_url"] = img(c["poster_url"], "w185")
            c["ott_providers"] = as_json(c["ott_providers"])
            c["episodes"] = episodes(c["episodes"])
        return loc

    data = await req.app.state.cache.get_or_load("location", location_id, TTL_DETAIL, load)
    if data is None:
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    return data


# 6. 주변 촬영지 -------------------------------------------------------------
@app.get("/api/v1/locations/{location_id}/nearby", summary="주변 촬영지 (반경 내 거리순)")
async def nearby(req: Request, location_id: LocationId,
                 radius_m: int = Query(3000, ge=100, le=20000), limit: int = Query(10, ge=1, le=50)):
    async def load():
        base = await rows(req, "SELECT CAST(lat AS DOUBLE) AS lat, CAST(lng AS DOUBLE) AS lng "
                               "FROM locations WHERE id = :id", id=location_id)
        if not base:
            return None
        lat, lng = base[0]["lat"], base[0]["lng"]
        # 먼저 위경도 사각형으로 좁혀 (lat, lng) 인덱스를 타게 하고, 그 안에서만 실제 거리를 계산한다.
        # 10만 건 전체에 거리 함수를 돌리지 않기 위해서다.
        dlat = radius_m / 111_320
        dlng = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
        return await rows(req, f"""
            SELECT {LOC_COLS},
                   ROUND(ST_Distance_Sphere(POINT(l.lng, l.lat), POINT(:lng, :lat))) AS distance_m
            FROM locations l
            WHERE l.lat BETWEEN :lat - :dlat AND :lat + :dlat
              AND l.lng BETWEEN :lng - :dlng AND :lng + :dlng
              AND l.id <> :id
            HAVING distance_m <= :r
            ORDER BY distance_m LIMIT :limit""",
            id=location_id, lat=lat, lng=lng, dlat=dlat, dlng=dlng, r=radius_m, limit=limit)

    data = await req.app.state.cache.get_or_load(
        "nearby", f"{location_id}:{radius_m}:{limit}", TTL_DETAIL, load)
    if data is None:
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    return data


# 7. 지역별 촬영지 / 지도 영역 조회 ------------------------------------------
@app.get("/api/v1/locations", summary="지역별 촬영지 또는 지도 화면 영역 안의 촬영지")
async def locations(req: Request,
                    region: str | None = Query(None, max_length=20, examples=["서울"]),
                    bbox: str | None = Query(None, description="지도 영역 sw_lat,sw_lng,ne_lat,ne_lng",
                                             pattern=r"^-?\d+(\.\d+)?(,-?\d+(\.\d+)?){3}$"),
                    limit: int = Query(200, ge=1, le=300)):
    if not region and not bbox:
        raise HTTPException(422, "region 또는 bbox 중 하나는 필요합니다")
    where, params = [], {"limit": limit}
    if region:
        where.append("l.region = :region")
        params["region"] = region
    if bbox:
        sw_lat, sw_lng, ne_lat, ne_lng = map(float, bbox.split(","))
        where.append("l.lat BETWEEN :sw_lat AND :ne_lat AND l.lng BETWEEN :sw_lng AND :ne_lng")
        params.update(sw_lat=sw_lat, sw_lng=sw_lng, ne_lat=ne_lat, ne_lng=ne_lng)

    async def load():
        return await rows(req, f"""
            SELECT {LOC_COLS},
                   (SELECT c.title FROM content_locations cl JOIN contents c ON c.id = cl.content_id
                    WHERE cl.location_id = l.id ORDER BY c.popularity DESC LIMIT 1) AS top_title
            FROM locations l WHERE {" AND ".join(where)}
            ORDER BY l.name LIMIT :limit""", **params)

    # 지도 영역(bbox) 조회는 사용자가 지도를 움직일 때마다 값이 달라 캐시 적중률이 거의 0이다.
    # 키만 쌓여 메모리를 쓰므로 bbox 조회는 캐시하지 않고, 지역 조회만 캐시한다.
    if bbox:
        return await load()
    return await req.app.state.cache.get_or_load("region_locations", f"{region}:{limit}", TTL_LIST, load)
