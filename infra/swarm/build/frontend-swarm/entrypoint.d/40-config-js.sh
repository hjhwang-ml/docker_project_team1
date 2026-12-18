#!/bin/sh
# 컨테이너 시작 때 환경변수로 config.js를 만든다.
# 근거: 카카오 키를 이미지에 굽지 않으면 테스트·스웜에서 같은 이미지를 쓰고 키만 바꿀 수 있다.
# (카카오 JavaScript 키는 브라우저에 노출되는 공개 키다. 보호는 카카오 개발자 콘솔의 '사이트 도메인' 제한으로 한다.)
set -eu
key=$(printf '%s' "${KAKAO_JS_KEY:-}" | tr -cd 'A-Za-z0-9')   # 따옴표 등 이상한 문자를 걸러 JS 주입 방지
printf 'window.SCENESPOT_CONFIG = { kakaoJsKey: "%s" };\n' "$key" > /usr/share/nginx/html/config.js
echo "config.js 생성 (kakao key: $([ -n "$key" ] && echo set || echo empty))"
