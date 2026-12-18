# p4/swarm-visualizer — jtgasper3/swarm-visualizer 를 비root 기본값으로
# 베이스 OS 확인 결과에 따라 RUN 줄을 남기거나 지움 (Alpine 이면 남김, scratch·distroless 면 지움)
ARG BASE=harbor.internal:8443/p4/base/swarm-visualizer:20261216
FROM ${BASE}
# 기본 실행 계정을 nobody(65534)로: 스택에서 user 를 빼먹어도 root 로 뜨지 않게
USER 65534:65534
