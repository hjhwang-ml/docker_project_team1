# SceneSpot Elasticsearch = 공식 이미지 + 단일 노드 설정 + 인덱스(contents_v2, locations_v2)·별칭 자동 생성
# 빌드(저장소 루트에서): docker build -f data/elasticsearch/Dockerfile -t harbor.internal:8443/p4/elasticsearch:<태그> data
#
# 이미지에 넣는 것 : 단일 노드·보안 설정, 한국시간, 인덱스 매핑(data/schema/es/*.json), 별칭 contents·locations
# 넣지 않는 것    : ELASTIC_PASSWORD → compose/.env 또는 스웜 secret
#                   문서 → Monstache 가 Mongo scenespot_search 에서 다시 채운다
# nori 등 플러그인은 쓰지 않는다 (내장 분석기 ko_bigram·ko_compact)
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/elasticsearch:8.19.26
# [sec] 보안 업데이트(베이스가 1000:0 이라 잠시 root)
USER root
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
USER 1000:0

ENV TZ=Asia/Seoul \
    discovery.type=single-node \
    xpack.security.enabled=true \
    xpack.security.http.ssl.enabled=false \
    ES_JAVA_OPTS="-Xms1g -Xmx1g"

# --chmod 는 새로 만들어지는 폴더에도 적용된다 → 폴더가 열리도록 755 (644 면 폴더 안을 못 읽음)
COPY --chmod=755 schema/es/contents_v2.json schema/es/locations_v2.json /opt/scenespot/es/
COPY --chmod=755 elasticsearch/start.sh elasticsearch/init-indices.sh /opt/scenespot/

# 원래 시작(docker-entrypoint.sh eswrapper) 앞에 인덱스 생성(백그라운드)만 끼운다. tini 는 그대로 PID 1.
CMD ["/opt/scenespot/start.sh"]

# 클러스터가 green/yellow 이고 별칭 두 개가 준비돼야 healthy → Monstache 는 그 뒤에 시작(depends_on)
#   (별칭 전에 Monstache 가 쓰면 ES 가 매핑 없이 인덱스를 자동으로 만들어 버린다)
HEALTHCHECK --interval=15s --timeout=10s --start-period=60s --retries=10 \
  CMD curl -fs -u "elastic:$ELASTIC_PASSWORD" localhost:9200/_cluster/health | grep -qE '"status":"(green|yellow)"' \
   && curl -fs -o /dev/null -u "elastic:$ELASTIC_PASSWORD" localhost:9200/_alias/contents \
   && curl -fs -o /dev/null -u "elastic:$ELASTIC_PASSWORD" localhost:9200/_alias/locations || exit 1
