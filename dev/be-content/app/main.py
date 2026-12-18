"""be-content: 작품·장소 조회 API (읽기 전용).

MariaDB(수집 파트 테이블: content, location, content_location …) + Valkey(캐시).
배경 이미지·출연진·예고편도 정제기가 MariaDB 에 넣어 두므로 MongoDB 는 읽지 않는다.
쓰기가 없으므로 MARIADB_READ_HOST(스웜에서는 slave)만 쓴다.
SQL 근거: data 파트 '백엔드 연동 안내서' 3-1 (test 서버 MariaDB 에서 실행 확인).
"""
import json
import logging
import math
from typing import Annotated

from fastapi import HTTPException, Path, Query, Request
from sqlalchemy import text

from scenespot_common import ID_PATTERN, category_sql
from scenespot_common.app import create_app

app = create_app("be-content", {"mariadb", "valkey"})
log = logging.getLogger("be-content")

ContentId = Annotated[str, Path(pattern=ID_PATTERN, examples=["119"])]
LocationId = Annotated[str, Path(pattern=ID_PATTERN, examples=["52"])]

# 캐시 TTL(초). 근거: 원천 데이터는 refiner가 배치로 갱신하므로 몇 분~1시간 늦어도 서비스에 문제가 없다.
TTL_LIST = 600       # 목록·통계: 10분 — 여러 행을 집계하는 무거운 쿼리, 홈 화면마다 호출됨
TTL_DETAIL = 3600    # 단건 상세: 1시간 — 거의 바뀌지 않음, 키 수가 많아도 TTL로 자연 정리
TMDB_IMG = "https://image.tmdb.org/t/p/"


def img(path: str | None, size: str) -> str | None:
    """TMDB는 /abc.jpg 같은 경로만 주므로 전체 URL로 바꾼다. 이미 URL이면(KMDb 포스터) 그대로."""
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


# 공통 촬영지 컬럼: 시도·시군구는 region_sgg 에서 (주소를 못 찾은 장소는 NULL → LEFT JOIN)
LOC_COLS = ("l.location_id AS id, l.name, COALESCE(l.address_road, l.address_jibun) AS address, "
            "r.sido_short AS region, r.sgg_name AS sigungu, "
            "CAST(l.lat AS DOUBLE) AS lat, CAST(l.lng AS DOUBLE) AS lng, "
            f"{category_sql()}, l.open_hours AS opening_hours, NULL AS image_url")
LOC_FROM = "location l LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code"
# 작품 행: TMDB 포스터가 없으면 KMDb 포스터
POSTER = "COALESCE(c.poster_path, c.kmdb_poster_url) AS poster_url"
# content_location 은 원본 기록 1건이 1행(회차마다 1행) → 작품·장소 쌍으로 묶어 '2,3,4' 모양을 만든다
EPISODES = "GROUP_CONCAT(DISTINCT cl.episode_no ORDER BY cl.episode_no) AS episodes"


def episodes(value: str | None) -> list[int]:
    return [int(x) for x in (value or "").split(",") if x.strip().isdigit()]


# 1. 지역 통계 ---------------------------------------------------------------
@app.get("/api/v1/regions/stats", summary="지역별 촬영지 수 (홈 지도·차트)")
async def region_stats(req: Request):
    async def load():
        # 시도를 못 찾은 장소(sgg_code NULL)는 칩에 'null' 로 나오지 않게 뺀다
        return await rows(req, """
            SELECT r.sido_short AS region, COUNT(*) AS location_count
            FROM location l JOIN region_sgg r ON r.sgg_code = l.sgg_code
            GROUP BY r.sido_short ORDER BY location_count DESC""")
    return await req.app.state.cache.get_or_load("regions", "stats", TTL_LIST, load)


