#!/usr/bin/env bash
# ES 가 뜨면 SceneSpot 인덱스·별칭을 만든다(백그라운드, 이미 있으면 건너뜀). ES 는 원래 스크립트 그대로.
/opt/scenespot/init-indices.sh &
exec /usr/local/bin/docker-entrypoint.sh eswrapper
