#!/usr/bin/env bash
# secret 과 config 를 만든다.
#
# ★ 이 스크립트에는 비밀값이 들어 있지 않다. ★
#   스크립트는 git 이나 Harbor 로 퍼진다. 값이 적혀 있으면 그대로 유출된다.
#   값은 --from <디렉터리> 로 받거나, 없으면 사람에게 묻는다.
#
# 값을 담은 디렉터리의 파일 이름은 secret 이름과 같아야 한다:
#   <디렉터리>/mariadb_password_v1
#   <디렉터리>/mongo_uri_v1
#   <디렉터리>/elastic_password_v1
#   <디렉터리>/jwt_secret_v1
#   <디렉터리>/haproxy_pem_v1        (인증서+개인키를 이어 붙인 PEM)
#
# 그 디렉터리를 어디에 어떻게 보관할지가 백업·재난복구 설계의 핵심이다.
# 평문으로 NFS 에 올리면 NFS 를 읽는 누구나 TLS 를 흉내 낼 수 있다.
#
# 스웜 secret 은 수정이 불가능하다. 값을 바꾸려면 _v2 를 만들어 교체한다:
#   docker service update --secret-rm <v1> --secret-add source=<v2>,target=<이름> <서비스>
#
# 사용:
#   bin/41-deploy-secrets.sh                     현재 상태만 보여준다
#   bin/41-deploy-secrets.sh --apply             없는 것만 만든다 (값은 물어본다)
#   bin/41-deploy-secrets.sh --apply --from ~/restore   디렉터리에서 값을 읽는다
set -euo pipefail
cd "$(dirname "$0")/.."
. bin/deploy.env

APPLY=0; SRC=""
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --from)  shift; SRC="${1:-}" ;;
    *) echo "모르는 옵션: $1"; exit 1 ;;
  esac
  shift
done

docker node ls >/dev/null 2>&1 || { echo "스웜 매니저에서 실행하세요."; exit 1; }

have() { docker secret inspect "$1" >/dev/null 2>&1; }

# $1=secret 이름  $2=설명  $3=generate 면 없을 때 난수 생성 제안
make_secret() {
  local name="$1" desc="$2" mode="${3:-ask}"

  if have "$name"; then
    printf '  %-22s 있음\n' "$name"
    return 0
  fi
  if [ "$APPLY" != "1" ]; then
    printf '  %-22s 없음 — 생성 필요 (--apply)   %s\n' "$name" "$desc"
    return 0
  fi

  # ① 복원 디렉터리에 파일이 있으면 그걸 쓴다
  if [ -n "$SRC" ] && [ -f "$SRC/$name" ]; then
    docker secret create "$name" "$SRC/$name" >/dev/null
    printf '  %-22s 생성함 (파일: %s)\n' "$name" "$SRC/$name"
    return 0
  fi

  # ② 난수로 만들어도 되는 값이면 제안한다
  if [ "$mode" = "generate" ]; then
    echo "  $name 이 없습니다. ($desc)"
    printf '    난수로 새로 만들까요? [y/N] '
    read -r ans
    if [ "$ans" = "y" ] || [ "$ans" = "Y" ]; then
      openssl rand -base64 48 | tr -d '\n' | docker secret create "$name" - >/dev/null
      printf '  %-22s 생성함 (난수 48바이트)\n' "$name"
      echo "    ※ 주의: 서명 키가 바뀌면 기존에 발급된 토큰이 전부 무효가 됩니다(전원 재로그인)."
      return 0
    fi
  fi

  # ③ 사람에게 묻는다. 화면에 안 보이고 셸 히스토리에도 안 남는다.
  printf '  %s 값을 입력하세요 (%s, 화면에 안 보임): ' "$name" "$desc"
  read -rs val; echo
  if [ -z "$val" ]; then
    printf '  %-22s 건너뜀 (값 없음)\n' "$name"
    return 0
  fi
  printf '%s' "$val" | docker secret create "$name" - >/dev/null
  unset val
  printf '  %-22s 생성함 (입력값)\n' "$name"
}

echo "=== secret ==="
make_secret "$SEC_MARIADB"  "MariaDB 비밀번호"
make_secret "$SEC_MONGO"    "MongoDB 접속 URI (mongodb://... 형식이어야 함)"
make_secret "$SEC_ELASTIC"  "Elasticsearch 비밀번호"
make_secret "$SEC_JWT"      "JWT 서명 키" generate

echo "  --- TLS ---"
if have "$HAPROXY_PEM_NAME"; then
  printf '  %-22s 있음\n' "$HAPROXY_PEM_NAME"
elif [ "$APPLY" = "1" ] && [ -n "$SRC" ] && [ -f "$SRC/$HAPROXY_PEM_NAME" ]; then
  docker secret create "$HAPROXY_PEM_NAME" "$SRC/$HAPROXY_PEM_NAME" >/dev/null
  printf '  %-22s 생성함 (파일: %s)\n' "$HAPROXY_PEM_NAME" "$SRC/$HAPROXY_PEM_NAME"
else
  printf '  %-22s 없음\n' "$HAPROXY_PEM_NAME"
  echo "    TLS 인증서+개인키는 난수로 만들 수 없다. 둘 중 하나를 해야 한다:"
  echo "      1) 백업에서 복원:  --from <디렉터리> 에 $HAPROXY_PEM_NAME 파일을 두고 다시 실행"
  echo "      2) 새로 발급:      우리 CA 로 서버 인증서를 다시 끊는다"
  echo "         → 2번을 하면 팀원 PC 에 설치된 CA 로는 계속 신뢰되지만,"
  echo "           CA 자체를 잃었다면 팀원 PC 전부에 새 CA 를 다시 설치해야 한다."
  echo "         ※ 그래서 CA 개인키가 백업 대상 1순위다."
fi

echo
echo "=== config ==="
if docker config inspect "$HAPROXY_CFG_NAME" >/dev/null 2>&1; then
  printf '  %-22s 있음\n' "$HAPROXY_CFG_NAME"
elif [ "$APPLY" = "1" ]; then
  src=""
  [ -n "$SRC" ] && [ -f "$SRC/$HAPROXY_CFG_NAME" ] && src="$SRC/$HAPROXY_CFG_NAME"
  [ -z "$src" ] && [ -f "$HAPROXY_CFG_SRC" ] && src="$HAPROXY_CFG_SRC"
  if [ -n "$src" ]; then
    docker config create "$HAPROXY_CFG_NAME" "$src" >/dev/null
    printf '  %-22s 생성함 (파일: %s)\n' "$HAPROXY_CFG_NAME" "$src"
  else
    printf '  %-22s 원본 파일을 찾지 못함 (%s)\n' "$HAPROXY_CFG_NAME" "$HAPROXY_CFG_SRC"
  fi
else
  printf '  %-22s 없음 — 생성 필요 (--apply)\n' "$HAPROXY_CFG_NAME"
fi

echo
echo "=== 현재 목록 ==="
docker secret ls --format '  secret  {{.Name}}'
docker config ls --format '  config  {{.Name}}'
