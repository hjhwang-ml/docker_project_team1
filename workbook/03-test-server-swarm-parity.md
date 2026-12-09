# 03. test 서버를 스웜과 같은 모양으로 맞추기

목표: test 서버에서 쓰던 compose 파일을 **고치지 않고** 스웜에 `docker stack deploy`로 올린다.
대상: test 서버(192.168.0.217) `~/p4-compose`, 계정 kevin
파일: [`infra/test-server/networks.sh`](../infra/test-server/networks.sh), [`dev/compose.app.yml`](../dev/compose.app.yml), [`dev/.env.swarm.example`](../dev/.env.swarm.example)

## 무엇을 맞추나

| 항목 | 스웜 (swarm-manager) | test 서버 | 같은가 |
|---|---|---|---|
| 네트워크 이름·서브넷 | frontend 10.200.1.0/24, backend 10.200.2.0/24, monitoring 10.200.3.0/24 | 같음 | ✅ |
| backend 인터넷 차단 | overlay `--internal` | bridge `--internal` | ✅ |
| 네트워크 정의 | 매니저에서 미리 생성 → 파일에서 `external: true` | `networks.sh`로 미리 생성 → `external: true` | ✅ 파일이 같음 |
| 드라이버 | overlay | bridge | 파일에 안 드러남 |
| 서비스 찾기 | 서비스 이름(stack 이 별칭을 붙여 줌) | 서비스 이름 | ✅ |
| 노드 지정·replicas | `deploy.placement`, `APP_REPLICAS=2` | compose 가 placement 무시, `APP_REPLICAS=1` | 변수만 다름 |
| 재시작 | `deploy.restart_policy: any` | `restart: always` | 둘 다 적어 둠 |
| 비밀값 | `.env.swarm`(나중에 docker secret + `*_FILE`) | `.env` | 앱이 둘 다 지원 |

## compose 파일 규칙 (데이터 담당 `compose.yml`도 똑같이)

스웜에서 직접 확인한 것입니다(Docker 29.10.1).

1. **`profiles:` 금지** — `docker stack deploy`가 `additional property 'profiles' is not allowed`로 **배포 전체를 거부**합니다.
2. **네트워크는 `external: true`** — 파일이 네트워크를 만들지 않습니다. 이름은 `frontend`/`backend`/`monitoring`만 씁니다.
3. **`container_name`, `build:`, `depends_on`, `links` 금지** — 스웜이 지원하지 않거나 무시합니다.
4. **`restart: always`와 `deploy.restart_policy`를 둘 다** — 스웜은 `restart:`를 무시(`Ignoring unsupported options: restart` 경고만), compose 는 둘 다 지킵니다.
5. **노드 지정은 `deploy.placement.constraints`에 미리 적기** — compose 는 무시하고(경고만), 스웜은 지킵니다.
6. **환경마다 다른 값은 변수로** — 태그, replicas, DB 주소. 값은 `.env`(test) / `.env.swarm`(스웜).
7. **이미지는 Harbor 주소로** — `harbor.internal:8443/p4/...`. 모든 노드가 Harbor CA를 등록해 둬야 pull 됩니다([워크북 02](02-harbor-client.md)).

compose 에서 나는 `deploy.placement is only honored by the Swarm scheduler` 경고는 정상입니다.

## 데이터 계층에서 따로 정할 것

- **인터넷이 필요한 컨테이너**: backend 는 internal 이라 밖으로 못 나갑니다. TMDB를 부르는 **collector**는 `frontend`에도 붙여야 합니다(be-* 가 frontend 로 나가는 것과 같은 방식).
- **한 번 돌고 끝나는 작업(collector, refiner)**: `profiles`를 못 쓰므로 `compose.yml`에 두면 `up -d` 때마다 같이 뜹니다. `compose.jobs.yml`로 따로 빼서 `COMPOSE_FILE`에 넣지 않고 필요할 때 `docker compose -f compose.jobs.yml run --rm collector`로 돌리길 권합니다. 스웜에서는 같은 파일에 `deploy: { mode: replicated-job }`을 적으면 한 번만 실행됩니다.
- **DB 저장 위치**: 스웜 규칙이 "노드 고정 + 이름 있는 볼륨"이라, test 서버도 `/DATA` 바인드 대신 이름 있는 볼륨을 쓰면 `volumes:` 블록까지 같아집니다. 기존 데이터를 옮겨야 하니 데이터 담당 판단에 맡깁니다.
- **DB 주소**: 스웜에서 MariaDB master/slave, Mongo 3대처럼 이름이 달라지면 `.env.swarm`의 `MARIADB_HOST`·`MONGO_HOSTS` 등만 바꿉니다(앱 이미지는 그대로).

## test 서버 적용 순서

