// 카카오맵 SDK를 필요할 때 한 번만 불러온다(지도가 없는 화면에서는 스크립트를 받지 않는다).
// 키는 컨테이너 시작 때 만들어지는 /config.js(window.SCENESPOT_CONFIG)에서 읽는다.
let loading = null;

export function kakaoKey() {
  return (window.SCENESPOT_CONFIG && window.SCENESPOT_CONFIG.kakaoJsKey) || '';
}

export function loadKakao() {
  if (window.kakao?.maps?.LatLng) return Promise.resolve(window.kakao);
  if (loading) return loading;
  const key = kakaoKey();
  if (!key) return Promise.reject(new Error('카카오맵 키(KAKAO_JS_KEY)가 설정되지 않았습니다'));
  loading = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    // autoload=false: SDK 로드 완료 시점을 kakao.maps.load 콜백으로 정확히 잡는다
    s.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${encodeURIComponent(key)}&autoload=false`;
    s.onload = () => window.kakao.maps.load(() => resolve(window.kakao));
    s.onerror = () => { loading = null; reject(new Error('카카오맵을 불러오지 못했습니다(도메인 등록 확인)')); };
    document.head.appendChild(s);
  });
  return loading;
}

// 핀 모양 마커. 선택된 장소는 강조색, 나머지는 검정 — 시안(ui3)과 같은 표현
const pinSvg = (color) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 32"><path d="M12 0C5.4 0 0 5.3 0 11.9 0 20.8 12 32 12 32s12-11.2 12-20.1C24 5.3 18.6 0 12 0z" fill="${color}"/><circle cx="12" cy="12" r="4.2" fill="#fff"/></svg>`);

function markerImage(kakao, on) {
  const size = on ? new kakao.maps.Size(30, 40) : new kakao.maps.Size(24, 32);
  const offset = on ? new kakao.maps.Point(15, 40) : new kakao.maps.Point(12, 32);
  return new kakao.maps.MarkerImage(pinSvg(on ? '#B43C14' : '#18191C'), size, { offset });
}

/**
 * 촬영지 지도. points: [{id, lat, lng, name}]
 * 반환 객체로 마커 교체(set), 선택(select), 이동 이벤트(onIdle)를 다룬다.
 */
export async function createSpotMap(el, { onPick } = {}) {
  const kakao = await loadKakao();
  const map = new kakao.maps.Map(el, { center: new kakao.maps.LatLng(36.4, 127.9), level: 12 });
  map.addControl(new kakao.maps.ZoomControl(), kakao.maps.ControlPosition.RIGHT);
  let markers = new Map();
  let selected = null;
  const label = new kakao.maps.CustomOverlay({ yAnchor: 2.3, zIndex: 5 });

  const api = {
    kakao, map,
    set(points, { fit = true } = {}) {
      markers.forEach((m) => m.setMap(null));
      markers = new Map();
      points.forEach((p) => {
        const m = new kakao.maps.Marker({ map, position: new kakao.maps.LatLng(p.lat, p.lng), title: p.name,
                                          image: markerImage(kakao, p.id === selected) });
        kakao.maps.event.addListener(m, 'click', () => onPick && onPick(p.id));
        markers.set(p.id, m);
      });
      if (fit && points.length) {
        if (points.length === 1) { map.setCenter(new kakao.maps.LatLng(points[0].lat, points[0].lng)); map.setLevel(4); }
        else {
          const b = new kakao.maps.LatLngBounds();
          points.forEach((p) => b.extend(new kakao.maps.LatLng(p.lat, p.lng)));
          map.setBounds(b, 60, 60, 60, 60);
        }
      }
    },
    select(point, { pan = true } = {}) {
      if (selected && markers.get(selected)) markers.get(selected).setImage(markerImage(kakao, false));
      selected = point ? point.id : null;
      if (!point) { label.setMap(null); return; }
      const m = markers.get(point.id);
      if (m) { m.setImage(markerImage(kakao, true)); m.setZIndex(10); }
      const pos = new kakao.maps.LatLng(point.lat, point.lng);
      const div = document.createElement('div');
      div.className = 'map-label';
      div.textContent = point.name;
      label.setContent(div);
      label.setPosition(pos);
      label.setMap(map);
      if (pan) map.panTo(pos);
    },
    bounds() {
      const b = map.getBounds(), sw = b.getSouthWest(), ne = b.getNorthEast();
      return [sw.getLat(), sw.getLng(), ne.getLat(), ne.getLng()];
    },
    onIdle(fn) { kakao.maps.event.addListener(map, 'idle', fn); },
    relayout() { map.relayout(); },
  };
  return api;
}

/** 로드뷰: 좌표에서 50m → 150m → 300m 안의 가장 가까운 파노라마를 찾는다.
 *  목장·산·섬처럼 도로에서 먼 촬영지는 로드뷰가 없으므로, 그때는 같은 자리에 정적 지도(마커 포함)를 보여 준다.
 *  돌려주는 값: 'roadview' | 'static' */
export async function showRoadview(el, lat, lng) {
  const kakao = await loadKakao();
  const pos = new kakao.maps.LatLng(lat, lng);
  const client = new kakao.maps.RoadviewClient();
  const nearest = (r) => new Promise((resolve) => client.getNearestPanoId(pos, r, resolve));
  for (const r of [50, 150, 300]) {
    const panoId = await nearest(r);
    if (panoId) {
      el.innerHTML = '';
      new kakao.maps.Roadview(el).setPanoId(panoId, pos);
      return 'roadview';
    }
  }
  el.innerHTML = '';
  new kakao.maps.StaticMap(el, { center: pos, level: 4, marker: { position: pos } });
  return 'static';
}

export function kakaoRouteUrl(name, lat, lng) {
  return `https://map.kakao.com/link/to/${encodeURIComponent(name)},${lat},${lng}`;
}

/** 두 좌표 사이 거리(m). '같은 작품의 다른 촬영지'의 거리 표시에 쓴다 */
export function distanceM(a, b) {
  const r = 6371000, rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(h));
}
