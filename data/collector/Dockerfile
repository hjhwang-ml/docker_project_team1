# 빌드: data/collector 에서  docker build -t harbor.internal:8443/p4/collector:<태그> .
# 한 번 돌고 끝나는 작업(compose.jobs.yml). 포트·헬스체크 없음.
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/python:3.12-slim
# [sec] 보안 업데이트
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# 의존성 레이어를 소스보다 먼저: 소스만 바뀌면 pip 레이어를 캐시에서 재사용
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# CSV 원본(공공데이터)은 이미지에 넣는다: 앱 컨테이너는 /DATA를 마운트하지 않는다(팀 규칙).
#   CSV가 바뀌면 이미지 태그를 올려 다시 빌드한다.
COPY data ./data
COPY collector ./collector

# non-root 실행
RUN useradd -r -u 10001 app
USER app

ENV KAFKA_BOOTSTRAP=kafka:9092 CSV_DIR=/app/data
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
# 기본은 전체 수집. 하루 1회 OTT 갱신: docker compose -f compose.jobs.yml run --rm collector providers
ENTRYPOINT ["opentelemetry-instrument", "python", "-m", "collector"]
CMD ["all"]