⚠️ 네트워크를 바꾸려면 컨테이너를 모두 내렸다가 올려야 합니다(1~2분 중단). 같이 쓰는 팀원에게 먼저 알리세요. DB 데이터는 `/DATA`에 있어서 지워지지 않습니다.

### 1. 최신 파일 받기
```bash
cd ~ && git clone https://github.com/hjhwang-ml/docker_project_team1.git 2>/dev/null || git -C ~/docker_project_team1 pull
cd ~/p4-compose
cp compose.yml compose.yml.bak.$(date +%m%d%H%M)
cp compose.app.yml compose.app.yml.bak.$(date +%m%d%H%M)
cp ~/docker_project_team1/dev/compose.app.yml .
```

### 2. compose.yml 정리 (네트워크를 external 로)
⚠️ `profiles:` 줄은 **그 서비스의 이미지가 Harbor에 올라간 뒤에** 지웁니다. 이미지가 없는 서비스(2026-12-09 기준 collector·refiner·kafka-connect)의 profiles 를 먼저 지우면 `up -d`가 이미지를 못 받아 실패하고 서비스가 내려간 채로 남습니다. 스웜 배포 전까지만 지우면 됩니다.
```bash
awk '/^[A-Za-z]/{skip=($1=="networks:")} !skip' compose.yml > compose.yml.new
cat >> compose.yml.new <<'EOF'

networks:
  frontend:   { external: true }
  backend:    { external: true }
  monitoring: { external: true }
EOF
mv compose.yml.new compose.yml
grep -n -A4 '^networks:' compose.yml
```
✅ 맨 아래 `networks:` 블록이 하나만 있고 세 줄 모두 `external: true`

collector·refiner 를 `compose.jobs.yml`로 뺄지는 데이터 담당과 정한 뒤 합니다.
`docker network prune -f`는 쓰지 않습니다. 공용 서버에서 다른 사람이 쓰는 네트워크까지 지울 수 있습니다.

### 3. 내리고 → 네트워크 다시 만들고 → 올리기
```bash
cd ~/p4-compose
docker compose down                                  # 볼륨은 지우지 않음 (-v 붙이지 말 것)
docker network ls --filter name=frontend --filter name=backend --filter name=monitoring
# 예전 compose 네트워크(p4_frontend, p4_backend 등)에 붙은 컨테이너가 0개인지 확인하고 그것만 지운다
for n in $(docker network ls --format '{{.Name}}' | grep -E '^p4_(frontend|backend|monitoring)$'); do
  [ "$(docker network inspect $n -f '{{len .Containers}}')" = 0 ] && docker network rm $n
done
bash ~/docker_project_team1/infra/test-server/networks.sh
docker compose up -d
```
✅ `networks.sh`가 `+ frontend`, `+ backend … --internal`, `+ monitoring` 을 출력

### 4. 확인
```bash
docker compose ps
docker network inspect backend -f '{{.Internal}} {{range .IPAM.Config}}{{.Subnet}}{{end}}'
docker compose exec be-content python -c "import socket;print(socket.gethostbyname('mariadb'))"
bash ~/docker_project_team1/dev/scripts/smoke.sh
```
✅ 모두 healthy, `true 10.200.2.0/24`, `10.200.2.x` 주소, 스모크 테스트 통과
(smoke.sh 는 회원가입을 시험하므로 실행할 때마다 테스트 계정이 하나씩 생깁니다)

### 적용 기록
- 2026-12-09 test 서버 적용 완료: 서비스 9개 healthy, smoke 25개 통과, 중단 1분 미만. 백업 `compose.yml.bak.12091738`, `compose.app.yml.bak.12091738`
- 남은 것: collector·refiner·kafka-connect·monstache 의 profiles 제거(이미지 준비 후), collector 를 frontend 에도 연결, collector·refiner 의 `env_file: .env`를 필요한 변수만 넘기도록 변경

## 스웜으로 옮길 때 (swarm-manager)

```bash
git clone https://github.com/hjhwang-ml/docker_project_team1.git && cd docker_project_team1
cp dev/.env.swarm.example .env.swarm    # 비밀값 채우기
# compose.yml(데이터 계층)도 같은 폴더에 둔다
set -a; . ./.env.swarm; set +a
docker stack deploy -c compose.yml -c dev/compose.app.yml --with-registry-auth p4
docker service ls
```
- `--with-registry-auth`: 매니저의 Harbor 로그인 정보를 워커에 넘겨서 워커가 이미지를 받을 수 있게 합니다.
- `docker service create`로 하나씩 띄우는 대신 stack 으로 올리는 이유: test 서버와 **같은 파일**을 쓰므로 옮기면서 옵션을 다시 적다가 빠뜨릴 일이 없습니다. 팀 공지의 규칙(매니저에서 실행, 정해진 네트워크만, constraint 필수, DB는 backend 만)은 파일 안에 이미 들어 있습니다.
