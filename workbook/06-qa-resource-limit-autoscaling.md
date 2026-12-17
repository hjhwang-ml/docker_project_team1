# 6. QA — resource limit 과 auto scaling

평소 구성: 부하 테스트 1 ~ 4 는 **test 서버 (192.168.0.217, Docker Compose)**, 테스트 5 와 CPU limit 확인은 **Docker Swarm (manager 192.168.0.210, worker 192.168.0.211, 212, 213, 219)** 에서 합니다. 계정은 kevin 입니다. 부하 도구 k6 (grafana/k6:2.4.0) 는 test 서버의 container 로 실행합니다. 측정이 끝나면 서버 설정은 시작 전 값으로 되돌립니다.

| 번호 | 테스트 | 확인할 것 | 합격 기준 |
|---|---|---|---|
| 1 | average-load test | 16 VUs 에서도 빠르게 응답하고, Elasticsearch 가 지금 memory limit 안에서 버티는가 | p(95) 200 ms 미만, `http_req_failed` 1 % 미만. Elasticsearch OOM 0회, restart 0회, swap 이 늘지 않음 |
| 2 | Kafka memory | 데이터 수집 부하에서 Kafka 가 지금 memory limit 안에서 버티는가 | 메시지 300개 모두 전송, OOM 0회, restart 0회, swap 이 늘지 않음 |
| 3 | CPU limit | be, frontend 에 CPU limit 을 설정해도 빠르게 응답하는가 | p(95) 200 ms 미만, `http_req_failed` 1 % 미만 |
| 4 | scale out (손으로) | 느려졌을 때 container 를 늘리면 다시 빨라지는가 | 같은 bandwidth limit 에서 1개는 p(95) 200 ms 초과, 2개는 200 ms 미만 |
| 5 | auto scaling | 느려졌을 때 script 가 스스로 container 를 늘리고, 한가해지면 줄이는가 | 200 ms 를 넘으면 2개 → 3개, 다시 200 ms 미만, 부하가 끝나면 3개 → 2개 |

- script 원본: [`scripts/`](scripts/) (load.js, load_swarm.js, scale.js, usage.sh, autoscale.sh, bw.sh)

| 용어 | 뜻 |
|---|---|
| VUs | 동시에 요청을 보내는 가상 사용자 (virtual users) |
| p(95) | 요청 100개 가운데 95개가 이 시간 안에 끝나는 시간 |
| `http_req_failed` | 실패한 요청의 비율 |
| throttling | CPU limit 에 닿아 실행이 늦춰지는 것. container 는 종료되지 않음 |
| OOM | memory limit 을 넘어 container 가 강제 종료되는 것 (out of memory) |
| bandwidth limit | container 하나가 1초에 보낼 수 있는 데이터의 양의 제한 |
| scale out, scale in | container 수를 늘리는 것, 줄이는 것 |

- 합격 기준 200 ms 는 k6 문서 (thresholds) 의 첫 예시 값입니다.
- 사이트가 HTTP 200 이 아니면 바로 멈춥니다 (테스트 4, 5 의 일부러 만든 지연은 제외).

## 6-0. 결과 요약

| 번호 | 테스트 | 결과 (2회 측정) | 판정 |
|---|---|---|---|
| 1 | average-load test | 16 VUs, 인기 작품 p(95) 30.83 / 40.75 ms, 실패 0. Elasticsearch OOM 0, restart 0, swap 증가 없음 | 통과 |
| 2 | Kafka memory | 메시지 300개 2회 모두 전송 (2,000 byte, 1,000,000 byte). memory 최대 827, 831 MiB (limit 1024 MiB), OOM 0, restart 0 | 통과 |
| 3 | CPU limit | be 0.5, frontend 0.25 CPU. test 서버 p(95) 최대 35.45 ms, Docker Swarm 최대 32.79 ms, 실패 0 | 통과 |
| 4 | scale out (손으로) | bandwidth limit 200 kbit/s 에서 1개 1,340 ms → 2개 38.01 ms | 통과 |
| 5 | auto scaling | 2회 모두 2개 → 3개 → 2개. 1분째 p(95) 846.32 / 907.59 ms → 5분째 16.77 / 13.36 ms, 실패 0 | 통과 |

