"""세 백엔드가 같이 쓰는 FastAPI 뼈대.

- /live    : 프로세스 생존만 확인. 컨테이너 HEALTHCHECK용.
             DB가 잠깐 끊겼다고 백엔드까지 재시작되면 장애가 커지므로 DB를 보지 않는다.
- /health  : 의존 저장소 상태. 사람과 모니터링이 본다. 하나라도 실패면 503.
- /metrics : Prometheus 형식. 요청 수·지연시간 → 부하 시 scale in-out 근거 자료.
             Nginx는 /api/ 아래만 넘기므로 /metrics는 외부에 노출되지 않는다.

모든 응답에 붙는 헤더 (프록시·게이트웨이를 앞에 둘 때 추적·벤치마크용)
- X-Request-ID  : 앞단(Nginx $request_id, 게이트웨이)이 준 값을 그대로 쓰고, 없으면 만든다. 로그에도 남긴다.
- Server-Timing : app;dur=<ms> 백엔드 처리 시간. 전체 응답시간 - dur = 프록시 구간 비용.
                  SERVER_TIMING=false 로 끈다(운영에서 처리 시간을 밖에 보이기 싫을 때).
"""
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .cache import Cache
from .logs import setup_logging
from .settings import env
from .stores import Stores

REQUESTS = Counter("http_requests_total", "HTTP 요청 수", ["service", "method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP 처리 시간", ["service", "route"],
                    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))


# 앞단이 준 요청 ID는 이 형식일 때만 받는다(로그에 아무 문자열이나 들어가지 않게).
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def client_ip(request: Request) -> str:
    """실제 클라이언트 IP.

    X-Real-IP 는 쓰지 않는다: 마지막 Nginx 가 '바로 앞 연결'의 주소로 채우므로,
    HAProxy·게이트웨이가 앞에 붙으면 모든 사용자가 프록시 IP 하나로 보인다.
    실제 IP는 프론트 Nginx 가 정해서 X-Forwarded-For 를 덮어써 넘기고(클라이언트가 넣은 값은 버림),
    uvicorn --proxy-headers 가 신뢰 프록시(FORWARDED_ALLOW_IPS, Dockerfile 기본 10.200.1.0/24 = frontend 망)
    에서 온 요청일 때만 그 값을 request.client 로 바꿔 준다.
    """
    return request.client.host if request.client else "unknown"


def _dependency_errors() -> tuple[type[BaseException], ...]:
    """DB 연결 계열 예외. 설치된 드라이버만 모은다."""
    errs: list[type[BaseException]] = [ConnectionError, TimeoutError]
    try:
        from sqlalchemy.exc import DBAPIError
        errs.append(DBAPIError)
    except ImportError:
        pass
    try:
        from pymongo.errors import ConnectionFailure
        errs.append(ConnectionFailure)
    except ImportError:
        pass
    try:
        from elasticsearch import ConnectionError as EsConnErr, ConnectionTimeout
        errs += [EsConnErr, ConnectionTimeout]
    except ImportError:
        pass
    return tuple(errs)


def create_app(service: str, use: set[str]) -> FastAPI:
    log = setup_logging(service, env("LOG_LEVEL", "INFO"))
    stores = Stores(use)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await stores.open()
        app.state.stores = stores
        app.state.cache = Cache(stores.valkey, service.removeprefix("be-")) if stores.valkey else None
        log.info("started", extra={"extra_fields": {"uses": sorted(use)}})
        yield
        await stores.close()
        log.info("stopped")

    short = service.removeprefix("be-")
    docs = env("DOCS_ENABLED", "true").lower() == "true"
    app = FastAPI(
        title=f"SceneSpot {service}",
        lifespan=lifespan,
        # API 문서(계약서 역할)는 브라우저에서 /api/docs/{content|search|user}로 본다.
        # 운영(스웜)에서는 DOCS_ENABLED=false로 끈다 — API 구조를 외부에 노출하지 않으려고.
        docs_url=f"/api/docs/{short}" if docs else None,
        openapi_url=f"/api/openapi/{short}.json" if docs else None,
        redoc_url=None,
    )

    server_timing = env("SERVER_TIMING", "true").lower() == "true"

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        rid = request.headers.get("x-request-id", "")
        if not REQUEST_ID_RE.match(rid):
            rid = uuid.uuid4().hex
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            if server_timing:
                response.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - start) * 1000:.1f}"
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            path = getattr(route, "path", "unmatched")   # /contents/{content_id} 처럼 묶어서 집계
            if path not in ("/live", "/metrics"):
                REQUESTS.labels(service, request.method, path, str(status)).inc()
                LATENCY.labels(service, path).observe(elapsed)
                log.info("request", extra={"extra_fields": {
                    "method": request.method, "path": request.url.path, "route": path,
                    "status": status, "ms": round(elapsed * 1000, 1),
                    "client": client_ip(request), "request_id": rid,
                }})

    async def dependency_down(request: Request, exc: Exception):
        # 500(코드 버그)과 503(DB 일시 장애)을 구분해야 모니터링에서 원인을 바로 안다.
        log.error("dependency error", exc_info=exc)
        return JSONResponse({"detail": "일시적으로 데이터 저장소에 연결할 수 없습니다"}, status_code=503)

    for err in _dependency_errors():
        app.add_exception_handler(err, dependency_down)

    @app.get("/live", include_in_schema=False)
    async def live():
        return {"status": "ok"}

    @app.get("/health", include_in_schema=False)
    async def health():
        result = await stores.check()
        ok = all(v == "ok" for v in result.values())
        return JSONResponse({"service": service, **result}, status_code=200 if ok else 503)

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
