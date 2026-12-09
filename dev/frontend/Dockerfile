# 빌드: docker build -t harbor.internal:8443/p4/frontend:<태그> frontend
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/nginx:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY html/ /usr/share/nginx/html/
# 공식 이미지는 /docker-entrypoint.d/ 의 스크립트를 nginx 시작 전에 실행한다
COPY --chmod=755 40-config-js.sh /docker-entrypoint.d/40-config-js.sh
HEALTHCHECK --interval=15s --timeout=3s CMD wget -qO- http://127.0.0.1/nginx-health || exit 1
