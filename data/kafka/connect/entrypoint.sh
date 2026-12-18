#!/bin/bash
# Kafka Connect 워커를 띄우고, REST가 열리면 MongoDB Sink 커넥터를 등록(PUT = 있으면 갱신)한다.
# 설정은 모두 환경변수 → test·스웜에서 같은 이미지를 쓴다. 비밀번호가 든 MONGO_URI 는 로그에 찍지 않는다.
set -euo pipefail

BOOTSTRAP="${CONNECT_BOOTSTRAP:-kafka:9092}"
RF="${CONNECT_RF:-3}"                       # test 서버(broker 1대)는 1
TASKS="${CONNECT_TASKS:-3}"                 # 토픽 파티션 수와 같게
DB="${MONGO_DATABASE:-scenespot_raw}"
if [ -n "${MONGO_URI_FILE:-}" ]; then MONGO_URI="$(cat "$MONGO_URI_FILE")"; fi
: "${MONGO_URI:?MONGO_URI 또는 MONGO_URI_FILE 이 필요합니다}"

PROPS=/tmp/connect-distributed.properties
cat > "$PROPS" <<EOF
bootstrap.servers=${BOOTSTRAP}
group.id=scenespot-connect
key.converter=org.apache.kafka.connect.storage.StringConverter
value.converter=org.apache.kafka.connect.json.JsonConverter
value.converter.schemas.enable=false
config.storage.topic=connect-configs
offset.storage.topic=connect-offsets
status.storage.topic=connect-status
config.storage.replication.factor=${RF}
offset.storage.replication.factor=${RF}
status.storage.replication.factor=${RF}
offset.storage.partitions=25
status.storage.partitions=5
listeners=http://0.0.0.0:8083
rest.advertised.host.name=$(hostname)
plugin.path=/opt/connect-plugins
EOF

/opt/kafka/bin/connect-distributed.sh "$PROPS" &
PID=$!
trap 'kill -TERM "$PID" 2>/dev/null; wait "$PID"' TERM INT

echo "[entrypoint] Connect REST 대기"
for i in $(seq 1 90); do
  if curl -fs http://127.0.0.1:8083/ >/dev/null; then break; fi
  if ! kill -0 "$PID" 2>/dev/null; then echo "[entrypoint] Connect 워커가 종료됨"; exit 1; fi
  sleep 2
done

TOPICS="raw.csv.kcisa,raw.csv.kofa,raw.csv.poi,raw.tmdb.search,raw.tmdb.detail,raw.tmdb.providers,raw.kmdb"
URI_JSON=$(printf '%s' "$MONGO_URI" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')
BODY=$(mktemp)
cat > "$BODY" <<EOF
{
  "connector.class": "com.mongodb.kafka.connect.MongoSinkConnector",
  "tasks.max": "${TASKS}",
  "topics": "${TOPICS}",
  "connection.uri": "${URI_JSON}",
  "database": "${DB}",
  "topic.override.raw.csv.kcisa.collection": "raw_kcisa",
  "topic.override.raw.csv.kofa.collection": "raw_kofa",
  "topic.override.raw.csv.poi.collection": "raw_poi",
  "topic.override.raw.tmdb.search.collection": "raw_tmdb_search",
  "topic.override.raw.tmdb.detail.collection": "raw_tmdb_detail",
  "topic.override.raw.tmdb.providers.collection": "raw_tmdb_providers",
  "topic.override.raw.kmdb.collection": "raw_kmdb",
  "key.converter": "org.apache.kafka.connect.storage.StringConverter",
  "value.converter": "org.apache.kafka.connect.json.JsonConverter",
  "value.converter.schemas.enable": "false",
  "document.id.strategy": "com.mongodb.kafka.connect.sink.processor.id.strategy.ProvidedInValueStrategy",
  "writemodel.strategy": "com.mongodb.kafka.connect.sink.writemodel.strategy.ReplaceOneDefaultStrategy",
  "errors.tolerance": "all",
  "errors.retry.timeout": "300000",
  "errors.deadletterqueue.topic.name": "scenespot.dlq",
  "errors.deadletterqueue.topic.replication.factor": "${RF}",
  "errors.deadletterqueue.context.headers.enable": "true",
  "errors.log.enable": "true"
}
EOF
code=$(curl -s -o /tmp/put.out -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
       --data @"$BODY" http://127.0.0.1:8083/connectors/scenespot-mongo-sink/config)
rm -f "$BODY"
if [ "$code" = "200" ] || [ "$code" = "201" ]; then
  echo "[entrypoint] 커넥터 scenespot-mongo-sink 등록 완료 (HTTP $code)"
else
  echo "[entrypoint] 커넥터 등록 실패 (HTTP $code):"; sed 's/mongodb:\/\/[^"]*/mongodb:\/\/***/g' /tmp/put.out; echo
fi
rm -f /tmp/put.out

wait "$PID"
