#!/usr/bin/env bash
# SceneSpot 인덱스·별칭 자동 생성
#   인덱스 contents_v2 / locations_v2 가 없으면 /opt/scenespot/es/<이름>.json 으로 만든다.
#   별칭 contents / locations 가 없으면 _v2 에 붙인다. 이미 있으면 건드리지 않는다
#   (재색인으로 별칭을 _v3 등으로 옮긴 뒤에도 되돌리지 않게).
set -u
ES=http://localhost:9200
# 스웜은 비밀번호를 secret 파일로 준다(ELASTIC_PASSWORD_FILE). 이 스크립트는 ES 시작 스크립트보다 먼저 떠서
# ELASTIC_PASSWORD 가 아직 비어 있으므로 파일에서 직접 읽는다. test(env 로 전달)는 그대로 동작.
if [ -z "${ELASTIC_PASSWORD:-}" ] && [ -n "${ELASTIC_PASSWORD_FILE:-}" ]; then
  ELASTIC_PASSWORD="$(cat "$ELASTIC_PASSWORD_FILE")"
fi
AUTH="elastic:${ELASTIC_PASSWORD:-}"
log() { echo "[scenespot-es] $*"; }
code() { curl -s -o /dev/null -w '%{http_code}' -u "$AUTH" "$@"; }

for i in $(seq 1 60); do
  curl -fs -u "$AUTH" "$ES/_cluster/health" | grep -qE '"status":"(green|yellow)"' && break
  sleep 10
done

rc=0
for name in contents locations; do
  idx="${name}_v2"
  if [ "$(code -I "$ES/$idx")" = "404" ]; then
    c=$(code -X PUT "$ES/$idx" -H 'Content-Type: application/json' --data-binary "@/opt/scenespot/es/$idx.json")
    log "인덱스 $idx 생성: HTTP $c"; [ "$c" = "200" ] || rc=1
  else
    log "인덱스 $idx 있음"
  fi
  if [ "$(code "$ES/_alias/$name")" = "404" ]; then
    c=$(code -X POST "$ES/_aliases" -H 'Content-Type: application/json' \
          -d "{\"actions\":[{\"add\":{\"index\":\"$idx\",\"alias\":\"$name\"}}]}")
    log "별칭 $name → $idx: HTTP $c"; [ "$c" = "200" ] || rc=1
  else
    log "별칭 $name 있음"
  fi
done
exit $rc
