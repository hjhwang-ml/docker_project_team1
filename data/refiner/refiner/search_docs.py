"""MongoDB scenespot_search (검색용) 다시 만들기 — Monstache 가 이 DB만 Elasticsearch 로 복사한다 (DB_설계.md 3-1).

_id = MariaDB content_id / location_id 를 문자열로 (ES _id 와 같은 값, B1-1).
MariaDB 를 다 쓴 뒤 MariaDB 에서 읽어 만든다 → 두 저장소 내용이 어긋나지 않는다.
"""
import logging
from datetime import datetime, timezone

from pymongo import ReplaceOne

log = logging.getLogger("refiner")


def _split(v):
    return [x for x in (v or "").split("\x1f") if x]


def _bulk(coll, docs):
    ids = [d["_id"] for d in docs]
    for i in range(0, len(docs), 1000):
        coll.bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs[i:i + 1000]], ordered=False)
    removed = coll.delete_many({"_id": {"$nin": ids}}).deleted_count   # MariaDB 에서 빠진(숨김 포함) 문서 정리
    return len(docs), removed


def build(cur, search_db):
    now = datetime.now(timezone.utc)
    cur.execute("SET SESSION group_concat_max_len = 65535")
    cur.execute("""
        SELECT c.content_id, c.title, c.original_title, c.content_type, c.release_year, c.poster_path, c.kmdb_poster_url,
               CAST(c.popularity AS DOUBLE),
               (SELECT GROUP_CONCAT(g.name ORDER BY g.name SEPARATOR 0x1f) FROM content_genre cg JOIN genre g USING (genre_id)
                 WHERE cg.content_id = c.content_id),
               (SELECT GROUP_CONCAT(p.name ORDER BY cc.ord SEPARATOR 0x1f) FROM content_cast cc JOIN person p USING (person_id)
                 WHERE cc.content_id = c.content_id AND cc.ord < 5),
               (SELECT GROUP_CONCAT(DISTINCT o.name ORDER BY o.name SEPARATOR 0x1f) FROM content_provider cp JOIN ott_provider o USING (provider_id)
                 WHERE cp.content_id = c.content_id AND cp.offer_type = 'flatrate'),
               (SELECT COUNT(DISTINCT cl.location_id) FROM content_location cl WHERE cl.content_id = c.content_id)
        FROM content c WHERE c.in_service = 1""")
    contents = [{
        "_id": str(r[0]), "content_id": r[0], "title": r[1], "original_title": r[2], "content_type": r[3],
        "release_year": r[4], "poster_path": r[5], "kmdb_poster_url": r[6], "popularity": r[7] or 0.0,
        "genres": _split(r[8]), "cast": _split(r[9]), "ott": _split(r[10]), "location_count": r[11], "updated_at": now,
    } for r in cur.fetchall()]

    cur.execute("""
        SELECT DISTINCT cl.location_id, c.content_id, c.title, COALESCE(c.popularity, 0)
        FROM content_location cl JOIN content c ON c.content_id = cl.content_id WHERE c.in_service = 1""")
    by_loc = {}
    for lid, cid, title, pop in cur.fetchall():
        by_loc.setdefault(lid, []).append((float(pop), cid, title))
    cur.execute("""
        SELECT l.location_id, l.name, l.category, l.is_landmark, COALESCE(l.address_road, l.address_jibun),
               r.sido_short, r.sgg_name, CAST(l.lat AS DOUBLE), CAST(l.lng AS DOUBLE)
        FROM location l LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code""")
    locations = []
    for lid, name, cat, landmark, addr, sido, sgg, lat, lng in cur.fetchall():
        cs = sorted(by_loc.get(lid, []), reverse=True)[:10]          # 인기 작품 순 10개까지
        locations.append({
            "_id": str(lid), "location_id": lid, "name": name, "category": cat, "is_landmark": bool(landmark),
            "address_road": addr, "sido_short": sido, "sgg_name": sgg,
            "location": {"type": "Point", "coordinates": [lng, lat]},   # GeoJSON: [경도, 위도]
            "contents": [{"content_id": c, "title": t} for _, c, t in cs], "updated_at": now,
        })

    nc, rc = _bulk(search_db.search_content, contents)
    nl, rl = _bulk(search_db.search_location, locations)
    log.info("검색용: search_content %d (삭제 %d), search_location %d (삭제 %d)", nc, rc, nl, rl)
    return {"search_content": nc, "search_location": nl, "search_removed": rc + rl}
