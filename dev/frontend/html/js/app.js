// SceneSpot 화면 (예상 UI 시안 ui1~ui3 기준). 빌드 도구 없이 바로 서빙하는 바닐라 JS(ES 모듈).
// 근거: 프론트는 Nginx 정적 서빙이라 Node 빌드 단계가 없으면 이미지·파이프라인이 단순해진다.
import { api, ApiError } from './api.js?v=0.3.5';
import { createSpotMap, distanceM, kakaoKey, kakaoRouteUrl, showRoadview } from './map.js?v=0.3.5';

// ---- 작은 도구들 ---------------------------------------------------------
// API 값은 전부 이스케이프해서 넣는다(XSS 방지). raw()로 감싼 것만 HTML로 들어간다.
class Raw { constructor(s) { this.s = s; } }
const raw = (s) => new Raw(s);
const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v) => (v instanceof Raw ? v.s : Array.isArray(v) ? v.map(fmt).join('') : v == null || v === false ? '' : esc(String(v)));
const html = (strings, ...vals) => raw(strings.reduce((o, s, i) => o + s + (i < vals.length ? fmt(vals[i]) : ''), ''));
const safeUrl = (u) => (/^https?:\/\//i.test(u || '') ? u : '#');   // javascript: 같은 주소 차단
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const view = $('#view');
const put = (el, tpl) => { el.innerHTML = tpl.s; };
const render = (tpl) => put(view, tpl);
const enc = encodeURIComponent;

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 2600);
}

const state = { user: null, favs: new Set() };

async function refreshUser() {
  try {
    state.user = await api.me();
    state.favs = new Set((await api.favorites()).map((f) => f.id));
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 401)) console.warn(e);
    state.user = null;
    state.favs = new Set();
  }
  put($('#nav-auth'), state.user
    ? html`<a href="/me" data-link class="pill">${state.user.nickname}님</a>`
    : html`<a href="/login" data-link class="pill">로그인</a>`);
}