resource limit 기준표

| 대상 | resource limit | peak usage | peak utilization (peak usage ÷ resource limit) | 결과 |
|---|---|---|---|---|
| Elasticsearch memory | 2048 MiB | 1665 MiB | 81 % | 현재 limit 적정 |
| Kafka memory | 1024 MiB | 868 MiB | 85 % | 현재 limit 적정 |
| be-content CPU | 0.5 CPU | 0.382 CPU | 76 % | limit 산정 |
| be-search CPU | 0.5 CPU | 0.430 CPU | 86 % | limit 산정 |
| be-user CPU | 0.5 CPU | 0.266 CPU | 53 % | limit 산정 |
| frontend CPU | 0.25 CPU | 0.067 CPU | 27 % | limit 산정 |

- memory 의 peak usage 는 Docker Swarm 의 Grafana 값, CPU 의 peak usage 는 test 서버에서 측정한 값입니다.
- 느려지는 조건 (200 kbit/s, 130 kbit/s) 은 일부러 만든 조건이라 실제 서비스의 확장 기준이 아닙니다. 각 조건은 1 ~ 2회만 측정했습니다.

## 6-1. 준비 (test 서버)

**test 서버 (kevin)** — 서버 크기를 기록합니다. 마지막 줄이 `cgroup2fs` 여야 측정 script 가 동작합니다.

```bash
mkdir -p ~/qa-log; (date; nproc; free -h; df -h /DATA; stat -fc %T /sys/fs/cgroup) | tee ~/qa-log/00_server.txt
```

```text
Wed Dec 16 08:21:09 PM KST 2026
4
               total        used        free      shared  buff/cache   available
Mem:           7.3Gi       3.8Gi       477Mi       2.4Mi       3.2Gi       3.4Gi
Swap:           14Gi       1.4Gi        13Gi
Filesystem      Size  Used Avail Use% Mounted on
/dev/sda4        23G  1.5G   21G   7% /DATA
cgroup2fs
```

**container 수와 CPU limit 확인** — `NanoCpus` 가 0 이면 limit 없음, 250000000 = 0.25 CPU (1,000,000,000 = 1 CPU).

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
```

```bash
docker inspect -f '{{.Name}} NanoCpus={{.HostConfig.NanoCpus}} CpuQuota={{.HostConfig.CpuQuota}}' $(docker ps -q)
```

```text
/p4-be-content-1 NanoCpus=250000000 CpuQuota=0
/p4-be-search-1 NanoCpus=0 CpuQuota=0
/p4-be-user-1 NanoCpus=0 CpuQuota=0
/p4-frontend-1 NanoCpus=0 CpuQuota=0
```

`be-content` 를 1개로 맞추고 CPU limit 을 풉니다. 원래 값 (`be-content` 0.25 CPU) 은 기록해 두었다가 6-5 에서 되돌립니다.

```bash
cd ~/p4-compose && docker compose up -d --no-deps --no-recreate --scale be-content=1 be-content
```

```bash
docker update --cpus 4 p4-be-content-1
```

- `--no-deps`: 연결된 다른 service 는 시작하지 않음 / `--no-recreate`: 실행 중인 container 를 다시 만들지 않음
- `docker update --cpus 4`: 서버의 CPU 가 4개이므로 제한이 없는 것과 같음

**부하 도구와 script** — k6 image 는 서버에서 받고, script 는 **개인 PC 의 저장소 `workbook` 폴더**에서 복사합니다 (서버에서 실행하면 파일을 찾지 못함).

```bash
docker pull grafana/k6:2.4.0
```

```bash
scp scripts/load.js scripts/usage.sh kevin@192.168.0.217:~/
```

- `load.js`: 부하를 보냄 (10초 동안 16 VUs 로 늘리고, 1분 유지, 10초 동안 줄임. VU 하나가 인기 작품, 검색, 회원가입 선택지를 차례로 요청하고 1초 쉼)
- `usage.sh`: container 별 CPU, memory, swap, throttling 의 최댓값을 기록 (읽기만 함)

## 6-2. 테스트 1 — average-load test (test 서버)

**smoke test** — 사용자 1명으로 script 와 주소가 정상인지 먼저 확인합니다.

```bash
docker run --rm -i --name qa-k6 grafana/k6:2.4.0 run --vus 1 --duration 30s - < ~/load.js 2>&1 | tee ~/qa-log/01_smoke.txt
```

```text
    http_req_failed................: 0.00%  0 out of 87
