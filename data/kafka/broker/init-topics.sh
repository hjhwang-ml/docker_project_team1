#!/usr/bin/env bash
# SceneSpot 토픽 8개 자동 생성 (data/kafka/topics.sh 와 같은 설정, Kafka_정리.md 4장)
#   --if-not-exists → 재시작해도 그대로. 기존 토픽 설정은 바꾸지 않는다.
#   SCENESPOT_TOPIC_RF: 복제 수 (test 1, 스웜 3). 3 이상이면 min.insync.replicas=2
#   스웜에서 브로커 3대가 다 뜨기 전이면 RF=3 생성이 실패한다 → 성공할 때까지 다시 시도.
set -u
RF="${SCENESPOT_TOPIC_RF:-1}"
PARTITIONS="${SCENESPOT_TOPIC_PARTITIONS:-3}"
if [ "$RF" -ge 3 ]; then MIN_ISR=2; else MIN_ISR=1; fi
RETENTION_MS=604800000       # 7일: Kafka는 통로, 원본 보관은 MongoDB
DLQ_RETENTION_MS=2592000000  # 30일
BIN=/opt/kafka/bin
log() { echo "[scenespot-topics] $*"; }

kt() { "$BIN/kafka-topics.sh" --bootstrap-server localhost:9092 "$@"; }

create_all() {
  local ok=0
  for t in raw.csv.kcisa raw.csv.kofa raw.csv.poi raw.tmdb.search raw.tmdb.detail raw.tmdb.providers raw.kmdb; do
    kt --create --if-not-exists --topic "$t" --partitions "$PARTITIONS" --replication-factor "$RF" \
       --config min.insync.replicas="$MIN_ISR" --config retention.ms="$RETENTION_MS" --config cleanup.policy=delete \
       >/dev/null 2>&1 || ok=1
  done
  kt --create --if-not-exists --topic scenespot.dlq --partitions 1 --replication-factor "$RF" \
     --config min.insync.replicas="$MIN_ISR" --config retention.ms="$DLQ_RETENTION_MS" >/dev/null 2>&1 || ok=1
  return $ok
}

# 최대 10분 기다리며 시도
for i in $(seq 1 60); do
  if "$BIN/kafka-broker-api-versions.sh" --bootstrap-server localhost:9092 >/dev/null 2>&1 && create_all; then
    log "토픽 준비 완료 (RF=$RF, partitions=$PARTITIONS): $(kt --list 2>/dev/null | grep -cE '^(raw\.|scenespot\.dlq$)')개"
    exit 0
  fi
  sleep 10
done
log "토픽 생성 실패 (10분 초과) → data/kafka/topics.sh 로 수동 생성 필요"
exit 1
