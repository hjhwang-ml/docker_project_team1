# SceneSpot 앱 (프론트 + 백엔드 3개 + Valkey)

테스트 서버(컴포즈 단일 호스트)용 소스. 골격(v0.1.x, `backend` 1개)을 기능별 3개 백엔드로 나누고 17개 API와 화면을 붙였다.

> test 서버에서는 이 폴더(`~/docker_project_team1/dev`)에서 수정·빌드한다. 예전 `~/p4-app`은 쓰지 않는다.
> 개발 담당: 프론트·백엔드·Valkey. 데이터 계층(compose.yml)은 데이터 담당 소관이라 여기 없다.

```
dev/
├── common/scenespot_common/   세 백엔드 공통: 환경변수(_FILE 지원)·DB 연결·Valkey 캐시·JSON 로그·/live·/health·/metrics
├── be-content/                조회 API 7개   (MariaDB 읽기 + Mongo 표시 데이터 + Valkey)
├── be-search/                 검색 API 2개   (Elasticsearch + Valkey)
├── be-user/                   회원 API 8개 + 로그아웃·방문기록 조회 (MariaDB + Valkey)
├── frontend/                  Nginx(API 라우팅·백엔드 연결 재사용) + HTML/CSS/JS (빌드 도구 없음)
├── valkey/                    캐시 전용 Valkey 설정(valkey.conf) + Dockerfile
├── db/                        MariaDB 스키마(안), 샘플 데이터, ES 인덱스, load_sample.sh
├── scripts/smoke.sh           Nginx를 거쳐 대표 API를 호출하는 스모크 테스트
├── compose.app.yml            앱 계층 compose — test 서버(compose)와 스웜(stack deploy)에서 같은 파일 사용
├── .env.swarm.example         스웜에서만 다른 값(replicas 2, DB 주소 등)
├── remove-old-app.awk         compose.yml 에서 예전 frontend/backend 블록만 지우는 스크립트
└── .env.example               .env 에 추가할 값
```

## 소스 수정 후 테스트 순서 (test 서버)

```bash
# 0) 변수 — 고친 서비스와 새 태그 (태그는 덮어쓰지 말고 항상 올린다)
REG=harbor.internal:8443/p4; S=be-content; TAG=v0.3.1

# 1) 빌드 (백엔드는 dev/ 가 컨텍스트: common/ 공유)
cd ~/docker_project_team1/dev
docker build -f $S/Dockerfile -t $REG/$S:$TAG .        # be-content | be-search | be-user
# docker build -t $REG/frontend:$TAG frontend           # 프론트
# docker build -t $REG/valkey:$TAG valkey               # Valkey

# 2) Harbor push
docker push $REG/$S:$TAG

# 3) .env 태그만 바꾸고 그 서비스만 다시 띄우기 (다른 컨테이너는 그대로)
cd ~/p4-compose
V=$(echo ${S^^} | tr - _)_TAG                            # be-content → BE_CONTENT_TAG, frontend → FRONTEND_TAG(아래 주의)
sed -i "s/^$V=.*/$V=$TAG/" .env && grep "^$V=" .env
docker compose up -d --no-deps $S

# 4) 확인
sleep 10
docker compose ps $S
docker compose logs $S --tail 20
bash ~/docker_project_team1/dev/scripts/smoke.sh
```
- push 전에 같은 태그가 Harbor에 없는지 본다: `docker manifest inspect $REG/$S:$TAG` 가 실패해야 새 태그다.
- 프론트 태그 변수는 `FE_TAG`라서 3)의 `V=`를 `V=FE_TAG`로 직접 적는다. Valkey는 `V=VALKEY_TAG`.
- 프론트를 고쳤으면 `index.html`·`app.js`의 `?v=` 숫자도 올린다(브라우저가 예전 JS·CSS를 캐시에서 쓰지 않게).
- DB 컬럼을 바꿨으면 `bash ~/docker_project_team1/dev/db/load_sample.sh`를 다시 돌린다(컬럼 추가 + 캐시 비우기).
- 응답 형식을 바꿨는데 화면이 그대로면 캐시(최대 1시간) 때문이다 → `load_sample.sh` 마지막 단계처럼 `cache:*` 키를 지운다.

## Valkey

