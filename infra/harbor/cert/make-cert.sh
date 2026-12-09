#!/bin/bash
# Harbor 인증서 발급 (Harbor VM에서 kevin 계정으로 실행)
# 결과: ~/harbor-cert/ 에 ca.crt(팀원에게 배포), ca.key(VM 밖으로 내보내지 않음), harbor.internal.crt/.key
#
# 근거
# - 자체 CA를 만들고 그 CA로 서버 인증서를 서명한다. 서버 인증서를 다시 발급해도
#   팀원 PC에는 ca.crt 하나만 등록해 두면 되므로 다시 배포할 필요가 없다.
# - CA 이름에 팀·프로젝트 이름을 넣지 않는다(다른 팀도 이 Harbor를 쓸 수 있게).
# - 서버 인증서 기간 825일: 브라우저가 허용하는 사설 인증서 최대 기간에 맞췄다.
set -e
mkdir -p ~/harbor-cert && cd ~/harbor-cert

openssl genrsa -out ca.key 4096
openssl req -x509 -new -nodes -sha512 -days 3650 \
  -subj "/C=KR/O=Harbor/CN=Harbor Local CA" \
  -key ca.key -out ca.crt

openssl genrsa -out harbor.internal.key 4096
openssl req -sha512 -new -subj "/C=KR/O=Harbor/CN=harbor.internal" \
  -key harbor.internal.key -out harbor.internal.csr

cp "$(dirname "$(readlink -f "$0")")/v3.ext" ./v3.ext 2>/dev/null || true
openssl x509 -req -sha512 -days 825 -extfile v3.ext \
  -CA ca.crt -CAkey ca.key -CAcreateserial \
  -in harbor.internal.csr -out harbor.internal.crt

chmod 600 ca.key harbor.internal.key
openssl verify -CAfile ca.crt harbor.internal.crt   # harbor.internal.crt: OK