```

`http_req_failed` 가 0.00% 이면 다음으로 갑니다.

- `-i` + `run -`: script 를 표준 입력 (`<`) 으로 전달
- `2>&1 | tee`: 오류 출력까지 화면과 파일에 남김

**16 VUs 측정** — 터미널 둘을 씁니다. 터미널 B 에서 사용량 기록을 시작하고 5초 안에 터미널 A 에서 부하를 줍니다.

터미널 B

```bash
bash ~/usage.sh 90 | tee ~/qa-log/04_usage_1.txt
```

```text
NAME                     CPU_MAX%    MEM_MAX  MEM_LIMIT SWAP_START   SWAP_MAX OOM_KILL  RESTART  THROTTLED
p4-be-content-1              21.0         85        256          0          0        0        0          0
p4-be-search-1               31.5         99        192         43         43        0        0          0
p4-be-user-1                 20.0         99        320         58         58        0        0          0
p4-elasticsearch-1           16.9       1157       2048        472        472        0        0          0
p4-frontend-1                 3.6          8         64          0          0        0        0          0
qa-k6                         6.2         16          -          0          0        0        0          0
```

터미널 A

```bash
docker run --rm -i --name qa-k6 grafana/k6:2.4.0 run - < ~/load.js 2>&1 | tee ~/qa-log/04_k6_1.txt
```

```text
      { name:options }.............: avg=4.32ms  min=1.17ms med=3.83ms  max=25.52ms p(90)=7.76ms  p(95)=8.6ms
      { name:popular }.............: avg=10.81ms min=1.16ms med=8.8ms   max=70.01ms p(90)=23.88ms p(95)=30.83ms
      { name:search }..............: avg=16.54ms min=3.45ms med=15.58ms max=54.9ms  p(90)=28.24ms p(95)=30.73ms
    http_req_failed................: 0.00%  0 out of 3285
