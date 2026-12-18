#!/bin/bash
# Harbor CA 를 전 노드의 Docker 신뢰 저장소에 설치하고 로그인·pull 까지 검증한다.
#   사용: 10-harbor-ca.sh
# 전제: 00-ssh-setup.sh 완료 (키 접속)
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
. "$DIR/nodes.env"
CA_LOCAL="/home/kevin/harbor-ca.crt"

# 1) harbor 에서 CA 가져오기
if [ -f "$CA_LOCAL" ]; then
  echo "[건너뜀] 이미 있음: $CA_LOCAL"
else
  echo "[가져오기] harbor:/home/kevin/harbor-cert/ca.crt"
  scp -o StrictHostKeyChecking=accept-new \
      "$SSH_USER@$HARBOR_ADDR:/home/kevin/harbor-cert/ca.crt" "$CA_LOCAL" || exit 1
fi

# 2) 올바른 CA 인지 확인 — Harbor 서버 인증서의 발급자와 일치해야 한다
echo; echo "=== 받은 CA ==="
openssl x509 -in "$CA_LOCAL" -noout -subject -ext basicConstraints
echo "=== Harbor 서버 인증서의 발급자 (일치해야 함) ==="
timeout 10 openssl s_client -connect "$HARBOR_REG" -servername harbor.internal </dev/null 2>/dev/null \
  | openssl x509 -noout -issuer
echo

# 3) 전 노드에 파일 배포
echo "=== CA 파일 배포 ==="
"$DIR/bin/swarm-cp.sh" "$CA_LOCAL" /home/kevin

# 4) certs.d 에 설치 (sudo 필요 — 비밀번호 1회)
echo; echo "=== certs.d 설치 ==="
"$DIR/bin/swarm-all.sh" -s "
mkdir -p '/etc/docker/certs.d/$HARBOR_REG'
# 디렉터리 이름은 이미지에 쓰는 '레지스트리:포트' 문자열과 정확히 같아야 한다
cp /home/kevin/harbor-ca.crt '/etc/docker/certs.d/$HARBOR_REG/ca.crt'
# 파일명은 반드시 ca.crt. dockerd 재시작은 필요 없다(요청 시마다 읽음)
chmod 644 '/etc/docker/certs.d/$HARBOR_REG/ca.crt'
ls -l '/etc/docker/certs.d/$HARBOR_REG/'
"

# 5) 로그인 (비밀번호 1회 입력 → 전 노드 재사용, stdin 으로만 전달)
echo; echo "=== Harbor 로그인 ==="
printf 'Harbor 계정 (기본 nara): '; read -r HU; HU="${HU:-nara}"
printf 'Harbor 비밀번호 (화면에 안 보임): '; read -rs HP; echo
echo "$NODES" | while read -r name addr; do
  [ -n "${name:-}" ] || continue
  case "$name" in \#*) continue ;; esac
  printf '%-15s ' "$name"
  if [ "$addr" = "local" ]; then
    printf '%s' "$HP" | docker login "$HARBOR_REG" -u "$HU" --password-stdin 2>&1 | tail -1
  else
    printf '%s' "$HP" | ssh -o BatchMode=yes "$SSH_USER@$addr" \
      "docker login '$HARBOR_REG' -u '$HU' --password-stdin" 2>&1 | tail -1
  fi
done
unset HP
# --password-stdin : 비밀번호가 명령줄(ps, 셸 히스토리)에 남지 않는다

# 6) pull 검증 — CA·로그인·네트워크를 한 번에 확인
echo; echo "=== pull 검증 ==="
"$DIR/bin/swarm-all.sh" "docker pull '$HARBOR_REG/p4/base/nginx:stable-alpine' >/dev/null 2>&1 \
  && echo 'pull OK' || { echo 'pull 실패'; docker pull '$HARBOR_REG/p4/base/nginx:stable-alpine' 2>&1 | tail -3; }"
