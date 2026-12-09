# 빌드: 저장소 루트에서  docker build -f be-content/Dockerfile -t harbor.internal:8443/p4/be-content:<태그> .
# 컨텍스트를 루트로 잡는 근거: 세 백엔드가 common/(DB 연결·캐시·로그·헬스체크)을 같이 쓴다.
#   복사본을 서비스마다 두면 한 곳만 고치고 나머지를 빠뜨리기 쉽다.
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/python:3.12-slim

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

# --no-access-log: 접근 로그는 앱이 JSON으로 남긴다(중복 방지)
# --proxy-headers: Nginx가 넘긴 X-Forwarded-* 로 실제 클라이언트 정보를 쓴다
# 워커 1개: 확장은 컨테이너 수(스웜 replicas)로 한다 → scale in-out 시연이 컨테이너 단위로 보인다
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "*"]
