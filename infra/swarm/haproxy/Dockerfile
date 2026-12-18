FROM harbor.internal:8443/p4/base/haproxy:3.4-alpine

ARG REVISION=unknown
ARG CREATED=unknown
LABEL org.opencontainers.image.title="scenespot-haproxy" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.created="${CREATED}"

USER root
RUN apk upgrade --no-cache

COPY --chown=haproxy:haproxy --chmod=0440 haproxy.cfg /usr/local/etc/haproxy/haproxy.cfg

USER haproxy