// 작품 종류: 우리 DB는 movie·drama·show 3가지 (tv 는 예전 샘플 데이터용으로 남겨 둠)
const typeLabel = (t) => ({ movie: '영화', drama: '드라마', show: '예능', tv: '드라마' }[t] || t || '');
const year = (d) => (d ? String(d).slice(0, 4) : '');
const epText = (eps) => (eps && eps.length ? `${eps.join('·')}회` : '');
const fmtDist = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)}km` : `${Math.round(m)}m`);
const reasonLabel = (r) => ({ similar_users: '취향 비슷한 사람들이 찜', same_genre: '좋아하는 장르', popular: '인기' }[r] || '');

function poster(url, title, cls = 'poster') {
  return url
    ? html`<img class="${cls}" src="${url}" alt="${title} 포스터" loading="lazy">`
    : html`<div class="${cls} ph" aria-hidden="true">포스터</div>`;
}

function errorBox(e) {
  return html`<div class="error"><strong>불러오지 못했습니다.</strong> ${e.message}
    <a href="${location.pathname + location.search}">다시 시도</a></div>`;
}

const contentCard = (c) => html`
  <a class="card" href="/contents/${enc(c.id)}" data-link>
    ${poster(c.poster_url, c.title)}
    <strong>${c.title}</strong>
    <small>${c.location_count != null ? `촬영지 ${c.location_count}곳` : typeLabel(c.type)}</small>
  </a>`;

const locRow = (l, right = '') => html`
  <li><a class="row" href="/map?loc=${enc(l.id)}" data-link>
    <span class="row-main"><strong>${l.name}</strong><small>${[l.category, l.sigungu || l.region].filter(Boolean).join(' · ')}</small></span>
    ${right}
  </a></li>`;

// ---- 검색창 + 자동완성 (상단 바·홈 공용) ----------------------------------
function attachSearch(form) {
  const input = $('input', form);
  const box = $('.suggest', form);
  let timer, seq = 0;
  const hide = () => { box.hidden = true; box.innerHTML = ''; };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) return hide();
    // 입력 멈춘 뒤 200ms 후에 호출(디바운스) — 글자마다 요청하면 be-search에 부하가 몰린다
    timer = setTimeout(async () => {
      const my = ++seq;
      try {
        const r = await api.suggest(q);
        if (my !== seq) return;   // 늦게 도착한 이전 응답은 버린다
        const items = [
          ...r.contents.map((c) => html`<li role="option"><a href="/contents/${enc(c.id)}" data-link>
              <span class="tag tag-accent">작품</span><b>${c.title}</b><em>${typeLabel(c.type)}</em></a></li>`),
          ...r.locations.map((l) => html`<li role="option"><a href="/map?loc=${enc(l.id)}" data-link>
              <span class="tag">장소</span><b>${l.name}</b><em>${l.region || ''}</em></a></li>`),
        ];
        put(box, items.length ? html`${items}` : html`<li class="none">추천 검색어가 없습니다</li>`);
        box.hidden = false;
      } catch { hide(); }
    }, 200);
  });
  input.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const q = input.value.trim();
    if (q) { hide(); go(`/search?q=${enc(q)}`); }
  });
  document.addEventListener('click', (e) => { if (!form.contains(e.target)) hide(); });
  return { input, hide };
}
const topSearch = attachSearch($('.search-top'));

// ---- 홈 (ui1) -------------------------------------------------------------
async function homeView() {
  render(html`
    <section class="hero">
      <div class="hero-left">
        <h1>드라마 속 그 장소</h1>
        <p>작품 이름이나 장소로 찾아보세요</p>
        <form class="search search-hero" role="search" autocomplete="off">
          <input type="search" placeholder="예) 이태원 클라쓰, 녹사평 육교" aria-label="검색어">
          <button class="btn-dark" type="submit">검색</button>
          <ul class="suggest" role="listbox" hidden></ul>
        </form>
      </div>
      <div class="hero-right">
        <h2>지역별 촬영지</h2>
        <div id="regions" class="region-grid">불러오는 중…</div>
      </div>
    </section>
    <section id="reco-sec" hidden>
      <div class="sec-head"><h2>추천 촬영지</h2></div>
      <ul id="reco" class="rows"></ul>
    </section>
    <section>
      <div class="sec-head"><h2>인기 작품</h2><a href="/contents" data-link class="more">전체 보기 ›</a></div>
      <div id="popular" class="poster-row">불러오는 중…</div>
    </section>`);
  attachSearch($('.search-hero')).input.focus();

  const tasks = [
    api.regionStats().then((rs) => {
      // 시안처럼 상위 5개 지역 + '그 외' 합계로 보여 준다(칩이 너무 많아지지 않게)
      const top = rs.slice(0, 5);
      const rest = rs.slice(5).reduce((n, r) => n + r.location_count, 0);
      put($('#regions'), rs.length ? html`
        ${top.map((r, i) => html`<a class="chip ${i === 0 ? 'on' : ''}" href="/map?region=${enc(r.region)}" data-link>
            ${r.region} ${r.location_count.toLocaleString()}</a>`)}
        ${rest ? html`<a class="chip" href="/map" data-link>그 외 ${rest.toLocaleString()}</a>` : ''}`
        : html`<p class="muted">아직 촬영지 데이터가 없습니다</p>`);
    }).catch((e) => put($('#regions'), errorBox(e))),
    api.popular(6).then((cs) => {
      put($('#popular'), cs.length ? html`${cs.map(contentCard)}` : html`<p class="muted">작품 데이터가 없습니다</p>`);
    }).catch((e) => put($('#popular'), errorBox(e))),
  ];
  // 추천은 로그인 사용자에게만 보여 준다(비로그인은 추천 없이 이용 가능하도록 정함)
  if (state.user) {
    tasks.push(api.recommendations().then((rs) => {
      if (!rs.length) return;
      put($('#reco'), html`${rs.slice(0, 4).map((l) => locRow(l, html`<em class="tag tag-accent">${reasonLabel(l.reason)}</em>`))}`);
      $('#reco-sec').hidden = false;
    }).catch(() => {}));
  }
  await Promise.all(tasks);
}

async function allContentsView() {
  render(html`<div class="sec-head"><h1>인기 작품</h1></div><div id="all" class="grid">불러오는 중…</div>`);
  put($('#all'), html`${(await api.popular(50)).map(contentCard)}`);
}

// ---- 검색 결과 ------------------------------------------------------------
async function searchView(params) {
  const q = params.get('q') || '';
  topSearch.input.value = q;
  if (!q) return render(html`<p>검색어를 입력하세요.</p>`);
  render(html`<h1 class="page-title">“${q}” 검색 결과</h1><div id="results">검색 중…</div>`);
  try {
    const r = await api.search(q);
    put($('#results'), html`
      <section><div class="sec-head"><h2>작품 <small>${r.contents.total}</small></h2></div>
        ${r.contents.items.length ? html`<div class="grid">${r.contents.items.map(contentCard)}</div>` : html`<p class="muted">일치하는 작품이 없습니다</p>`}
      </section>
      <section><div class="sec-head"><h2>장소 <small>${r.locations.total}</small></h2></div>
        ${r.locations.items.length ? html`<ul class="rows">${r.locations.items.map((l) => locRow(l, html`<em class="muted">${l.title || ''}</em>`))}</ul>`
                                   : html`<p class="muted">일치하는 장소가 없습니다</p>`}
      </section>`);
  } catch (e) { put($('#results'), errorBox(e)); }
}

// ---- 작품 상세 (ui2) ------------------------------------------------------
const REGION_COLORS = ['#18191C', '#B43C14', '#DE8A68', '#C9C5BC', '#7A7770', '#E9C9BB'];

function regionBar(locs) {
  const counts = {};
  locs.forEach((l) => { counts[l.region] = (counts[l.region] || 0) + 1; });
  const list = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  // 색이 6개를 넘으면 구분이 안 되므로 5개 + 그 외로 묶는다
  const shown = list.slice(0, 5);
  const etc = list.slice(5).reduce((n, [, c]) => n + c, 0);
  if (etc) shown.push(['그 외', etc]);
  const total = locs.length || 1;
  return html`
    <div class="dist-bar">${shown.map(([, c], i) => html`<span style="width:${(c / total) * 100}%;background:${REGION_COLORS[i]}"></span>`)}</div>
    <ul class="dist-legend">${shown.map(([r, c], i) => html`<li><i style="background:${REGION_COLORS[i]}"></i>${r} ${c}</li>`)}</ul>`;
}

async function contentView(id) {
  render(html`<p>불러오는 중…</p>`);
  let c, locs;
  try {
    [c, locs] = await Promise.all([api.content(id), api.contentLocations(id, 'episode')]);
  } catch (e) {
    return render(e.status === 404 ? html`<h1>작품을 찾을 수 없습니다</h1>` : errorBox(e));
  }
  document.title = `${c.title} — SceneSpot`;
  topSearch.input.value = c.title;
  const ott = c.ott_providers[0];
  render(html`
    <div class="detail">
      <section class="detail-left">
        <div class="content-head">
          ${poster(c.poster_url, c.title, 'poster-lg')}
          <div class="content-info">
            <h1>${c.title}</h1>
            <p class="muted">${typeLabel(c.type)} · ${year(c.release_date)}</p>
            ${c.cast.length ? html`<p class="cast"><b>출연</b> ${c.cast.slice(0, 5).map((a) => a.name).join(' · ')}</p>` : ''}
            <div class="overview">
              ${c.genres.length ? html`<p class="genres">${c.genres.map((g) => html`<span class="tag">${g}</span>`)}</p>` : ''}
              <p>${c.overview || '줄거리 정보가 없습니다.'}</p>
            </div>
            ${c.ott_providers.length ? html`
              <h3>볼 수 있는 곳</h3>
              <p class="ott">${c.ott_providers.map((o) => html`<a class="chip on" href="${safeUrl(o.url)}" target="_blank" rel="noopener noreferrer">${o.name.replace(/에서 찾기$/, '')}</a>`)}</p>` : ''}
            <div class="actions">
              ${ott ? html`<a class="btn-accent" href="${safeUrl(ott.url)}" target="_blank" rel="noopener noreferrer">${ott.name.replace(/에서 찾기$/, '')}에서 보기</a>` : ''}
              ${c.trailer_youtube_key ? html`<a class="btn-line" target="_blank" rel="noopener noreferrer"
                   href="https://www.youtube.com/watch?v=${enc(c.trailer_youtube_key)}">▶ 예고편</a>` : ''}
            </div>
            ${c.extras_available === false ? html`<p class="muted small">일부 정보(출연진·이미지)를 잠시 불러올 수 없습니다.</p>` : ''}
          </div>
        </div>
        ${locs.length ? html`<h3 class="dist-title">촬영지 ${locs.length}곳 지역 분포</h3>${regionBar(locs)}` : ''}
      </section>

      <section class="detail-right">
        <div class="sec-head">
          <h2>촬영지 ${locs.length}곳</h2>
          <div class="toggle" role="group" aria-label="정렬">
            <button type="button" class="on" data-sort="episode">${c.type === 'movie' ? '이름순' : '회차순'}</button>
            <button type="button" data-sort="region">지역순</button>
          </div>
        </div>
        <ul id="spot-list" class="spots"></ul>
        ${locs.length ? html`<a class="btn-dark wide" href="/map?content=${enc(c.id)}" data-link>지도에서 모두 보기 →</a>` : ''}
      </section>
    </div>`);

  const drawList = (list) => put($('#spot-list'), list.length ? html`${list.map((l) => html`
    <li><a class="spot" href="/map?content=${enc(c.id)}&loc=${enc(l.id)}" data-link>
      <span class="ep">${l.episodes.length ? `${l.episodes[0]}회` : '—'}</span>
      <span class="spot-name"><strong>${l.name}</strong><small>${[l.category, l.sigungu || l.region].filter(Boolean).join(' · ')}</small></span>
      <span class="spot-scene">${l.scene || ''}</span>
      <span class="spot-go">지도 ›</span>
    </a></li>`)}` : html`<li class="muted">등록된 촬영지가 없습니다</li>`);
  drawList(locs);

  $$('.toggle button').forEach((b) => {
    b.onclick = async () => {
      $$('.toggle button').forEach((x) => x.classList.toggle('on', x === b));
      try { drawList(await api.contentLocations(c.id, b.dataset.sort)); } catch (e) { toast(e.message); }
    };
  });
}

// ---- 지도 탐색 + 장소 상세 패널 (ui3) -------------------------------------
// 모드: ?content=작품ID (그 작품 촬영지) / ?region=서울 / 없음(지도 영역) ,  &loc=장소ID 는 선택
async function mapView(params) {
  let contentId = params.get('content');
  const region = params.get('region');
  let selectedId = params.get('loc');
  let contentTitle = '';
  let points = [];        // 지금 목록·마커에 있는 장소
  let siblings = [];      // 같은 작품의 촬영지(패널 아래 거리 표시용)
  let filter = '전체';
  let spotMap = null;

  render(html`
    <div class="explore">
      <div class="filters" id="filters"></div>
      <div class="explore-body">
        <aside class="explore-list">
          <h1 id="list-title">불러오는 중…</h1>
          <ul id="cards" class="cards"></ul>
        </aside>
        <div class="explore-map"><div id="map" class="map"></div></div>
        <aside class="panel" id="panel" hidden></aside>
      </div>
    </div>`);

  // 장소만 지정해 들어온 경우(검색·추천에서 클릭): 대표 작품을 찾아 작품 모드로 연다
  if (selectedId && !contentId) {
    try {
      const l = await api.location(selectedId);
      contentId = l.contents[0]?.id || null;
      if (!contentId) points = [l];
    } catch (e) { return render(e.status === 404 ? html`<h1>장소를 찾을 수 없습니다</h1>` : errorBox(e)); }
  }

  try {
    if (contentId) {
      const [c, locs] = await Promise.all([api.content(contentId), api.contentLocations(contentId, 'episode')]);
      contentTitle = c.title;
      topSearch.input.value = c.title;
      points = siblings = locs;
      $('#list-title').textContent = `‘${c.title}’ 촬영지 ${locs.length}곳`;
    } else if (region) {
      points = await api.locationsByRegion(region);
      $('#list-title').textContent = `${region} 촬영지 ${points.length}곳`;
    } else if (!points.length) {
      $('#list-title').textContent = '지도를 움직여 촬영지를 찾아보세요';
    }
  } catch (e) { return render(errorBox(e)); }

  const visible = () => (filter === '전체' ? points : points.filter((p) => p.category === filter));

  function drawFilters() {
    const cats = [...new Set(points.map((p) => p.category).filter(Boolean))];
    put($('#filters'), html`${['전체', ...cats].map((f) => html`<button type="button" class="chip ${f === filter ? 'on' : ''}" data-f="${f}">${f}</button>`)}`);
    $$('#filters button').forEach((b) => { b.onclick = () => { filter = b.dataset.f; drawFilters(); drawCards(); spotMap?.set(visible(), { fit: false }); }; });
  }

  function drawCards() {
    const list = visible();
    put($('#cards'), list.length ? html`${list.map((p) => html`
      <li><button type="button" class="pcard ${p.id === selectedId ? 'on' : ''}" data-id="${p.id}">
        ${p.image_url ? html`<img src="${p.image_url}" alt="" class="thumb">` : ''}
        <span class="pcard-body">
          <strong>${p.name}</strong>
          <small>${[p.category, epText(p.episodes)].filter(Boolean).join(' · ')}</small>
          ${p.scene ? html`<small>${p.scene}</small>` : p.top_title ? html`<small>${p.top_title}</small>` : ''}
          ${p.opening_hours ? html`<small>${p.opening_hours}</small>` : ''}
          <small class="muted">${p.address || ''}</small>
        </span>
      </button></li>`)}` : html`<li class="muted">표시할 촬영지가 없습니다</li>`);
    $$('#cards .pcard').forEach((b) => { b.onclick = () => pick(b.dataset.id); });
  }

  async function pick(id, { pan = true } = {}) {
    selectedId = id;
    history.replaceState(null, '', `/map?${new URLSearchParams({ ...(contentId ? { content: contentId } : region ? { region } : {}), loc: id })}`);
    $$('#cards .pcard').forEach((b) => b.classList.toggle('on', b.dataset.id === id));
    $(`#cards .pcard[data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    const p = points.find((x) => x.id === id);
    if (p) spotMap?.select(p, { pan });
    await drawPanel(id);
  }

  async function drawPanel(id) {
    const panel = $('#panel');
    panel.hidden = false;
    put(panel, html`<p class="muted">불러오는 중…</p>`);
    let l;
    try { l = await api.location(id); } catch (e) { return put(panel, errorBox(e)); }
    const main = l.contents.find((c) => c.id === contentId) || l.contents[0];
    const ott = main?.ott_providers?.[0];
    const fav = state.favs.has(l.id);
    // 같은 작품의 다른 촬영지: 작품 모드면 이미 받은 목록, 아니면 대표 작품 목록을 받아 거리순으로
    let others = siblings;
    if (main && main.id !== contentId) others = await api.contentLocations(main.id).catch(() => []);
    others = others.filter((o) => o.id !== l.id).map((o) => ({ ...o, d: distanceM(l, o) })).sort((a, b) => a.d - b.d).slice(0, 5);

    put(panel, html`
      <div id="roadview" class="roadview" ${kakaoKey() || l.image_url ? '' : 'hidden'}>${l.image_url ? html`<img src="${l.image_url}" alt="${l.name}">` : html`<span class="muted small">로드뷰 불러오는 중…</span>`}</div>
      <h2>${l.name}</h2>
      <p class="tags">
        ${l.category ? html`<span class="tag tag-accent">${l.category}</span>` : ''}
        ${l.contents.map((c) => html`<a class="tag" href="/contents/${enc(c.id)}" data-link>${typeLabel(c.type)} 〈${c.title}〉</a>`)}
      </p>
      <p>${[main && epText(main.episodes) && `${epText(main.episodes)} 등장.`, main?.scene, l.description].filter(Boolean).join(' ')}</p>
      <p class="muted small">${l.address || ''}${l.opening_hours || l.phone ? html`<br>${[l.opening_hours, l.phone].filter(Boolean).join(' · ')}` : ''}</p>
      <div class="actions">
        <a class="btn-dark" href="${kakaoRouteUrl(l.name, l.lat, l.lng)}" target="_blank" rel="noopener noreferrer">카카오맵 길찾기</a>
        ${ott ? html`<a class="btn-line" href="${safeUrl(ott.url)}" target="_blank" rel="noopener noreferrer">OTT에서 보기</a>` : ''}
        <button type="button" id="fav-btn" class="btn-icon ${fav ? 'on' : ''}" aria-pressed="${fav}" aria-label="찜">${fav ? '♥' : '♡'}</button>
      </div>
      <button type="button" id="visit-btn" class="link-btn">📍 여기 왔어요 (방문 인증)</button>
      ${others.length ? html`
        <h3>같은 작품의 다른 촬영지</h3>
        <ul class="others">${others.map((o) => html`<li><button type="button" class="link-btn" data-id="${o.id}">
          ${o.name}${o.scene ? ` · ${o.scene}` : ''} · ${fmtDist(o.d)}</button></li>`)}</ul>` : ''}`);

    if (kakaoKey() && !l.image_url) showRoadview($('#roadview'), l.lat, l.lng).catch(() => { $('#roadview').hidden = true; });
    $$('.others button', panel).forEach((b) => { b.onclick = () => (points.some((p) => p.id === b.dataset.id) ? pick(b.dataset.id) : go(`/map?loc=${enc(b.dataset.id)}`)); });
    $('#fav-btn').onclick = (ev) => toggleFav(ev.currentTarget, l.id);
    $('#visit-btn').onclick = () => visit(l.id);
  }

  drawFilters();
  drawCards();

  // 지도: 키가 없거나 실패해도 목록·상세 패널은 그대로 쓸 수 있게 한다
  try {
    spotMap = await createSpotMap($('#map'), { onPick: (id) => pick(id, { pan: false }) });
    spotMap.set(visible());
    if (!contentId && !region && !points.length) {
      spotMap.map.setLevel(8);
      let timer;
      spotMap.onIdle(() => {
        clearTimeout(timer);
        // 지도를 움직이는 동안 매번 호출하지 않고, 멈춘 뒤 0.3초 후 한 번만 부른다(디바운스)
        timer = setTimeout(async () => {
          try {
            points = await api.locationsInBox(spotMap.bounds().map((n) => n.toFixed(5)));
            $('#list-title').textContent = points.length >= 200 ? '촬영지가 많아 일부만 표시합니다. 지도를 확대하세요'
                                                                : `이 지역 촬영지 ${points.length}곳`;
            drawFilters(); drawCards();
            spotMap.set(visible(), { fit: false });
            const sel = points.find((p) => p.id === selectedId);
            if (sel) spotMap.select(sel, { pan: false });
          } catch (e) { toast(e.message); }
        }, 300);
      });
      spotMap.map.setCenter(new spotMap.kakao.maps.LatLng(37.5446, 126.9849));   // 처음엔 서울 중심
    }
  } catch (e) {
    const m = $('#map');
    m.classList.add('map-off');
    m.textContent = e.message;
  }

  const first = selectedId && points.find((p) => p.id === selectedId) ? selectedId : null;
  if (first) pick(first);
  else if (selectedId) drawPanel(selectedId);
}

