#!/usr/bin/env bash
# 브로커가 뜨면 SceneSpot 토픽을 만든다(백그라운드, 이미 있으면 건너뜀). 브로커는 원래 스크립트 그대로.
/opt/scenespot/init-topics.sh &
exec /etc/kafka/docker/run "$@"
