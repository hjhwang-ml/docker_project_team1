"""SceneSpot 정제기 (한 번 돌고 끝나는 작업)

MongoDB scenespot_raw(원본) → MariaDB scenespot(서비스 19개 테이블) + MongoDB scenespot_search(검색용)
외부 API·Kafka 는 쓰지 않는다 (방식 A, DB_설계.md C3-1). 여러 번 돌려도 결과가 같다(키 기준 갱신).

순서: 시군구 → 작품 매칭·작품·장르·출연 → 매칭표 → OTT → 장소·작품-장소 → 검색용 문서
단계마다 commit 한다. 실패하면 etl_log 에 fail 로 남기고 종료 코드 1.
"""
import json
import logging
import sys
import time

from . import search_docs
from .common import connect_mariadb, connect_mongo, env, setup_logging
from .contents import Contents
from .locations import Locations
from .regions import Regions, default_path

log = logging.getLogger("refiner")


def main():
    setup_logging()
    t0 = time.monotonic()
    db = connect_mariadb()
    cur = db.cursor()
    mongo = connect_mongo()
    raw = mongo[env("RAW_DB", "scenespot_raw")]
    search = mongo[env("SEARCH_DB", "scenespot_search")]

    cur.execute("INSERT INTO etl_log (job, started_at, status) VALUES ('refine', NOW(), 'running')")
    log_id = cur.lastrowid
    db.commit()
    summary = {"job": "refine", "etl_log_id": log_id}
    status, message = "success", ""
    try:
        regions = Regions(env("REGION_CSV", default_path()))
        summary["region_sgg"] = regions.load(cur)
        db.commit()

        c = Contents(cur, raw)
        c.resolve()
        c.build()
        db.commit()
        summary["content_source"] = c.save_sources()
        db.commit()
        c.providers()
        db.commit()
        summary["contents"] = c.stats
        if c.unmapped_genres:
            summary["kmdb_unmapped_genres"] = sorted(c.unmapped_genres)[:30]

        loc = Locations(cur, raw, regions)
        summary["poi"] = loc.poi()
        db.commit()
        links = loc.kofa(c.source_content) + loc.kcisa(c.source_content)
        db.commit()
        loc.save_links(links)
        db.commit()
        loc.stats["sgg_miss"] = regions.misses
        summary["locations"] = loc.stats

        summary.update(search_docs.build(cur, search))
    except Exception as e:
        db.rollback()
        status, message = "fail", f"{type(e).__name__}: {e}"
        log.exception("정제 실패")
    finally:
        summary.update(status=status, seconds=round(time.monotonic() - t0, 1))
        rows = sum(v for v in (summary.get("contents") or {}).values()) + sum(v for v in (summary.get("locations") or {}).values())
        msg = message or json.dumps({k: summary[k] for k in summary if k not in ("job", "etl_log_id", "status")}, ensure_ascii=False)
        cur.execute("UPDATE etl_log SET finished_at=NOW(), status=%s, rows_affected=%s, message=%s WHERE log_id=%s",
                    (status, rows, msg[:1000], log_id))
        db.commit()
        db.close()
        mongo.close()
    print(json.dumps(summary, ensure_ascii=False, default=str), flush=True)
    return 0 if status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
