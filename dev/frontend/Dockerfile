# 빌드: docker build -t harbor.internal:8443/p4/frontend:<태그> frontend
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/nginx:stable-alpine
# [sec] 보안 업데이트 + nginx 비 root 준비(pid→/tmp, 캐시 폴더 소유자)
RUN apk upgrade --no-cache \
 && sed -i -e "/^user[[:space:]]/d" -e "s#^pid[[:space:]].*#pid /tmp/nginx.pid;#" /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /var/cache/nginx
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY html/ /usr/share/nginx/html/
# 공식 이미지는 /docker-entrypoint.d/ 의 스크립트를 nginx 시작 전에 실행한다
COPY --chmod=755 40-config-js.sh /docker-entrypoint.d/40-config-js.sh
COPY --chmod=755 45-wait-backends.sh /docker-entrypoint.d/45-wait-backends.sh
HEALTHCHECK --interval=15s --timeout=3s CMD wget -qO- http://127.0.0.1/nginx-health || exit 1
# [sec] config.js 만 nginx 가 쓰게 하고 비 root 실행
RUN install -o nginx -g nginx -m 644 /dev/null /usr/share/nginx/html/config.js
USER nginx