# 2. 인기 작품 ---------------------------------------------------------------
@app.get("/api/v1/contents/popular", summary="인기 작품 (촬영지가 있는 작품만)")
async def popular(req: Request, limit: int = Query(12, ge=1, le=50),
                  type: str | None = Query(None, pattern="^(movie|drama|show)$")):
    async def load():
        # 화면에는 로케이션 정보가 있는 작품만, 서비스 중(in_service=1)인 작품만 노출한다.
        out = await rows(req, f"""
            SELECT c.content_id AS id, c.content_type AS type, c.title, {POSTER}, c.release_date,
                   CAST(COALESCE(c.popularity, 0) AS DOUBLE) AS popularity,
                   (SELECT COUNT(DISTINCT cl.location_id) FROM content_location cl
                     WHERE cl.content_id = c.content_id) AS location_count
            FROM content c
            WHERE c.in_service = 1
              AND EXISTS (SELECT 1 FROM content_location cl WHERE cl.content_id = c.content_id)
              {"AND c.content_type = :type" if type else ""}
            ORDER BY c.popularity DESC LIMIT :limit""", limit=limit, type=type)
        for r in out:
            r["poster_url"] = img(r["poster_url"], "w342")
        return out
    return await req.app.state.cache.get_or_load("popular", f"{type or 'all'}:{limit}", TTL_LIST, load)


# 3. 작품 상세 ---------------------------------------------------------------
@app.get("/api/v1/contents/{content_id}", summary="작품 상세 (출연진·예고편·OTT 포함)")
async def content_detail(req: Request, content_id: ContentId):
    async def load():
        found = await rows(req, f"""
            SELECT c.content_id AS id, c.content_type AS type,
                   c.title, c.original_title, c.overview, c.release_date, c.director, c.runtime,
                   {POSTER}, c.backdrop_path, c.trailer_key,
                   CAST(COALESCE(c.popularity, 0) AS DOUBLE) AS popularity,
                   (SELECT JSON_ARRAYAGG(JSON_OBJECT('name', o.name, 'logo_path', o.logo_path,
                                                     'offer_type', cp.offer_type, 'url', c.watch_link))
                      FROM content_provider cp JOIN ott_provider o USING (provider_id)
                     WHERE cp.content_id = c.content_id) AS ott_providers,
                   (SELECT COUNT(DISTINCT cl.location_id) FROM content_location cl
                     WHERE cl.content_id = c.content_id) AS location_count
            FROM content c WHERE c.content_id = :id AND c.in_service = 1""", id=content_id)
        if not found:
            return None
        c = found[0]
        c["poster_url"] = img(c["poster_url"], "w500")
        c["backdrop_url"] = img(c.pop("backdrop_path"), "w1280")
        c["trailer_youtube_key"] = c.pop("trailer_key")   # 정제기가 YouTube 공식 예고편을 이미 골라 둠
        c["ott_providers"] = as_json(c["ott_providers"])
        c["genres"] = [g["genre"] for g in await rows(req, """
            SELECT g.name AS genre FROM content_genre cg JOIN genre g USING (genre_id)
            WHERE cg.content_id = :id ORDER BY g.name""", id=content_id)]
        cast = await rows(req, """
            SELECT p.name, cc.character_name AS `character`, p.profile_path
            FROM content_cast cc JOIN person p USING (person_id)
            WHERE cc.content_id = :id ORDER BY cc.ord LIMIT 10""", id=content_id)
        c["cast"] = [{"name": a["name"], "character": a["character"],
                      "profile_url": img(a["profile_path"], "w185")} for a in cast]
        c["extras_available"] = True   # 예전 Mongo 부분 응답 표시용 키 (프론트 호환). 이제 항상 전체 응답
        return c

    data = await req.app.state.cache.get_or_load("content", content_id, TTL_DETAIL, load)
    if data is None:
        raise HTTPException(404, "작품을 찾을 수 없습니다")
    return data


# 4. 작품별 촬영지 ------------------------------------------------------------
@app.get("/api/v1/contents/{content_id}/locations", summary="작품별 촬영지 목록 (회차순 또는 지역순)")
async def content_locations(req: Request, content_id: ContentId,
                            sort: str = Query("episode", pattern="^(episode|region)$")):
    # 회차순: 가장 이른 회차 기준, 회차 없는 장소는 맨 뒤 (episodes 별칭은 ORDER BY 식에 못 씀 → MIN 사용)
    order = ("MIN(cl.episode_no) IS NULL, MIN(cl.episode_no), l.name" if sort == "episode"
             else "r.sido_short, r.sgg_name, l.name")

    async def load():
        out = await rows(req, f"""
            SELECT {LOC_COLS}, MIN(cl.scene_desc) AS scene, {EPISODES}
            FROM content_location cl
            JOIN location l ON l.location_id = cl.location_id
            LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code
            WHERE cl.content_id = :id
            GROUP BY l.location_id ORDER BY {order}""", id=content_id)
        for r in out:
            r["episodes"] = episodes(r["episodes"])
        return out
    return await req.app.state.cache.get_or_load("content_locations", f"{content_id}:{sort}", TTL_DETAIL, load)


