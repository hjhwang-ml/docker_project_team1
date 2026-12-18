// 백엔드 호출 모음. 경로는 모두 /api/v1 — Nginx가 경로별로 be-content / be-search / be-user에 나눠 보낸다.
// 로그인 토큰은 HttpOnly 쿠키라 JS에서 다루지 않는다(같은 주소라 fetch가 쿠키를 자동으로 보낸다).

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : '요청을 처리하지 못했습니다');
    this.status = status;
  }
}

async function call(method, path, body) {
  const opt = { method, headers: { Accept: 'application/json' } };
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(`/api/v1${path}`, opt);
  } catch {
    throw new ApiError(0, '서버에 연결할 수 없습니다');
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    // FastAPI 검증 오류(422)는 detail이 배열이다 → 첫 메시지만 보여 준다
    const d = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
    throw new ApiError(res.status, d);
  }
  return data;
}

const enc = encodeURIComponent;
const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString();

export const api = {
  // be-content
  regionStats: () => call('GET', '/regions/stats'),
  popular: (limit = 12) => call('GET', `/contents/popular?${qs({ limit })}`),
  content: (id) => call('GET', `/contents/${enc(id)}`),
  contentLocations: (id, sort = 'episode') => call('GET', `/contents/${enc(id)}/locations?${qs({ sort })}`),
  location: (id) => call('GET', `/locations/${enc(id)}`),
  nearby: (id, radius_m = 5000) => call('GET', `/locations/${enc(id)}/nearby?${qs({ radius_m })}`),
  locationsByRegion: (region) => call('GET', `/locations?${qs({ region })}`),
  locationsInBox: (bbox) => call('GET', `/locations?${qs({ bbox: bbox.join(',') })}`),
  // be-search
  suggest: (q) => call('GET', `/search/suggest?${qs({ q })}`),
  search: (q, kind = 'all', page = 1) => call('GET', `/search?${qs({ q, kind, page })}`),
  // be-user
  signupOptions: () => call('GET', '/auth/options'),
  signup: (email, password, nickname, genre_ids, ott_ids) =>
    call('POST', '/auth/signup', { email, password, nickname, genre_ids, ott_ids }),
  login: (email, password) => call('POST', '/auth/login', { email, password }),
  logout: () => call('POST', '/auth/logout'),
  me: () => call('GET', '/me'),
  favorites: () => call('GET', '/me/favorites'),
  addFavorite: (id) => call('PUT', `/me/favorites/${enc(id)}`),
  removeFavorite: (id) => call('DELETE', `/me/favorites/${enc(id)}`),
  recommendations: () => call('GET', '/me/recommendations'),
  visit: (id, lat, lng) => call('POST', `/me/visits/${enc(id)}`, { lat, lng }),
  visits: () => call('GET', '/me/visits'),
};
