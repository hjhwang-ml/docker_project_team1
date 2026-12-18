# p4/socket-proxy — linuxserver socket-proxy 위에 OS 패키지 보안 업데이트만 얹음
# 베이스: Harbor p4/base (Docker Hub 원본을 그대로 옮긴 것)
ARG BASE=harbor.internal:8443/p4/base/socket-proxy:3.4.9-r0-ls109
FROM ${BASE}
# Alpine 패키지를 최신 보안 판으로 (haproxy 포함). 캐시를 남기지 않음
RUN apk upgrade --no-cache
# 실행 계정은 바꾸지 않음: s6 초기화가 root 를 요구 (공식 문서). 대신 스택에서 read_only + 포트 미게시 + GET 만 허용
