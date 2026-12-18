"""SceneSpot 수집기 (한 번 돌고 끝나는 작업)

사용: python -m collector [all|csv|tmdb|kmdb|providers]
  all       : csv → tmdb(검색·상세·OTT) → kmdb          (처음 적재, CSV 갱신 시)
  csv       : CSV 3종만
  tmdb      : TMDB 검색·상세·OTT
  kmdb      : KMDb
  providers : TMDB OTT만 다시 (하루 1회). 검색은 대상 목록을 만들려고 다시 하지만 보내지 않는다

끝나면 결과 요약을 JSON 한 줄로 출력한다. 전송·API 오류가 있으면 종료 코드 1.
수집기는 MariaDB에 연결하지 않는다 (DB_설계.md C3-1). 실행 기록은 컨테이너 로그로 남는다.
"""
import json
import logging
import sys
import time

from . import csv_sources, kmdb
from .common import Sink, env, now_kst, secret, setup_logging
from .tmdb import Tmdb, collect_titles

log = logging.getLogger("collector")
MODES = ("all", "csv", "tmdb", "kmdb", "providers")


def run_tmdb(sink, data, with_detail):
    key = secret("TMDB_API_KEY")
    if not key:
        raise SystemExit("TMDB_API_KEY(또는 TMDB_API_KEY_FILE)가 없습니다")
    t = Tmdb(sink, key, float(env("TMDB_RPS", "20")), publish_search=with_detail)
    titles = collect_titles(data)
    limit = int(env("LIMIT_TITLES", "0"))
    if limit:
        titles = titles[:limit]
    log.info("TMDB 검색 대상 제목 %d개", len(titles))
    for i, (media, title, year, origin) in enumerate(titles, 1):
        t.find(media, title, year, origin)
        if i % 200 == 0:
            log.info("TMDB 검색 %d/%d, 상세 대상 %d", i, len(titles), len(t.targets))
    t.add_extra(env("TMDB_EXTRA_IDS"))
    log.info("TMDB 한국어 후보 %d개 (상세%s·OTT 대상)", len(t.targets), "" if with_detail else " 생략")
    if with_detail:
        t.details()
    t.providers()
    return {"titles": len(titles), "searches": len(t.searched), "targets": len(t.targets),
            "calls": t.api.calls, "errors": t.api.errors, "not_found": t.not_found}


def run_kmdb(sink, data):
    key = secret("KMDB_API_KEY")
    if not key:
        raise SystemExit("KMDB_API_KEY(또는 KMDB_API_KEY_FILE)가 없습니다")
    return kmdb.collect(sink, key, data, float(env("KMDB_RPS", "5")),
                        int(env("KMDB_START", "0")), int(env("KMDB_MAX_CALLS", "900")))


def main():
    setup_logging()
    mode = sys.argv[1] if len(sys.argv) > 1 else env("COLLECT_MODE", "all")
    if mode not in MODES:
        raise SystemExit(f"모드는 {', '.join(MODES)} 중 하나: {mode}")
    started, t0 = now_kst(), time.monotonic()
    summary = {"job": f"collect_{mode}", "started_at": started}
    sink = Sink()
    try:
        data = csv_sources.load_all(env("CSV_DIR", "/app/data"))
        if mode in ("all", "csv"):
            csv_sources.publish(sink, data)
        if mode in ("all", "tmdb"):
            summary["tmdb"] = run_tmdb(sink, data, with_detail=True)
        if mode == "providers":
            summary["tmdb"] = run_tmdb(sink, data, with_detail=False)
        if mode in ("all", "kmdb"):
            summary["kmdb"] = run_kmdb(sink, data)
    finally:
        unsent = sink.close()
    api_errors = sum(summary.get(k, {}).get("errors", 0) for k in ("tmdb", "kmdb"))
    failed = sum(sink.failed.values()) + unsent
    summary.update(finished_at=now_kst(), seconds=round(time.monotonic() - t0, 1),
                   sent=sink.sent, failed=sink.failed, unsent=unsent,
                   status="success" if failed == 0 and api_errors == 0 else "fail")
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0 if summary["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