```

- 정상: p(95) 세 줄 모두 200 ms 미만, `http_req_failed` 1 % 미만
- 정상: `SWAP_START` 와 `SWAP_MAX` 가 같고 `OOM_KILL`, `RESTART` 가 0 이면 memory limit 안에서 버틴 것
- `CPU_MAX%` 100 % = 1 CPU, `THROTTLED` = CPU limit 에 걸려 기다린 횟수
- 2분 넘게 기다린 뒤 한 번 더 측정합니다. 검색 결과는 2분 동안 cache 에 남아, 바로 다시 재면 Elasticsearch 까지 가지 않아 실제보다 빠르게 나옵니다.

## 6-3. 테스트 2 — Kafka memory (test 서버)

시험용 topic 에 메시지 300개를 1초에 5개씩 보냅니다. 실제 크기 (`--record-size 2000`) 와 최대 크기 (`--record-size 1000000`) 로 한 번씩 합니다.

**시험용 topic 만들기** — 실제 데이터와 섞이지 않게 따로 만듭니다. 부하 도구를 Kafka container 안에서 실행하면 도구의 memory 가 Kafka 사용량에 더해지므로 별도 container 로 실행합니다.

```bash
K=$(docker ps -q --filter label=com.docker.compose.service=kafka); docker run --rm --no-healthcheck --network container:$K -e KAFKA_HEAP_OPTS=-Xmx256m --entrypoint /opt/kafka/bin/kafka-topics.sh $(docker inspect -f '{{.Config.Image}}' $K) --bootstrap-server localhost:9092 --create --topic qa.kafka-load --partitions 3 --replication-factor 1
```

- `--network container:$K`: Kafka container 의 네트워크를 함께 써서 `localhost:9092` 로 접속
- `KAFKA_HEAP_OPTS=-Xmx256m`: 부하 도구가 쓸 memory 의 최댓값
- `--replication-factor 1`: test 서버의 Kafka 는 1대

**메시지 보내기** — 터미널 B 에서 사용량 기록, 터미널 A 에서 부하

터미널 B

```bash
bash ~/usage.sh 80 | tee ~/qa-log/07_usage_kafka_2.txt
```

```text
NAME                     CPU_MAX%    MEM_MAX  MEM_LIMIT SWAP_START   SWAP_MAX OOM_KILL  RESTART  THROTTLED
p4-kafka-1                   90.1        831       1024        177        177        0        0          0
p4-kafka-connect-1            5.7        695        768        383        383        0        0          0
qa-kafka                     94.5        160          -          0          0        0        0          0
```

터미널 A

```bash
K=$(docker ps -q --filter label=com.docker.compose.service=kafka); docker run --rm --no-healthcheck --name qa-kafka --network container:$K -e KAFKA_HEAP_OPTS=-Xmx256m --entrypoint /opt/kafka/bin/kafka-producer-perf-test.sh $(docker inspect -f '{{.Config.Image}}' $K) --bootstrap-server localhost:9092 --topic qa.kafka-load --num-records 300 --record-size 1000000 --throughput 5 2>&1 | tee ~/qa-log/07_kafka_2.txt
```

```text
300 records sent, 5.014877 records/sec (4.78 MB/sec), 16.78 ms avg latency, 288.00 ms max latency, 14 ms 50th, 31 ms 95th, 54 ms 99th, 288 ms 99.9th.
```

- 정상: 마지막 줄이 `300 records sent`, `p4-kafka-1` 의 `OOM_KILL`, `RESTART` 가 0, `SWAP_START` = `SWAP_MAX`
- `--num-records 300` 보낼 메시지 수 / `--record-size` 메시지 1개의 크기 (byte) / `--throughput 5` 1초에 보낼 수

**정리** — 시험용 topic 을 지우고 `--list` 로 사라졌는지 확인합니다.

```bash
K=$(docker ps -q --filter label=com.docker.compose.service=kafka); docker run --rm --no-healthcheck --network container:$K -e KAFKA_HEAP_OPTS=-Xmx256m --entrypoint /opt/kafka/bin/kafka-topics.sh $(docker inspect -f '{{.Config.Image}}' $K) --bootstrap-server localhost:9092 --delete --topic qa.kafka-load
```

```bash
K=$(docker ps -q --filter label=com.docker.compose.service=kafka); docker run --rm --no-healthcheck --network container:$K -e KAFKA_HEAP_OPTS=-Xmx256m --entrypoint /opt/kafka/bin/kafka-topics.sh $(docker inspect -f '{{.Config.Image}}' $K) --bootstrap-server localhost:9092 --list
```

## 6-4. 테스트 3 — CPU limit

테스트 1 의 CPU 최대 사용량보다 높게 limit 을 정하고 같은 부하를 줍니다.

| container | 테스트 1 의 CPU 최대 | 정한 limit |
|---|---|---|
| frontend | 4.0 % | 0.25 CPU |
| be-content | 21.0 % | 0.5 CPU |
| be-search | 31.5 % | 0.5 CPU |
| be-user | 20.0 % | 0.5 CPU |

**test 서버 (kevin)**

```bash
docker update --cpus 0.5 p4-be-content-1 p4-be-search-1 p4-be-user-1 && docker update --cpus 0.25 p4-frontend-1
```

```bash
docker inspect -f '{{.Name}} {{.HostConfig.NanoCpus}}' p4-be-content-1 p4-be-search-1 p4-be-user-1 p4-frontend-1 | tee ~/qa-log/08_cpu_limit.txt
```

```text
/p4-be-content-1 500000000
/p4-be-search-1 500000000
/p4-be-user-1 500000000
/p4-frontend-1 250000000
```

- `docker update` 는 container 를 다시 시작하지 않지만, 지금 실행 중인 container 만 바꿉니다. 다시 만들거나 수를 늘리면 설정을 다시 확인합니다.

테스트 1 과 같은 방법으로 2회 측정합니다 (터미널 B 사용량 기록 → 터미널 A 부하).

```bash
bash ~/usage.sh 90 | tee ~/qa-log/10_usage_cpu_2.txt
```

```bash
docker run --rm -i --name qa-k6 grafana/k6:2.4.0 run - < ~/load.js 2>&1 | tee ~/qa-log/10_k6_cpu_2.txt
```

```text
      { name:options }.............: avg=5.16ms  min=1.26ms med=4.37ms  max=74.69ms  p(90)=8.06ms  p(95)=9.73ms
      { name:popular }.............: avg=12.84ms min=1.34ms med=9.34ms  max=50.46ms  p(90)=28.5ms  p(95)=34.02ms
      { name:search }..............: avg=19.81ms min=3.14ms med=17.53ms max=170.94ms p(90)=29.71ms p(95)=35.45ms
    http_req_failed................: 0.00%  0 out of 3267
