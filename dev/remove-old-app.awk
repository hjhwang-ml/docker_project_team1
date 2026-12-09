# compose.yml 의 services: 아래에서 예전 앱 블록(frontend, backend)만 지운다.
# 맨 아래 networks: 의 frontend/backend(네트워크 이름)는 건드리지 않는다.
/^[A-Za-z]/                                  { sec = $1; skip = 0 }
sec == "services:" && /^  (frontend|backend):[ \t]*$/ { skip = 1; next }
skip && /^  [A-Za-z0-9_.-]+:/                { skip = 0 }
!skip
