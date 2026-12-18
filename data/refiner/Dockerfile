# 빌드: data/refiner 에서  docker build -t harbor.internal:8443/p4/refiner:<태그> .
# 한 번 돌고 끝나는 작업(compose.jobs.yml). 외부 인터넷 불필요 → backend 망에만 붙는다.
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/python:3.12-slim
# [sec] 보안 업데이트
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 시군구 기준표(2026년 행정구역 256개)는 이미지에 넣는다
COPY data ./data
COPY refiner ./refiner

RUN useradd -r -u 10001 app
USER app

ENTRYPOINT ["python", "-m", "refiner"]