```

- `THROTTLED` 가 0 보다 크면 limit 에 걸린 순간이 있었다는 뜻입니다. 응답 시간이 기준 안이면 통과입니다.
- `CPU_MAX%` 는 약 2초 평균이고 limit 은 0.1초마다 적용되므로, 최대가 limit 보다 낮아도 throttling 이 생깁니다.

다음 테스트에 영향을 주지 않도록 limit 을 풉니다.

```bash
docker update --cpus 4 p4-be-content-1 p4-be-search-1 p4-be-user-1 p4-frontend-1
```

**Docker Swarm manager (kevin)** — 같은 limit 을 service 마다 설정합니다. Docker Swarm 에서는 `docker update` 가 아니라 `docker service update` 를 씁니다. 먼저 원래 값을 기록합니다 (`NanoCPUs` 가 없으면 limit 없음).

```bash
docker service inspect -f '{{.Spec.Name}} {{json .Spec.TaskTemplate.Resources.Limits}}' app_be-content app_be-search app_be-user app_front | tee ~/limit_before.txt
```

container 가 하나씩 새로 만들어지므로 `converged` 가 나온 뒤 다음 줄을 실행합니다.

```bash
docker service update --limit-cpu 0.5 app_be-content
```

```bash
docker service update --limit-cpu 0.5 app_be-search
```

```bash
docker service update --limit-cpu 0.5 app_be-user
```

```bash
docker service update --limit-cpu 0.25 app_front
```

```bash
docker service ls --filter name=app_
```

- 정상: 위 `docker service inspect` 를 다시 실행해 `NanoCPUs` 가 500000000 세 줄, 250000000 한 줄. `docker service ls` 가 모두 `2/2`
- `app_be-content` = stack `app` 의 service `be-content`
- limit 은 테스트 5 가 끝날 때까지 유지합니다. 새로 생기는 container 에도 같은 limit 이 설정됩니다.

**Docker Swarm 에서 같은 limit 으로 측정** — Swarm 의 HAProxy 는 IP 하나가 10초에 300회를 넘으면 429 로 거절하므로 8 VUs 로 낮춘 `load_swarm.js` 를 씁니다 (10초에 최대 240회). container 는 service 마다 2개라 CPU 사용률은 test 서버보다 낮게 나오는 것이 정상입니다.

**Swarm worker1 ~ 4 모두 (kevin)** — container 가 새로 만들어지면 서버가 바뀔 수 있어 네 대 모두 기록합니다.

```bash
bash ~/usage.sh 150 | tee ~/s1_usage.txt
```

**test 서버 (kevin)**

```bash
docker run --rm -i --name qa-k6 -u "$(id -u):$(id -g)" -v ~/qa-out:/out grafana/k6:2.4.0 run --out csv=/out/s1_k6.csv - < ~/load_swarm.js 2>&1 | tee ~/qa-out/s1_k6.txt
```

- `-u "$(id -u):$(id -g)"`: 저장한 파일의 소유자가 내 계정이 됨
- `--out csv=/out/s1_k6.csv`: 요청마다의 시각과 응답 시간을 csv 로 저장 (끝난 뒤에는 만들 수 없음)
- 2분 넘게 지난 뒤 `s2_` 이름으로 한 번 더 측정합니다 (같은 이름이면 1회 기록이 지워짐).

## 6-5. 테스트 4 — scale out (손으로, test 서버)

`be-content` 가 보내는 속도를 제한해 일부러 느리게 만들고, 200 ms 를 넘는 지점에서 container 를 1개 → 2개로 늘립니다. Docker 에는 bandwidth 를 제한하는 옵션이 없어서 Linux 의 `tc` 를 씁니다.

**bandwidth limit 설정** — 300 kbit/s 부터 시작해 200 ms 를 넘지 않으면 200, 100 kbit/s 로 낮춥니다.

```bash
RATE=300kbit; for c in $(docker ps -q --filter label=com.docker.compose.service=be-content); do p=$(docker inspect -f '{{.State.Pid}}' $c); d=$(sudo nsenter -t $p -n ip -br -4 addr | awk '/ 10\.200\.1\./{sub(/@.*/,"",$1); print $1}'); sudo nsenter -t $p -n tc qdisc replace dev $d root tbf rate $RATE burst 10kb latency 400ms; sudo nsenter -t $p -n tc qdisc show dev $d; done
```

```text
qdisc tbf 8001: root refcnt 5 rate 300Kbit burst 10Kb lat 400ms
```

- `nsenter -t $p -n`: container process 의 네트워크 공간에서 명령 실행 (namespace enter)
- `ip -br -4 addr | awk ...`: 10.200.1.x 주소를 가진 네트워크 장치의 이름 찾기
- `tc qdisc replace … tbf rate`: 정한 속도 이상으로 보내지 않는 규칙 (traffic control, Token Bucket Filter)

```bash
docker run --rm -i --name qa-k6 grafana/k6:2.4.0 run - < ~/load.js 2>&1 | tee ~/qa-log/13_k6_bw200.txt
```

```text
      { name:popular }.............: avg=667.8ms  min=1.55ms med=748.97ms max=1.49s   p(90)=787.59ms p(95)=1.34s
