# Kafka Connect (distributed, 1대) + MongoDB Sink 커넥터. Kafka 토픽 7개 → MongoDB scenespot_raw (Kafka_정리.md 6장)
# 빌드: data/kafka/connect 에서  docker build -t harbor.internal:8443/p4/kafka-connect:<태그> .
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/kafka:4.3.2
# [sec] 보안 업데이트(베이스가 appuser 라 잠시 root)
USER root
RUN apk upgrade --no-cache
USER appuser

ARG MONGO_CONNECTOR_VERSION=3.1.3
ARG MAVEN=https://repo1.maven.org/maven2/org/mongodb/kafka/mongo-kafka-connect

USER root
# curl: 기동 후 커넥터 등록(REST PUT)·헬스체크용 (base 이미지의 busybox wget은 PUT을 못 한다)
# 커넥터 jar는 Maven Central 에서 받고 .sha1 로 무결성을 확인한다
RUN apk add --no-cache curl \
 && mkdir -p /opt/connect-plugins/mongo-kafka-connect \
 && cd /opt/connect-plugins/mongo-kafka-connect \
 && JAR=mongo-kafka-connect-${MONGO_CONNECTOR_VERSION}-all.jar \
 && curl -fsSLO ${MAVEN}/${MONGO_CONNECTOR_VERSION}/${JAR} \
 && echo "$(curl -fsSL ${MAVEN}/${MONGO_CONNECTOR_VERSION}/${JAR}.sha1)  ${JAR}" | sha1sum -c - \
 && chown -R appuser:appuser /opt/connect-plugins

COPY --chown=appuser:appuser entrypoint.sh /opt/scenespot/entrypoint.sh
RUN chmod 755 /opt/scenespot/entrypoint.sh

# base 이미지의 non-root 사용자 그대로 (uid 1000)
USER appuser
EXPOSE 8083
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD curl -fs http://127.0.0.1:8083/connectors/scenespot-mongo-sink/status | grep -q '"state":"RUNNING"' || exit 1
ENTRYPOINT ["/opt/scenespot/entrypoint.sh"]
