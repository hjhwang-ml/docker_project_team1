// scale.js — auto scaling 시연용 부하 (k6)
// 인기 작품 (be-content) 만 요청한다. 동시 사용자 (VU) 16명이 1초에 한 번씩, 기본 5분.
// HAProxy 는 IP 하나가 10초에 300회를 넘으면 429 로 거절하므로 1초에 16회로 유지한다.
//
// 실행 (test 서버 192.168.0.217, kevin). 결과는 ~/qa-out 에 남는다
//   docker run --rm -i --name qa-k6 -u "$(id -u):$(id -g)" -v ~/qa-out:/out grafana/k6:2.4.0 run --out csv=/out/k6_autoscale.csv - < ~/scale.js
//
// 값 바꾸기: 파일은 고치지 않고 run 뒤에 -e 이름=값 을 붙인다
//   부하 시간 1분:  ... grafana/k6:2.4.0 run -e MINUTES=1 --out csv=/out/k6_autoscale.csv - < ~/scale.js
//   다른 주소:      ... run -e URL=https://192.168.0.210/api/v1/contents/popular ...
//   1분으로 줄이면 분마다 나오는 p(95) 가 하나뿐이라, 늘리기 전과 후가 한 숫자에 섞인다.
//   그때는 autoscale.sh 출력의 「응답=○○ms」 로 전과 후를 본다.
import http from 'k6/http';
import exec from 'k6/execution';
import { check, sleep } from 'k6';

const URL = __ENV.URL || 'https://192.168.0.210/api/v1/contents/popular'; // 요청할 주소 (Swarm manager 의 HAProxy)
const MINUTES = Number(__ENV.MINUTES || 5);                               // 부하 시간 (분)

// 합격 기준: 실패한 요청 1 % 미만
const thresholds = { http_req_failed: ['rate<0.01'] };
// 분마다 p(95) 를 출력하기 위한 줄. 항상 통과하는 조건이라 판정은 출력을 보고 직접 한다
for (let m = 1; m <= MINUTES; m++) thresholds[`http_req_duration{minute:${m}}`] = ['p(95)>=0'];

export const options = {
  insecureSkipTLSVerify: true, // 팀 인증서는 사설 CA 라 검사를 건너뜀
  scenarios: { popular: { executor: 'constant-vus', vus: 16, duration: `${MINUTES}m` } }, // 16명을 MINUTES 분 동안 유지
  thresholds,
};

export default function () {
  // 지금이 부하 시작 몇 분째인지 (1, 2, ...) 를 요청에 붙여, 분마다 p(95) 를 따로 셈
  const minute = String(Math.min(MINUTES, Math.floor((Date.now() - exec.scenario.startTime) / 60000) + 1));
  check(http.get(URL, { tags: { minute } }), { 'status 200': (r) => r.status === 200 }); // 200 이 아니면 실패로 셈
  sleep(1); // 한 사람이 1초에 한 번 요청
}
