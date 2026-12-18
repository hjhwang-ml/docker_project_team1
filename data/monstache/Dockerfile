# SceneSpot Monstache = 공식 이미지 + config.toml (Mongo scenespot_search → ES contents_v2·locations_v2)
# 빌드: data/monstache 에서  docker build -t harbor.internal:8443/p4/monstache:<태그> .
#
# 이미지에 넣는 것 : config.toml (복사 대상·매핑. 비밀번호 없음) → 스웜에서도 파일 마운트 불필요
# 넣지 않는 것    : MONSTACHE_MONGO_URL·MONSTACHE_ES_PASS 등 접속 정보 → compose/.env 또는 스웜 secret
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/monstache:6.7.22
# [sec] 보안 업데이트
RUN apk upgrade --no-cache

ENV TZ=Asia/Seoul
COPY --chmod=644 config.toml /etc/monstache/config.toml
CMD ["-f", "/etc/monstache/config.toml"]
# [sec] 비 root 실행
# [sec] 설정 폴더 권한 복구(COPY --chmod=644 가 폴더도 644 로 만듦 → 비 root 가 못 들어감)
RUN chmod 755 /etc/monstache
USER 65534:65534
