# SceneSpot Kafka 브로커 = 공식 이미지 + KRaft 단일 노드 기본값 + 토픽 8개 자동 생성
# 빌드: data/kafka/broker 에서  docker build -t harbor.internal:8443/p4/kafka:<태그> .
#
# 기본값은 test 서버(브로커 1대) 기준. 스웜(3대)은 compose 환경변수로 덮어쓴다
#   (KAFKA_NODE_ID, KAFKA_CONTROLLER_QUORUM_VOTERS, *_REPLICATION_FACTOR, SCENESPOT_TOPIC_RF=3 등)
# 비밀값 없음 (PLAINTEXT, backend 내부망 전용)
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/kafka:4.3.2
# [sec] 보안 업데이트(베이스가 appuser 라 잠시 root)
USER root
RUN apk upgrade --no-cache
USER appuser

ENV TZ=Asia/Seoul \
    KAFKA_NODE_ID=1 \
    KAFKA_PROCESS_ROLES=broker,controller \
    KAFKA_LISTENERS=PLAINTEXT://:9092,CONTROLLER://:9093 \
    KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://kafka:9092 \
    KAFKA_CONTROLLER_LISTENER_NAMES=CONTROLLER \
    KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT \
    KAFKA_CONTROLLER_QUORUM_VOTERS=1@kafka:9093 \
    KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1 \
    KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1 \
    KAFKA_TRANSACTION_STATE_LOG_MIN_ISR=1 \
    KAFKA_LOG_DIRS=/var/lib/kafka/data \
    KAFKA_HEAP_OPTS="-Xms512m -Xmx512m" \
    SCENESPOT_TOPIC_RF=1 \
    SCENESPOT_TOPIC_PARTITIONS=3

COPY --chmod=755 start.sh init-topics.sh /opt/scenespot/

# 원래 시작 스크립트(/etc/kafka/docker/run) 앞에 토픽 생성(백그라운드)만 끼운다
CMD ["/opt/scenespot/start.sh"]

HEALTHCHECK --interval=15s --timeout=10s --start-period=30s --retries=10 \
  CMD /opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092 > /dev/null || exit 1
