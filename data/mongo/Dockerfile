# SceneSpot MongoDB = 공식 이미지 + replica set 실행 옵션 + 컬렉션·인덱스 초기화
# 빌드(저장소 루트에서): docker build -f data/mongo/Dockerfile -t harbor.internal:8443/p4/mongo:<태그> data
#
# 이미지에 넣는 것 : 실행 옵션(rs0, 캐시 0.5GB), 한국시간, scenespot_raw·scenespot_search 컬렉션·인덱스(빈 DB 처음 기동 때 1회)
# 넣지 않는 것    : 루트 계정 비밀번호(MONGO_INITDB_ROOT_*), keyfile(/etc/mongo/keyfile 로 마운트, 스웜은 secret)
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/mongo:8.0
# [sec] 보안 업데이트, DB 엔진 패키지는 hold 로 버전 고정
RUN h="$(dpkg-query -W -f='${binary:Package}\n' | grep -E '^(mongodb)')"; apt-mark hold $h && apt-get update && apt-get upgrade -y --no-install-recommends && apt-mark unhold $h && rm -rf /var/lib/apt/lists/*

ENV TZ=Asia/Seoul \
    MONGO_RS_HOST=mongo:27017

COPY --chmod=644 schema/mongodb_init.js /docker-entrypoint-initdb.d/01_scenespot_init.js

CMD ["mongod", "--replSet", "rs0", "--bind_ip_all", "--keyFile", "/etc/mongo/keyfile", "--wiredTigerCacheSizeGB", "0.5"]

# 처음 기동 때 replica set 을 만든다(rs.initiate). 이미 있으면 상태만 확인.
#   MONGO_RS_HOST: 다른 컨테이너가 이 노드를 부르는 주소 (compose 서비스 이름:포트)
HEALTHCHECK --interval=10s --timeout=10s --start-period=30s --retries=10 \
  CMD mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --quiet --eval \
      "try { rs.status().ok } catch (e) { rs.initiate({_id:'rs0', members:[{_id:0, host:'$MONGO_RS_HOST'}]}).ok }"
# [sec] 처음부터 mongodb(999)로 실행
USER mongodb