```

- 200 kbit/s 에서 인기 작품의 p(95) 가 1.34초. 검색과 회원가입 선택지는 그대로 빨라, 제한한 `be-content` 만 느려진 것입니다.
- 이때도 `be-content` 의 CPU 최대는 20.2 % 였습니다. 늘리는 기준을 CPU 로만 정하면 이 상황을 찾지 못합니다.

**2개로 늘리고 같은 제한 설정** — 새 container 에도 같은 제한을 설정해야 조건이 같습니다.

```bash
cd ~/p4-compose && docker compose up -d --no-deps --no-recreate --scale be-content=2 be-content
```

```bash
RATE=200kbit; for c in $(docker ps -q --filter label=com.docker.compose.service=be-content); do p=$(docker inspect -f '{{.State.Pid}}' $c); d=$(sudo nsenter -t $p -n ip -br -4 addr | awk '/ 10\.200\.1\./{sub(/@.*/,"",$1); print $1}'); sudo nsenter -t $p -n tc qdisc replace dev $d root tbf rate $RATE burst 10kb latency 400ms; sudo nsenter -t $p -n tc qdisc show dev $d; done
```

```text
qdisc tbf 8002: root refcnt 5 rate 200Kbit burst 10Kb lat 400ms
qdisc tbf 8001: root refcnt 5 rate 200Kbit burst 10Kb lat 400ms
```

container 가 2개이므로 두 줄이 나와야 합니다. 앞 측정이 끝나고 2분 넘게 지난 뒤 다시 측정합니다.

```bash
docker run --rm -i --name qa-k6 grafana/k6:2.4.0 run - < ~/load.js 2>&1 | tee ~/qa-log/14_k6_scale2.txt
```

```text
      { name:popular }.............: avg=11.45ms min=1.37ms med=8.3ms   max=80.56ms p(90)=25.58ms p(95)=38.01ms
