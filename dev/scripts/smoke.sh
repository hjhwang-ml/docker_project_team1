#!/usr/bin/env bash
# 앱 계층 스모크 테스트. 프론트(Nginx)를 거쳐 대표 API를 하나씩 불러 상태 코드를 확인한다.
#   사용: bash scripts/smoke.sh [기본 주소, 기본값 http://localhost]
set -uo pipefail
BASE="${1:-http://localhost}"
JAR=$(mktemp); trap 'rm -f "$JAR"' EXIT
fail=0
check() {  # check <기대코드> <메서드> <경로> [본문]
  local want=$1 method=$2 path=$3 body=${4:-}
  local args=(-s -o /tmp/smoke.out -w '%{http_code}' -X "$method" -b "$JAR" -c "$JAR")
  [ -n "$body" ] && args+=(-H 'Content-Type: application/json' -d "$body")
  local got; got=$(curl "${args[@]}" "$BASE$path")
  if [ "$got" = "$want" ]; then printf '  ok   %s %-55s %s\n' "$method" "$path" "$got"
  else printf '  FAIL %s %-55s %s (기대 %s) %s\n' "$method" "$path" "$got" "$want" "$(head -c 150 /tmp/smoke.out)"; fail=1; fi
}
echo "[상태]"
check 200 GET /nginx-health
for s in content search user; do check 200 GET /api/health/$s; done
echo "[be-content]"
check 200 GET /api/v1/regions/stats
check 200 GET "/api/v1/contents/popular?limit=5"
check 200 GET /api/v1/contents/sample:tv:1
check 200 GET /api/v1/contents/sample:tv:1/locations
check 404 GET /api/v1/contents/sample:tv:999
check 200 GET /api/v1/locations/sample:location:1
check 200 GET /api/v1/locations/sample:location:1/nearby
check 200 GET "/api/v1/locations?region=%EC%84%9C%EC%9A%B8"
echo "[be-search]"
check 200 GET "/api/v1/search/suggest?q=%EB%8F%84%EA%B9%A8"
check 200 GET "/api/v1/search?q=%EB%8F%84%EA%B9%A8%EB%B9%84"
echo "[be-user]"
EMAIL="smoke$(date +%s)@example.com"
check 401 GET /api/v1/me
check 201 POST /api/v1/auth/signup "{\"email\":\"$EMAIL\",\"password\":\"smoke-pass-1\",\"nickname\":\"스모크\"}"
check 200 GET /api/v1/me
check 204 PUT /api/v1/me/favorites/sample:location:1
check 200 GET /api/v1/me/favorites
check 200 GET /api/v1/me/recommendations
check 422 POST /api/v1/me/visits/sample:location:1 '{"lat":37.5,"lng":127.0}'
check 201 POST /api/v1/me/visits/sample:location:1 '{"lat":37.8921,"lng":128.8268}'
check 204 DELETE /api/v1/me/favorites/sample:location:1
check 204 POST /api/v1/auth/logout
check 401 GET /api/v1/me
[ $fail = 0 ] && echo "전부 통과" || { echo "실패 항목이 있습니다"; exit 1; }
