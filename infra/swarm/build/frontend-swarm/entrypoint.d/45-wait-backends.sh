#!/bin/sh
# 백엔드 이름이 DNS 에 잡힐 때까지 최대 WAIT_BACKENDS_SEC 초(기본 30) 기다린 뒤 Nginx 를 띄운다.
#
# 근거: nginx.conf 의 upstream 은 'resolve'로 백엔드 주소를 계속 다시 조회하지만,
#   Nginx 가 백엔드보다 먼저 떠서 첫 조회가 실패하면 약 30초 뒤에야 다시 조회한다(resolver valid 와 무관, 실측 27초).
#   그동안 API 가 502 다. compose 로 전체를 한꺼번에 올릴 때 이 순서가 자주 생긴다(depends_on 을 쓰지 않으므로).
# 시간 안에 안 잡혀도 Nginx 는 그대로 띄운다 → 정적 화면은 나가고, API 는 백엔드가 뜬 뒤 최대 30초 안에 붙는다.
# 스웜에서도 tasks.* 는 태스크가 Running 이 될 때까지 안 풀리므로 이 대기가 실제로 동작한다.
set -u
max=${WAIT_BACKENDS_SEC:-30}
deadline=$(( $(date +%s) + max ))   # 시도 횟수가 아니라 실제 시간으로 센다(DNS 응답이 느려도 max 초를 넘지 않게)
# [스웜] upstream 이 tasks.<서비스> 를 쓰므로 여기서도 같은 이름을 기다린다.
#   'be-content'(VIP) 는 태스크가 하나도 없어도 서비스를 만든 순간 바로 풀려서 대기가 의미가 없다.
#   'tasks.be-content' 는 실제로 뜬 태스크가 있을 때만 풀린다.
for name in tasks.be-content tasks.be-search tasks.be-user; do
  until getent hosts "$name" >/dev/null 2>&1; do
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "wait-backends: ${max}초 안에 $name 을 찾지 못함 → 그대로 시작"
      break 2
    fi
    sleep 1
  done
done
echo "wait-backends: 완료"