async function toggleFav(btn, id) {
  if (!requireLogin()) return;
  const on = state.favs.has(id);
  btn.disabled = true;
  try {
    if (on) { await api.removeFavorite(id); state.favs.delete(id); } else { await api.addFavorite(id); state.favs.add(id); }
    btn.classList.toggle('on', !on);
    btn.setAttribute('aria-pressed', String(!on));
    btn.textContent = !on ? '♥' : '♡';
    toast(!on ? '찜했어요' : '찜을 해제했어요');
  } catch (e) { toast(e.message); } finally { btn.disabled = false; }
}

function visit(id) {
  if (!requireLogin()) return;
  // 브라우저 위치 API는 HTTPS(또는 localhost)에서만 동작한다. HTTP 테스트 서버에서는 막힌다.
  if (!window.isSecureContext || !navigator.geolocation) {
    return toast('위치 확인은 HTTPS 주소에서만 됩니다 (HAProxy TLS 적용 후 사용)');
  }
  navigator.geolocation.getCurrentPosition(async (pos) => {
    try {
      const r = await api.visit(id, pos.coords.latitude, pos.coords.longitude);
      toast(`방문 인증 완료! (${r.distance_m}m)`);
    } catch (e) { toast(e.message); }
  }, () => toast('위치 권한을 허용해 주세요'), { enableHighAccuracy: true, timeout: 10000 });
}

