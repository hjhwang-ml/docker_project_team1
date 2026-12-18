# 빌드: docker build -t harbor.internal:8443/p4/valkey:<태그> valkey
# base 이미지에 캐시 전용 설정만 얹는다. 비밀번호는 이미지에 넣지 않고 실행할 때 VALKEY_PASSWORD로 받는다.
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/valkey:8-alpine
# [sec] 보안 업데이트
RUN apk upgrade --no-cache
COPY valkey.conf /usr/local/etc/valkey/valkey.conf
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD valkey-cli -a "$VALKEY_PASSWORD" --no-auth-warning ping | grep -q PONG
# exec: valkey가 PID 1이 되어 SIGTERM을 직접 받는다(종료 신호 처리)
# [sec] 비 root 실행
USER valkey:valkey
CMD ["sh", "-c", "exec valkey-server /usr/local/etc/valkey/valkey.conf --requirepass \"$VALKEY_PASSWORD\""]