# 5. 장소 상세 ---------------------------------------------------------------
@app.get("/api/v1/locations/{location_id}", summary="장소 상세 (이곳에서 촬영한 작품 포함)")
async def location_detail(req: Request, location_id: LocationId):
    async def load():
        found = await rows(req, f"""
            SELECT {LOC_COLS}, NULL AS description, l.phone, l.break_time, l.holiday, l.is_landmark
            FROM {LOC_FROM} WHERE l.location_id = :id""", id=location_id)
        if not found:
            return None
        loc = found[0]
        loc["is_landmark"] = bool(loc["is_landmark"])
        # 상세 패널의 'OTT에서 보기' 버튼을 위해 작품별 제공처도 함께 준다
        loc["contents"] = await rows(req, f"""
            SELECT c.content_id AS id, c.content_type AS type, c.title, {POSTER},
                   (SELECT JSON_ARRAYAGG(JSON_OBJECT('name', o.name, 'url', c.watch_link))
                      FROM content_provider cp JOIN ott_provider o USING (provider_id)
                     WHERE cp.content_id = c.content_id) AS ott_providers,
                   MIN(cl.scene_desc) AS scene, {EPISODES}
            FROM content_location cl JOIN content c ON c.content_id = cl.content_id
            WHERE cl.location_id = :id AND c.in_service = 1
            GROUP BY c.content_id ORDER BY c.popularity DESC""", id=location_id)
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
                               "FROM location WHERE location_id = :id", id=location_id)
        if not base:
            return None
        lat, lng = base[0]["lat"], base[0]["lng"]
        # 먼저 위경도 사각형으로 좁혀 (lat, lng) 인덱스를 타게 하고, 그 안에서만 실제 거리를 계산한다.
        # 전체 장소에 거리 함수를 돌리지 않기 위해서다.
        dlat = radius_m / 111_320
        dlng = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
        return await rows(req, f"""
            SELECT {LOC_COLS},
                   ROUND(ST_Distance_Sphere(POINT(l.lng, l.lat), POINT(:lng, :lat))) AS distance_m
            FROM {LOC_FROM}
            WHERE l.lat BETWEEN :lat - :dlat AND :lat + :dlat
              AND l.lng BETWEEN :lng - :dlng AND :lng + :dlng
              AND l.location_id <> :id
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
        where.append("r.sido_short = :region")
        params["region"] = region
    if bbox:
        sw_lat, sw_lng, ne_lat, ne_lng = map(float, bbox.split(","))
        where.append("l.lat BETWEEN :sw_lat AND :ne_lat AND l.lng BETWEEN :sw_lng AND :ne_lng")
        params.update(sw_lat=sw_lat, sw_lng=sw_lng, ne_lat=ne_lat, ne_lng=ne_lng)

    async def load():
        return await rows(req, f"""
            SELECT {LOC_COLS},
                   (SELECT c.title FROM content_location cl JOIN content c ON c.content_id = cl.content_id
                     WHERE cl.location_id = l.location_id AND c.in_service = 1
                     ORDER BY c.popularity DESC LIMIT 1) AS top_title
            FROM {LOC_FROM} WHERE {" AND ".join(where)}
            ORDER BY l.name LIMIT :limit""", **params)

    # 지도 영역(bbox) 조회는 사용자가 지도를 움직일 때마다 값이 달라 캐시 적중률이 거의 0이다.
    # 키만 쌓여 메모리를 쓰므로 bbox 조회는 캐시하지 않고, 지역 조회만 캐시한다.
    if bbox:
        return await load()
    return await req.app.state.cache.get_or_load("region_locations", f"{region}:{limit}", TTL_LIST, load)