function requireLogin() {
  if (state.user) return true;
  toast('로그인이 필요한 기능입니다');
  go(`/login?next=${enc(location.pathname + location.search)}`);
  return false;
}

// ---- 로그인 / 내 정보 -----------------------------------------------------
async function loginView(params) {
  const next = params.get('next') || '/';
  render(html`
    <section class="auth">
      <div class="toggle wide" role="tablist">
        <button type="button" role="tab" data-tab="login" class="on">로그인</button>
        <button type="button" role="tab" data-tab="signup">회원가입</button>
      </div>
      <form id="auth-form" class="form">
        <label>이메일 <input name="email" type="email" required autocomplete="email"></label>
        <label>비밀번호 <input name="password" type="password" required minlength="8" maxlength="72" autocomplete="current-password"></label>
        <label class="only-signup" hidden>닉네임 <input name="nickname" minlength="2" maxlength="20"></label>
        <fieldset class="only-signup prefs" hidden>
          <legend>좋아하는 장르 <b class="req">필수</b> <small class="muted">1~5개</small></legend>
          <div id="genre-chips" class="chips"><span class="muted small">불러오는 중…</span></div>
        </fieldset>
        <fieldset class="only-signup prefs" hidden>
          <legend>구독 중인 OTT <small class="muted">선택</small></legend>
          <div id="ott-chips" class="chips"></div>
        </fieldset>
        <button class="btn-dark" type="submit">로그인</button>
        <p class="muted small">로그인하지 않아도 검색·지도·상세는 모두 이용할 수 있어요. 찜·추천·방문 인증만 로그인이 필요합니다.</p>
      </form>
    </section>`);
  let mode = 'login';
  const form = $('#auth-form');
  const picked = { genre: new Set(), ott: new Set() };
  let optionsLoaded = false;
  const MAX_GENRES = 5;
  // 칩 클릭으로 선택/해제 (장르는 최대 5개)
  function drawChips(box, items, set, max) {
    put(box, html`${items.map((o) => html`<button type="button" class="chip ${set.has(o.id) ? 'on' : ''}" data-id="${o.id}" aria-pressed="${set.has(o.id)}">${o.name}</button>`)}`);
    $$('button', box).forEach((b) => {
      b.onclick = () => {
        const id = Number(b.dataset.id);
        if (set.has(id)) set.delete(id);
        else if (max && set.size >= max) return toast(`장르는 ${max}개까지 고를 수 있어요`);
        else set.add(id);
        b.classList.toggle('on', set.has(id));
        b.setAttribute('aria-pressed', set.has(id));
      };
    });
  }
  async function loadOptions() {
    if (optionsLoaded) return;
    try {
      const o = await api.signupOptions();
      drawChips($('#genre-chips'), o.genres, picked.genre, MAX_GENRES);
      drawChips($('#ott-chips'), o.otts, picked.ott, 0);
      optionsLoaded = true;
    } catch (e) { put($('#genre-chips'), errorBox(e)); }
  }
  $$('[data-tab]').forEach((b) => {
    b.onclick = () => {
      mode = b.dataset.tab;
      $$('[data-tab]').forEach((x) => x.classList.toggle('on', x === b));
      $$('.only-signup', form).forEach((x) => { x.hidden = mode !== 'signup'; });
      if (mode === 'signup') loadOptions();
      form.nickname.required = mode === 'signup';
      form.password.autocomplete = mode === 'signup' ? 'new-password' : 'current-password';
      $('button[type=submit]', form).textContent = mode === 'signup' ? '가입하기' : '로그인';
    };
  });
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(form);
    try {
      if (mode === 'signup') {
        if (!picked.genre.size) return toast('좋아하는 장르를 1개 이상 골라 주세요');
        await api.signup(f.get('email'), f.get('password'), f.get('nickname'), [...picked.genre], [...picked.ott]);
      }
      else await api.login(f.get('email'), f.get('password'));
      await refreshUser();
      toast(`${state.user.nickname}님 환영합니다`);
      go(next.startsWith('/') && !next.startsWith('//') ? next : '/');   // 외부 주소로 튕기는 오픈 리다이렉트 방지
    } catch (e) { toast(e.message); }
  };
}

