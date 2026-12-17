import http from 'k6/http';
import exec from 'k6/execution';
import { check, sleep } from 'k6';
const BASE = __ENV.BASE || 'http://192.168.0.217';
const WORDS = [
  '서울', '부산', '강릉', '제주', '인천', '경주', '전주', '춘천', '수원', '여수', '속초', '포항',
  '대구', '대전', '광주', '울산', '남산', '한강', '카페', '공원', '시장', '해변', '사랑', '도깨비',
];
export const options = {
  stages: [
    { duration: '10s', target: 16 },
    { duration: '1m', target: 16 },
    { duration: '10s', target: 0 },
  ],
  thresholds: {
    'http_req_duration{name:popular}': ['p(95)<200'],
    'http_req_duration{name:search}': ['p(95)<200'],
    'http_req_duration{name:options}': ['p(95)<200'],
    http_req_failed: ['rate<0.01'],
  },
};
function get(name, path) {
  const r = http.get(`${BASE}${path}`, { tags: { name } });
  check(r, { 'status 200': (x) => x.status === 200 });
}
export default function () {
  // 검색 결과는 2분 동안 cache 에 남으므로, 검색어와 page 를 매번 바꿔 Elasticsearch 까지 요청을 보냄
  const i = exec.scenario.iterationInTest;
  const q = encodeURIComponent(WORDS[i % WORDS.length]);
  const page = (Math.floor(i / WORDS.length) % 50) + 1;
  get('popular', '/api/v1/contents/popular');
  get('search', `/api/v1/search?q=${q}&page=${page}`);
  get('options', '/api/v1/auth/options');
  sleep(1);
}