| 설정 | 값 | 근거 |
|---|---|---|
| 영속화 | `save ""`, `appendonly no` | 캐시·로그인 카운터만 두므로 재시작 시 비어도 된다. 디스크 I/O·볼륨·백업 불필요 |
| `maxmemory` | 256mb (컨테이너 상한 384m) | 상한 안에서 Valkey가 스스로 지우게 해서 OOM으로 죽지 않게 |
| `maxmemory-policy` | `allkeys-lru` | 오래 안 쓴 키부터 축출. TTL 없는 키가 실수로 생겨도 쌓이지 않음 |
| `lazyfree-*` | yes | 축출·만료를 백그라운드로 처리해 응답 지연 감소 |
| 위험 명령 | `FLUSHALL`, `FLUSHDB`, `KEYS`, `DEBUG` 비활성 | 실수로 전체 삭제 방지, `KEYS`는 키가 많을 때 서버를 멈춤 → `SCAN` 사용 |
| 비밀번호 | 실행 시 `VALKEY_PASSWORD`로 주입 | 이미지에 비밀값을 굽지 않는다 |

`compose.app.yml`의 `valkey:` 블록이 compose.yml의 valkey를 이 이미지로 덮어쓴다.
**Valkey 이미지를 Harbor에 push한 뒤에** 새 compose.app.yml을 넣어야 한다(없는 이미지를 받으려다 실패하지 않게).

## 프록시·게이트웨이 앞에 둘 때 (be-content·be-search v0.3.1, be-user v0.2.1, frontend v0.3.3 부터)

| 항목 | 동작 | 바꾸는 곳 |
|---|---|---|
| 실제 클라이언트 IP | 프론트 Nginx가 정해서 `X-Forwarded-For`를 **덮어써** 넘긴다(클라이언트가 넣은 값은 버림). 백엔드는 frontend 망(`10.200.1.0/24`)에서 온 값만 믿는다. 로그 `client`와 로그인 제한이 같은 값(`client_ip()`)을 쓴다. | HAProxy를 앞에 두면 `nginx.conf`의 `set_real_ip_from`에 HAProxy(스웜이면 ingress `10.200.0.0/24`) 주소 추가. 백엔드 신뢰 대역은 `FORWARDED_ALLOW_IPS` |
| 요청 ID | `X-Request-ID`를 앞단에서 받거나 Nginx가 만들고, Nginx 로그(`rid=`)·백엔드 로그(`request_id`)·응답 헤더에 같은 값이 남는다. | — |
| 처리 시간 | 응답 헤더 `Server-Timing: app;dur=<ms>` = 백엔드 처리 시간. 전체 응답시간 − dur = 프록시 구간 비용. Nginx 로그는 `rt`(전체)·`urt`(백엔드). | 끄기: `SERVER_TIMING=false` |
| 연결 재사용 | Nginx `upstream`이 백엔드 연결을 재사용한다(`keepalive`, 60초). 백엔드 keep-alive는 75초로 항상 더 길게 둔다(짧으면 간헐적 502). | `UVICORN_TIMEOUT_KEEP_ALIVE` |
| 백엔드 주소 변경 | `upstream`의 `resolve`가 Docker DNS를 계속 다시 조회한다 → 백엔드 재시작·scale 후에도 다시 붙는다(실측 1초). | — |
| 시작 순서 | 프론트가 백엔드 이름이 DNS에 잡힐 때까지 최대 30초 기다린 뒤 뜬다(`frontend/45-wait-backends.sh`). 없으면 Nginx가 첫 조회 실패 후 약 30초 동안 502를 낸다(실측 27초). | `WAIT_BACKENDS_SEC` |

게이트웨이(Kong·APISIX 등)를 붙일 때 지킬 것
- 경로를 바꾸지 않고 그대로 넘긴다(prefix strip 금지). 라우팅: `/api/v1/search*` → be-search, `/api/v1/auth/*`·`/api/v1/me*` → be-user, `/api/v1/contents*`·`/locations*`·`/regions*` → be-content
- 헬스체크는 `/live`. `/health`는 DB가 잠깐 끊겨도 503이라 replica 전체가 빠진다.
- 프론트와 같은 주소(same-origin)에 둔다. 다른 호스트로 빼면 쿠키(`path=/api/`, SameSite=Lax)·CORS를 다시 설계해야 한다.
- 재시도는 GET만. POST(가입·방문 인증)는 중복 생성 위험이 있다.
- `X-Forwarded-For`는 덮어쓰지 말고 덧붙이고, frontend 망 안에서 백엔드에 붙인다(그래야 백엔드가 그 값을 믿는다).
- 백엔드끼리는 서로 호출하지 않는다 → 동서 트래픽용 중간 프록시는 필요 없다. 세션이 없어(JWT 쿠키) sticky session도 필요 없다.