async function meView() {
  if (!state.user) return go('/login?next=/me');
  render(html`<p>불러오는 중…</p>`);
  const [me, favs, visits, reco] = await Promise.all([
    api.me(), api.favorites(), api.visits(), api.recommendations().catch(() => []),
  ]);
  render(html`
    <section class="me">
      <h1>${me.nickname}님</h1>
      <p class="muted">${me.email} · 찜 ${me.favorite_count} · 방문 인증 ${me.visited_count}곳</p>
      <button type="button" id="logout" class="btn-line">로그아웃</button>
    </section>
    <section><div class="sec-head"><h2>찜한 장소</h2></div>
      ${favs.length ? html`<ul class="rows">${favs.map((l) => locRow(l, l.visited ? html`<em class="tag tag-accent">방문 완료</em>` : ''))}</ul>`
                    : html`<p class="muted">아직 찜한 장소가 없습니다</p>`}</section>
    <section><div class="sec-head"><h2>추천 촬영지</h2></div>
      ${reco.length ? html`<ul class="rows">${reco.map((l) => locRow(l, html`<em class="tag tag-accent">${reasonLabel(l.reason)}</em>`))}</ul>`
                    : html`<p class="muted">장소를 찜하면 추천이 정확해져요</p>`}</section>
    <section><div class="sec-head"><h2>방문 기록</h2></div>
      ${visits.length ? html`<ul class="rows">${visits.map((v) => locRow({ id: v.location_id, name: v.name, region: v.region },
                          html`<em class="muted">${v.visit_date}</em>`))}</ul>`
                      : html`<p class="muted">촬영지에 가서 방문 인증을 해 보세요</p>`}</section>`);
  $('#logout').onclick = async () => {
    await api.logout().catch(() => {});
    await refreshUser();
    toast('로그아웃했습니다');
    go('/');
  };
}

