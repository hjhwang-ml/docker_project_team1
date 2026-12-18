# SceneSpot 엣지 HAProxy — 설정을 구워 넣은 변형.
#
# 왜 굽는가:
#   평소 운영은 docker config(haproxy_cfg_v2)로 한다. 설정만 10초 만에 바꿀 수 있어서다.
#   하지만 docker config 는 스웜 클러스터 안에만 존재한다. 클러스터를 잃으면 설정도 잃는다.
#   이 이미지는 Harbor 에 남으므로 클러스터와 무관하게 살아남는다. 돌아갈 길이다.
#
# 런타임에 스웜이 같은 경로에 config 를 마운트하면 그쪽이 이긴다.
#   즉 평소에는 이 파일이 쓰이지 않고, config 가 없을 때만 쓰인다. 의도한 동작이다.
#
# 스웜 없이 단독으로 띄울 때 (최악의 상황 복구용):
#   docker run -d --name haproxy-solo \
#     -p 80:80 -p 443:443 -p 8404:8404 \
#     -v /경로/haproxy_pem:/run/secrets/haproxy_pem:ro \
#     harbor.internal:8443/p4/haproxy:v1.0.0
#   ※ TLS 인증서는 이미지에 굽지 않는다. 개인키가 Harbor 에 올라가면 안 된다.
#   ※ tasks.front 를 못 풀므로 백엔드가 비어 있다. server-template 의
#     init-addr none 덕분에 기동은 되지만 503 을 돌려준다.
#     단독 기동은 "설정을 꺼내 보기" 용도이지 서비스 제공용이 아니다.

FROM harbor.internal:8443/p4/base/haproxy:3.4-alpine

COPY haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg

LABEL org.opencontainers.image.base.name="harbor.internal:8443/p4/base/haproxy:3.4-alpine" \
      org.opencontainers.image.title="SceneSpot edge HAProxy" \
      org.opencontainers.image.authors="infra" \
      scenespot.variant="edge" \
      scenespot.config.source="docker config haproxy_cfg_v2" \
      scenespot.changes="1) timeout http-request 3s (Slowloris) 2) stick-table rate limit 300req/10s -> 429 3) httpchk GET /nginx-health 4) stats ACL: 192.168.56.0/24 + 10.200.3.0/24 5) prometheus-exporter at /metrics (deny 뒤에 배치)"
