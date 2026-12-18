#!/usr/bin/env bash
# SceneSpot Kafka 토픽 생성 (Kafka_정리.md 4장). 이미 있는 토픽은 건너뛴다(--if-not-exists) → 여러 번 돌려도 된다.
#
# 실행
#   test 서버 (broker 1대):  RF=1 bash topics.sh
#   스웜 (broker 3대):       bash topics.sh            (기본 RF=3, min.insync.replicas=2)
#
# kafka 컨테이너는 KAFKA_CONTAINER 로 지정하거나, compose 서비스 이름(kafka) / 스웜 서비스(p4_kafka) 라벨로 찾는다.
set -euo pipefail

RF="${RF:-3}"
if [ "$RF" -ge 3 ]; then MIN_ISR=2; else MIN_ISR=1; fi   # broker 1대에서 2를 쓰면 acks=all 쓰기가 전부 실패한다
PARTITIONS="${PARTITIONS:-3}"
RETENTION_MS=604800000       # 7일: Kafka는 통로, 원본 보관은 MongoDB
DLQ_RETENTION_MS=2592000000  # 30일

C="${KAFKA_CONTAINER:-}"
[ -z "$C" ] && C=$(docker ps -q --filter label=com.docker.compose.service=kafka | head -1)
[ -z "$C" ] && C=$(docker ps -q --filter label=com.docker.swarm.service.name=p4_kafka | head -1)
[ -z "$C" ] && { echo "kafka 컨테이너를 찾지 못했습니다 (KAFKA_CONTAINER 로 지정)"; exit 1; }
echo "kafka 컨테이너: $(docker inspect -f '{{.Name}}' "$C")  RF=$RF min.insync.replicas=$MIN_ISR partitions=$PARTITIONS"

kt() { docker exec "$C" /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 "$@"; }

for t in raw.csv.kcisa raw.csv.kofa raw.csv.poi raw.tmdb.search raw.tmdb.detail raw.tmdb.providers raw.kmdb; do
  kt --create --if-not-exists --topic "$t" --partitions "$PARTITIONS" --replication-factor "$RF" \
     --config min.insync.replicas="$MIN_ISR" --config retention.ms="$RETENTION_MS" --config cleanup.policy=delete
done
kt --create --if-not-exists --topic scenespot.dlq --partitions 1 --replication-factor "$RF" \
   --config min.insync.replicas="$MIN_ISR" --config retention.ms="$DLQ_RETENTION_MS"

echo "== 결과 =="
kt --describe --topics-with-overrides | grep -E '^Topic: (raw\.|scenespot\.dlq)' || true
