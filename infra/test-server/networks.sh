#!/bin/bash
# test 서버(컴포즈 단일 호스트)에 스웜과 같은 네트워크를 만든다.
# 실행: test 서버에서  bash networks.sh   (도커 그룹 계정이면 sudo 불필요)
#
# 근거
# - 스웜 매니저에서 만든 overlay 와 이름·서브넷·성격(backend=internal, monitoring=attachable)을 똑같이 맞춘다.
#   그러면 compose 파일의 networks: 블록이 두 환경에서 같고(external: true), 옮길 때 파일을 고칠 일이 없다.
# - 드라이버만 다르다: 단일 호스트라 bridge, 스웜은 overlay. 이 차이는 compose 파일에 드러나지 않는다.
# - 서브넷이 같아서 IP·방화벽 규칙·문서를 두 환경에서 같이 쓸 수 있다.
#   (10.200.0.0/24 는 스웜 ingress 자리라 여기서는 만들지 않는다)
set -e

create() {   # 이름 서브넷 [추가 옵션]
  local name=$1 subnet=$2; shift 2
  if docker network inspect "$name" >/dev/null 2>&1; then
    if [ -n "$(docker network inspect "$name" -f '{{index .Labels "com.docker.compose.network"}}')" ]; then
      echo "!! $name 은 compose 가 만든 네트워크입니다. 먼저 docker compose down 후 docker network rm $name" >&2
      exit 1
    fi
    echo "= $name 이미 있음: $(docker network inspect "$name" -f '{{range .IPAM.Config}}{{.Subnet}}{{end}} internal={{.Internal}}')"
    return
  fi
  docker network create --driver bridge --subnet "$subnet" "$@" "$name" >/dev/null
  echo "+ $name $subnet $*"
}

create frontend   10.200.1.0/24
create backend    10.200.2.0/24 --internal     # DB망: 인터넷으로 나가지 못함(스웜 backend 와 동일)
create monitoring 10.200.3.0/24 --attachable   # bridge 는 원래 attachable 이라 의미는 없지만 스웜과 맞춰 적어 둠

docker network ls --filter name='^(frontend|backend|monitoring)$'