## API 목록

브라우저는 `/api/v1/...` 한 주소만 보고, Nginx가 경로 접두어로 나눠 보낸다. 문서(Swagger): `/api/docs/content`, `/api/docs/search`, `/api/docs/user`

| 서비스 | 메서드 · 경로 | 기능 | 캐시 TTL |
|---|---|---|---|
| be-content | GET `/regions/stats` | 지역별 촬영지 수 | 10분 |
| | GET `/contents/popular?limit&type` | 인기 작품(촬영지 있는 작품만) | 10분 |
| | GET `/contents/{id}` | 작품 상세 + Mongo의 출연진·배경·예고편 | 1시간 |
| | GET `/contents/{id}/locations` | 작품별 촬영지 | 1시간 |
| | GET `/locations/{id}` | 장소 상세 + 촬영 작품 | 1시간 |
| | GET `/locations/{id}/nearby?radius_m` | 주변 촬영지(거리순) | 1시간 |
| | GET `/locations?region=` 또는 `?bbox=` | 지역별 촬영지 / 지도 영역 | 지역 10분, bbox 없음 |
| be-search | GET `/search/suggest?q` | 자동완성(작품·장소 각 5) | 5분 |
| | GET `/search?q&kind&page` | 검색 | 2분 |
| be-user | POST `/auth/signup` · `/auth/login` · `/auth/logout` | 가입(바로 로그인)·로그인·로그아웃 | — |
| | GET `/me` | 내 정보 | — |
| | GET · PUT · DELETE `/me/favorites[/{id}]` | 찜 조회·추가·해제 | — |
| | GET `/me/recommendations` | 맞춤 추천 | 10분(찜 바뀌면 삭제) |
| | POST `/me/visits/{id}` · GET `/me/visits` | 방문 인증(반경 300m) · 기록 | — |

## 주요 선택과 근거