```

- 같은 제한에서 38.01 ms 로 내려왔습니다. 요청을 2개가 나누어 처리하고, 합한 bandwidth 도 400 kbit/s 로 늘었기 때문입니다.
- 200 kbit/s 는 일부러 만든 조건이라 실제 서비스의 확장 기준으로 쓰지 않습니다.

**원래대로 복구** — 1개로 줄이고, bandwidth limit 을 풀고, CPU limit 을 시작 전 값 (0.25) 으로 되돌립니다.

```bash
cd ~/p4-compose && docker compose up -d --no-deps --no-recreate --scale be-content=1 be-content
```

```bash
for c in $(docker ps -q --filter label=com.docker.compose.service=be-content); do p=$(docker inspect -f '{{.State.Pid}}' $c); d=$(sudo nsenter -t $p -n ip -br -4 addr | awk '/ 10\.200\.1\./{sub(/@.*/,"",$1); print $1}'); sudo nsenter -t $p -n tc qdisc del dev $d root; sudo nsenter -t $p -n tc qdisc show dev $d; done
```

```text
qdisc noqueue 0: root refcnt 2
```

```bash
docker update --cpus 0.25 p4-be-content-1
```

```bash
docker ps --format '{{.Names}} {{.Status}}' | tee ~/qa-log/15_after.txt
```

`noqueue` 가 나오면 제한이 풀린 상태입니다. 모든 container 가 `Up` 인지 확인합니다.

## 6-6. 테스트 5 — auto scaling (Docker Swarm)

`autoscale.sh` (이 프로젝트에서 만든 script, Docker Swarm 의 기능이 아님) 가 응답 시간을 보고 `be-content` 를 2개 ↔ 3개로 조절하는지 봅니다. manager 에서 5초마다 인기 작품을 5번 요청해 중앙값을 구하고, 1초 요청 수는 Prometheus 에서 읽습니다. 개수를 바꾸는 명령은 `docker service scale` 입니다.

| 동작 | 조건 | 값의 근거 |
|---|---|---|
| scale out | 응답 시간 200 ms 초과가 연속 3번 | 200 ms = 합격 기준. 3번 = 한 번 느린 것으로 늘리지 않으려고 |
| scale in | 200 ms 이하이고 1초 요청이 5회 미만인 상태가 연속 6번 | 5회 = 부하 중 약 16회와 평소 사이. 요청 수도 보는 이유: 3개라서 빠른 것인데 응답 시간만 보고 줄이면 다시 느려짐 |
| 기다림 (cooldown) | container 수를 바꾼 뒤 60초 | 늘리고 줄이기를 바로 반복하지 않으려고 |
| 범위 | 2 ~ 3개 | 2개 = 배포 파일의 값 |
| 바꾸지 않음 | 응답이 HTTP 200 이 아닐 때 | 장애는 container 수로 해결되지 않음 |

느려지는 상황은 `be-content` container 마다 보내는 속도를 130 kbit/s 로 제한해 만듭니다 (`bw.sh`). 부하는 16 VUs, 5분, 인기 작품만 요청합니다 (`scale.js`).

- ※ 확인: 130 kbit/s 는 측정값이 아니라 예상값입니다. 요청 1회 약 2.8 KB × 16 VUs × 1초 1회 ≈ 355 kbit/s 가 필요하므로, 2개 (260 kbit/s) 는 모자라고 3개 (390 kbit/s) 는 충분하다고 봤습니다.

**시작 전 확인 — Swarm manager (kevin)**

```bash
curl -s -m 5 http://192.168.0.219:9090/-/ready
```

```bash
docker service ps app_be-content app_be-search app_be-user app_front --filter desired-state=running --format '{{.Name}} {{.Node}}'
```

```bash
docker service ls --filter name=app_
```

- 정상: Prometheus 가 `Ready`, `be-content` 가 `2/2`. container 는 worker1 ~ 4 어디에나 생길 수 있으므로 `docker service ps` 로 서버를 확인합니다.

**script 복사 — 개인 PC, 저장소 `workbook` 폴더**

```bash
scp scripts/autoscale.sh kevin@192.168.0.210:~/
```

```bash
scp scripts/load_swarm.js scripts/scale.js kevin@192.168.0.217:~/
```

```bash
for h in 211 212 213 219; do scp scripts/usage.sh scripts/bw.sh kevin@192.168.0.$h:~/; done
```

**출력만 해 보기 — Swarm manager** — `RUN=1` 이 없으면 값만 출력하고 container 수는 바꾸지 않습니다. 1분 동안 요청 수에 숫자가 나오는지, 평소 값이 5보다 작은지 보고 `Ctrl + C` 로 멈춥니다.

```bash
bash ~/autoscale.sh
```

**bandwidth limit — Swarm worker1 ~ 4 모두 (kevin)** — 새 container 가 어느 worker 에 생길지 모르므로 네 대 모두 실행합니다. `bw.sh` 는 2초마다 새로 생긴 `be-content` 를 찾아 같은 값을 설정하고, `Ctrl + C` 를 누르면 모두 풉니다.

```bash
sudo bash ~/bw.sh 130kbit
```

`be-content` 가 있는 서버에 `rate 130Kbit` 가 나오면 정상입니다.

**script 시작 — Swarm manager**

```bash
RUN=1 bash ~/autoscale.sh | tee ~/autoscale_1217.txt
```

**부하 — test 서버 (바로 이어서)**

```bash
docker run --rm -i --name qa-k6 -u "$(id -u):$(id -g)" -v ~/qa-out:/out grafana/k6:2.4.0 run --out csv=/out/k6_autoscale.csv - < ~/scale.js 2>&1 | tee ~/qa-out/k6_autoscale.txt
```

manager 출력 (필요한 줄만)

```text
08:05:57 container=2 응답=378ms 요청=2/s 느림=3 한가함=0
08:05:57 >>> scale out: 2 -> 3 (응답 378ms)
08:06:10 container=3 응답=81ms 요청=6/s 느림=0 한가함=0
08:11:44 container=3 응답=3ms 요청=1/s 느림=0 한가함=6
08:11:44 >>> scale in: 3 -> 2 (요청 1/s)
```

k6 출력 (분마다 p(95))

```text
      { minute:1 }.................: avg=223.02ms min=3.52ms med=16.14ms max=1.63s    p(90)=696.79ms p(95)=846.32ms
      { minute:5 }.................: avg=8.4ms    min=2.64ms med=6.48ms  max=100.29ms p(90)=13.78ms  p(95)=16.77ms
    http_req_failed................: 0.00%  0 out of 4591