// ---- 라우터 --------------------------------------------------------------
const routes = [
  [/^\/$/, homeView],
  [/^\/contents$/, allContentsView],
  [/^\/search$/, (m, p) => searchView(p)],
  [/^\/map$/, (m, p) => mapView(p)],
  [/^\/contents\/([^/]+)$/, (m) => contentView(decodeURIComponent(m[1]))],
  // 예전 장소 주소는 지도 화면의 상세 패널로 연다(시안 ui3: 장소 상세는 지도 옆 패널)
  [/^\/locations\/([^/]+)$/, (m) => { history.replaceState(null, '', `/map?loc=${m[1]}`); return mapView(new URLSearchParams({ loc: decodeURIComponent(m[1]) })); }],
  [/^\/login$/, (m, p) => loginView(p)],
  [/^\/me$/, meView],
];

async function route() {
  const path = location.pathname;
  const params = new URLSearchParams(location.search);
  document.title = 'SceneSpot — 드라마 속 그 장소';
  document.body.classList.toggle('is-home', path === '/');
  document.body.classList.toggle('is-map', path === '/map' || path.startsWith('/locations/'));
  topSearch.hide();
  for (const [re, fn] of routes) {
    const m = path.match(re);
    if (m) {
      try { await fn(m, params); } catch (e) { render(errorBox(e)); }
      view.focus({ preventScroll: true });
      return;
    }
  }
  render(html`<h1>페이지를 찾을 수 없습니다</h1><a href="/" data-link>홈으로</a>`);
}

function go(url) {
  history.pushState(null, '', url);
  window.scrollTo(0, 0);
  route();
}

document.addEventListener('click', (ev) => {
  const a = ev.target.closest('a[data-link]');
  if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) return;
  ev.preventDefault();
  go(a.getAttribute('href'));
});
window.addEventListener('popstate', route);

refreshUser().finally(route);