| 선택 | 근거 |
|---|---|
| ID를 `{source}:{type}:{source_id}` 하나로 통일(MariaDB PK = Mongo `_id` = ES `_id`) | 세 저장소를 매핑 테이블 없이 같은 키로 찾는다. 검색 결과(ES)에서 바로 상세(MariaDB)로 이동한다. |
| 백엔드 공통 코드를 `common/`으로 빼고 빌드 컨텍스트를 루트로 | 연결·캐시·헬스체크를 세 군데 복사하면 한 곳만 고치는 실수가 생긴다. |
| 저장소 연결을 '처음 쓸 때' 맺고 `depends_on` 없음 | 스웜은 `depends_on`을 무시한다. DB보다 먼저 떠도 죽지 않아야 스웜에서도 똑같이 동작한다. |
| `/live`(생존) · `/health`(의존성) 분리 | DB가 잠깐 끊겼다고 백엔드가 재시작되면 장애가 커진다. 컨테이너 헬스체크는 `/live`만 본다. |
| 캐시 실패 시 DB로 바로 진행(fail-open), TTL에 최대 10% 무작위 추가 | 캐시는 성능 장치라 장애가 서비스로 번지면 안 된다. 같은 시각 만료로 DB에 요청이 몰리는 것을 줄인다. |
| 지도 영역(bbox) 조회는 캐시 안 함 | 지도를 움직일 때마다 값이 달라 적중률이 거의 0이고 키만 쌓인다. |
| Mongo 장애 시 작품 상세는 기본 정보만 응답 + 30초 회로 차단 | 표시용 부가 데이터 때문에 상세 화면 전체가 죽지 않게 하고, 장애 중 요청마다 3초씩 기다리지 않게 한다. 부분 결과는 캐시하지 않는다. |
| DB 연결 오류는 500이 아니라 503 | 코드 버그(500)와 일시 장애(503)를 모니터링에서 바로 구분한다. |
| JWT를 HttpOnly + SameSite=Lax 쿠키에 | JS가 토큰을 못 읽어 XSS로 새지 않고, 다른 사이트에서 보낸 변경 요청에는 쿠키가 실리지 않는다(CSRF). 세션 저장소가 필요 없어 Valkey는 캐시 전용으로 유지된다. |
| Argon2id(m=19MiB, t=2, p=1) | OWASP 권장 최소값. 라이브러리 기본값(64MiB)은 동시 로그인 몇 건으로 컨테이너 메모리 상한을 넘는다. |
| 로그인 시도 IP당 10분 10회 | 비밀번호 대입 공격 방어. 사라져도 되는 카운터라 Valkey에 둔다. |
| 클라이언트 IP는 프론트 Nginx 한 곳에서 정하고 `X-Real-IP`·`--forwarded-allow-ips "*"` 를 쓰지 않음 | `X-Real-IP`는 바로 앞 프록시 주소라 프록시가 늘면 모든 사용자가 한 IP로 보여 로그인 제한을 같이 쓴다. `"*"`는 XFF 맨 왼쪽(클라이언트가 위조 가능)을 믿는다. |
| uvicorn 설정을 CMD 인자 대신 `ENV`로 | compose·stack의 `environment:`로 이미지를 다시 빌드하지 않고 바꿀 수 있다. |
| 추천 = 사용자 기반 협업 필터링(SQL) + 같은 장르·인기로 보완 | ML 없이 "나와 같은 곳을 찜한 사람들이 찜한 곳"을 설명할 수 있다. 찜이 없는 사용자(콜드 스타트)도 결과가 나온다. |
| 주변 촬영지: 위경도 사각형으로 먼저 좁힌 뒤 `ST_Distance_Sphere` | `(lat, lng)` 인덱스를 타서 10만 건 전체에 거리 계산을 하지 않는다. |
| 필요한 환경변수만 서비스별로 전달(`env_file` 안 씀) | `.env`를 통째로 넣으면 be-search에도 Mongo root 비밀번호가 들어간다(최소 권한). |
| 서비스별 이미지 태그 변수 | 바뀐 서비스만 배포하고 어느 버전이 떠 있는지 서비스별로 확인한다. |
| 의존성 버전 고정(`==`) | 범위 지정만 했다가 SQLAlchemy 2.1에서 greenlet이 빠져 기동 실패한 적이 있다. |
| 프론트: 빌드 도구 없는 ES 모듈 | Node 빌드 단계가 없어 이미지·파이프라인이 단순하다. 화면 수가 적어 프레임워크 이점이 작다. |
| 카카오 키를 컨테이너 시작 때 `config.js`로 주입 | 이미지에 키를 굽지 않아 테스트·스웜에서 같은 이미지를 쓴다. |
| CSP를 Report-Only로 시작 | 카카오 SDK 도메인이 빠지면 지도가 깨진다. 콘솔에 위반이 없는지 확인한 뒤 강제로 바꾼다. |

## 팀과 맞춰야 할 것

- **MariaDB 스키마는 (안)이다.** 최종 DDL은 DB 설계 담당이 확정한다. 컬럼이 바뀌면 각 `app/main.py`의 SQL을 같이 고친다.
- **ES 매핑·한글 분석기(nori)**는 데이터 적재 담당이 정한다. 필드 이름이 달라지면 `ES_CONTENT_FIELDS`, `ES_LOCATION_FIELDS`만 바꾸면 된다.
- **Mongo·ES 앱 전용 계정**: 지금은 root/elastic으로 붙는다. 읽기 전용 계정이 생기면 환경변수만 바꾼다(최소 권한).
- **방문 인증은 HTTPS에서만 동작한다.** 브라우저 위치 API가 HTTP 주소(192.168.0.217)를 막는다. HAProxy TLS 적용 후 `COOKIE_SECURE=true`와 함께 켠다.
- **카카오 개발자 콘솔 → 플랫폼 → Web 사이트 도메인**에 `http://192.168.0.217`을 등록해야 지도가 뜬다.
- 샘플 데이터(`source=sample`)는 시험용이다. 좌표는 근사값이고 장면 설명은 시험 문구다.