```

- 정상: `>>> scale out: 2 -> 3` 과 `>>> scale in: 3 -> 2` 가 사람의 명령 없이 나옴. 1분째 p(95) 가 200 ms 를 넘고 5분째는 200 ms 미만. `http_req_failed` 1 % 미만
- 다시 측정할 때는 `be-content` 가 2개로 돌아온 것을 확인하고 2분 넘게 지난 뒤, 파일 이름을 `autoscale_1217_2.txt`, `k6_autoscale_2.txt` 처럼 바꿉니다.

**정리** — `Ctrl + C` 로 test 서버, manager, worker 네 대 순서로 멈춥니다. `be-content` 가 있던 worker 에서 `noqueue` 가 나오면 bandwidth limit 이 풀린 것입니다. `be-content` 가 3개로 남아 있으면 2개로 되돌리고, CPU limit 을 풉니다 (원래 값이 없었으므로 0).

```bash
docker service scale app_be-content=2
```

```bash
docker service update --limit-cpu 0 app_be-content
```

```bash
docker service update --limit-cpu 0 app_be-search
```

```bash
docker service update --limit-cpu 0 app_be-user
```

```bash
docker service update --limit-cpu 0 app_front
```

현재 (2026-12-17): 측정 뒤 서버 설정은 원래대로 되돌렸습니다. Docker Swarm 의 CPU limit 은 풀려 있고 `autoscale.sh` 는 실행 중이 아닙니다.

출처: [k6 thresholds](https://grafana.com/docs/k6/latest/using-k6/thresholds/), [k6 smoke testing](https://grafana.com/docs/k6/latest/testing-guides/test-types/smoke-testing/), [Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/), [tc-tbf](https://man7.org/linux/man-pages/man8/tc-tbf.8.html), [docker service update](https://docs.docker.com/reference/cli/docker/service/update/), [docker service scale](https://docs.docker.com/reference/cli/docker/service/scale/), [docker-swarm-autoscaler (구조 참고, 코드는 새로 작성)](https://github.com/jcwimer/docker-swarm-autoscaler)
