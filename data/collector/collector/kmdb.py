"""KMDb (한국영화데이터베이스) → raw.kmdb (DB_설계.md 5-1)

- kofa CSV의 영화작품코드(K17686 → movieId=K, movieSeq=17686)로 1건씩 조회
- kcisa 영화 제목은 제목 검색 (listCount=10), 결과 작품마다 1건씩 보낸다
- detail=Y 라 검색 결과에 상세가 이미 들어 있어 따로 상세를 부르지 않는다

KMDb 개발계정은 하루 1,000건이 한도다 (초과 시 오류코드 22, 초당 초과는 23) → KMDB_MAX_CALLS(기본 900)로 끊고,
다음 날 KMDB_START 로 이어서 돈다. 22가 오면 그 자리에서 멈추고 next_start 를 알려 준다.
"""
import logging
import re
import time

from .common import envelope
from .api import Api

log = logging.getLogger("collector")
URL = "http://api.koreafilm.or.kr/openapi-data2/wisenut/search_api/search_json2.jsp"


def requests_from(data):
    """(종류, 값) 목록: 코드 조회 먼저(정확), 제목 검색은 뒤에."""
    codes = sorted({(r.get("영화작품코드") or "").strip() for r in data["kofa"]} - {""})
    titles = sorted({(r.get("제목") or "").strip() for r in data["kcisa"]
                     if (r.get("미디어타입") or "").strip() == "movie"} - {""})
    return [("code", c) for c in codes] + [("title", t) for t in titles]


def collect(sink, key, data, rps, start, max_calls):
    api = Api("KMDb", rps)
    reqs = requests_from(data)
    todo = reqs[start:start + max_calls] if max_calls > 0 else reqs[start:]
    log.info("KMDb 요청 %d건 중 %d~%d번째", len(reqs), start, start + len(todo) - 1)
    sent, done = 0, 0
    for kind, value in todo:
        params = {"collection": "kmdb_new2", "detail": "Y", "ServiceKey": key}
        if kind == "code":
            m = re.match(r"^([A-Z])(\d+)$", value)
            if not m:
                log.warning("KMDb 코드 형식 오류: %s", value)
                done += 1
                continue
            params.update(movieId=m.group(1), movieSeq=m.group(2))
        else:
            params.update(title=value, listCount=10)
        body = api.get_json(URL, params, f"{kind} {value}")
        if body is not None and "Data" not in body:
            # 오류 응답: 22 = 일일 허용량 초과, 23 = 초당 허용량 초과 (KMDb API 가이드)
            code = str(body.get("Code") or body.get("code") or body.get("resultCode") or "")
            msg = str(body.get("Message") or body.get("message") or body.get("resultMsg") or "")[:200]
            if code == "23":
                log.warning("KMDb 초당 허용량 초과(23) → 3초 쉬고 한 번 더")
                time.sleep(3)
                body = api.get_json(URL, params, f"{kind} {value}")
            if body is not None and "Data" not in body:
                code = str(body.get("Code") or body.get("code") or body.get("resultCode") or code)
                api.errors += 1
                log.error("KMDb 오류 응답 code=%s msg=%s (%s %s)", code, msg, kind, value)
                if code == "22" or "허용량" in msg:
                    log.error("KMDb 일일 허용량(개발계정 1,000건) 초과 → 여기서 멈춤")
                    break
                done += 1
                continue
        done += 1
        if body is None:
            continue
        results = ((body.get("Data") or [{}])[0] or {}).get("Result") or []
        if not results:
            log.info("KMDb 결과 없음: %s %s", kind, value)
        for item in results:
            docid = (item.get("DOCID") or "").strip()
            if docid:
                sink.send("raw.kmdb", envelope(f"kmdb:{docid}", "kmdb", docid, item))
                sent += 1
    nxt = start + done
    if nxt < len(reqs):
        log.warning("KMDb 남은 요청 %d건 → 다음 실행에 KMDB_START=%d", len(reqs) - nxt, nxt)
    return {"requests_total": len(reqs), "done": done, "next_start": nxt if nxt < len(reqs) else None,
            "calls": api.calls, "errors": api.errors, "items": sent}
