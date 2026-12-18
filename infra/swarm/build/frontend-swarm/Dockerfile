# 스웜 전용 변형. 애플리케이션 코드는 손대지 않고 nginx 설정과 기동 대기 스크립트만 교체한다.
# 원본 p4/frontend:v0.3.12 은 Harbor 에 그대로 남는다.
FROM harbor.internal:8443/p4/frontend:v0.3.12
# [sec] 아래 RUN(chmod 등)은 root 로 실행
USER root

COPY conf.d/default.conf                  /etc/nginx/conf.d/default.conf
COPY entrypoint.d/45-wait-backends.sh     /docker-entrypoint.d/45-wait-backends.sh
RUN chmod 0755 /docker-entrypoint.d/45-wait-backends.sh

LABEL org.opencontainers.image.base.name="harbor.internal:8443/p4/frontend:v0.3.12" \
      org.opencontainers.image.title="SceneSpot frontend (Swarm variant)" \
      org.opencontainers.image.authors="infra" \
      scenespot.variant="swarm" \
      scenespot.changes="1) upstream be-* -> tasks.be-* (VIP L4 -> nginx L7) 2) set_real_ip_from 10.200.1.0/24 enabled 3) X-Forwarded-Proto honors upstream value 4) wait-backends waits on tasks.* 5) access log shows upstream address"
# [sec] 비 root 실행
USER nginx
