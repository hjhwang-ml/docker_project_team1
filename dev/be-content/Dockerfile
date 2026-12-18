# 빌드: 저장소 루트에서  docker build -f be-content/Dockerfile -t harbor.internal:8443/p4/be-content:<태그> .
# 컨텍스트를 루트로 잡는 근거: 세 백엔드가 common/(DB 연결·캐시·로그·헬스체크)을 같이 쓴다.
#   복사본을 서비스마다 두면 한 곳만 고치고 나머지를 빠뜨리기 쉽다.
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/python:3.12-slim
# [sec] OS 보안 업데이트, apt 목록은 같은 RUN 에서 삭제
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# 의존성 레이어를 소스보다 먼저 둔다: 소스만 바뀌면 pip 설치 레이어를 캐시에서 재사용해 빌드가 빨라진다.
COPY be-content/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common/scenespot_common ./scenespot_common
COPY be-content/app ./app

# non-root 실행: 컨테이너가 뚫려도 root 권한을 얻지 못한다(Trivy·SonarQube 지적 항목)
RUN useradd -r -u 10001 app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/live', timeout=2)"

# uvicorn 설정은 환경변수로 둔다 → compose/stack 의 environment: 로 이미지 재빌드 없이 바꿀 수 있다
#   (CMD 인자로 박으면 환경변수로 덮어쓸 수 없다)
# FORWARDED_ALLOW_IPS: X-Forwarded-For 를 믿을 프록시 대역 = frontend 망(Nginx·게이트웨이가 백엔드에 붙는 곳).
#   실제 클라이언트 IP는 프론트 Nginx 가 정해서 XFF 를 덮어써 넘긴다(frontend/nginx.conf). 백엔드는 그 값만 믿는다.
#   "*" 는 쓰지 않는다: uvicorn 이 XFF 맨 왼쪽(클라이언트가 직접 넣을 수 있는 값)을 실제 IP로 믿어 로그인 제한을 우회당한다.
# UVICORN_TIMEOUT_KEEP_ALIVE: 앞단 프록시의 유휴 연결 유지시간(Nginx upstream 60s)보다 길게.
#   짧으면 백엔드가 먼저 끊은 연결을 프록시가 재사용해 간헐적 502가 난다.
# UVICORN_TIMEOUT_GRACEFUL_SHUTDOWN: 롤링 업데이트 때 처리 중인 요청을 끝낼 시간.
ENV FORWARDED_ALLOW_IPS=10.200.1.0/24 \
    UVICORN_TIMEOUT_KEEP_ALIVE=75 \
    UVICORN_TIMEOUT_GRACEFUL_SHUTDOWN=10
# OpenTelemetry 기본값: 엔드포인트·서비스명은 compose/stack 의 environment: 로 준다(재빌드 없이 변경)
#   지표는 prometheus_client + Tempo span-metrics 로 충분해 OTel 지표는 끈다(중복 방지).
#   샘플링 10%: 부하 시험 때 트레이스가 Tempo 용량(2GB)을 채우지 않게. 시연 때는 환경변수로 1 로 올린다.
ENV OTEL_TRACES_EXPORTER=otlp \
    OTEL_METRICS_EXPORTER=none \
    OTEL_LOGS_EXPORTER=none \
    OTEL_EXPORTER_OTLP_PROTOCOL=grpc \
    OTEL_TRACES_SAMPLER=parentbased_traceidratio \
    OTEL_TRACES_SAMPLER_ARG=0.1 \
    OTEL_PYTHON_EXCLUDED_URLS=/live,/metrics
# --no-access-log: 접근 로그는 앱이 JSON으로 남긴다(중복 방지)
# --proxy-headers: 신뢰 프록시가 넘긴 X-Forwarded-* 로 실제 클라이언트 정보를 쓴다
# 워커 1개: 확장은 컨테이너 수(스웜 replicas)로 한다 → scale in-out 시연이 컨테이너 단위로 보인다
CMD ["opentelemetry-instrument", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--proxy-headers"]
