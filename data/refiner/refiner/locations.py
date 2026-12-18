"""촬영지: raw_kcisa / raw_kofa / raw_poi → location, content_location

장소 키 (같은 키면 같은 location 행, 다시 돌려도 늘지 않음):
  poi   : poi_id = CSV ID                     (촬영 명소 레이어, is_landmark = 1, 작품 연결 없음 A3)
  kofa  : kofa_place_no = 장소일련번호          (여러 사건이 같은 장소를 가리킴)
  kcisa : (장소명, 주소)                        (원본에 장소 번호가 없음)
          단, 같은 장소가 이미 있으면 새로 만들지 않고 그 행에 붙인다.
          같은 장소 = (장소명, 주소)가 같거나, 공백·괄호를 뺀 이름이 같고 좌표가 약 110m(소수 3자리) 안.
          찾는 순서: kofa/poi 행(kofa 우선) → 번호 없는 기존 kcisa 행(주소 표기만 다른 같은 장소).
          같은 키에 후보가 둘 이상이면 애매하므로 붙이지 않는다.
          위 방법으로 못 찾으면: 괄호 설명을 뺀 이름이 같고 (거리 400m 이내 또는 주소가 같으면) 같은 장소로 본다.
          poi 도 같은 장소의 kofa 행이 이미 있으면 새로 만들지 않는다 (poi_skip).
          붙인 행(kofa/poi)의 빈 연락처(전화·영업시간·휴게·휴무)는 kcisa 값으로 채우고, 다시 저장해도 지우지 않는다.
"""
import logging
import math
import re

from .common import clean, cut, to_float, to_int
from .contents import kcisa_ref

log = logging.getLogger("refiner")
GEO = "ST_GeomFromText(%s, 4326)"
COLS = ("name", "category", "is_landmark", "address_road", "address_jibun", "sgg_code", "lat", "lng",
        "phone", "open_hours", "break_time", "holiday", "kofa_place_no", "poi_id")
# 연락처는 kcisa 원본에만 있다. kofa/poi 행을 다시 저장할 때 빈 값(None)으로 덮어쓰지 않는다.
KEEP_COLS = ("phone", "open_hours", "break_time", "holiday")


def valid_coord(lat, lng):
    return lat is not None and lng is not None and 30 <= lat <= 45 and 120 <= lng <= 135


def name_key(name):
    """이름 비교용: 공백과 괄호를 뺀다 ('오크우드 (구 호텔)' 와 '오크우드구호텔' 을 같게 본다)."""
    return re.sub(r"[\s()]", "", name or "")


def geo_key(name, lat, lng):
    """같은 장소 판단용 키: 이름(공백·괄호 제외) + 좌표 소수 3자리(약 110m)."""
    if lat is None or lng is None:
        return None
    return (name_key(name), round(float(lat), 3), round(float(lng), 3))


NEAR_M = 400        # 같은 이름이면 이 거리(m) 안은 같은 장소로 본다 (원본마다 좌표·주소 표기가 달라 110m 칸으로는 놓친다)


def core_key(name):
    """퍼지 비교용 이름: 괄호 안 설명('(구 …)', '(안성)', 드라마 이름 등)을 통째로 빼고 공백·괄호를 뺀다."""
    return name_key(re.sub(r"\([^)]*\)", "", name or ""))

def addr_key(addr):
    """주소 비교용: 공백·쉼표를 뺀다."""
    return re.sub(r"[\s,]", "", addr or "")


def dist_m(lat1, lng1, lat2, lng2):
    """두 좌표 사이 거리(m, 근사)."""
    dy = (float(lat1) - float(lat2)) * 111_000
    dx = (float(lng1) - float(lng2)) * 111_000 * math.cos(math.radians((float(lat1) + float(lat2)) / 2))
    return math.hypot(dx, dy)


def episode_of(text):
    """'6회에서 …' → 6, '1화에서' → 1. 없으면 None."""
    m = re.search(r"(\d{1,4})\s*(?:회|화)", text or "")
    return to_int(m.group(1), 0) if m else None


class Locations:
    def __init__(self, cur, raw, regions):
        self.cur, self.raw, self.regions = cur, raw, regions
        self.stats = {"loc_new": 0, "loc_upd": 0, "bad_coord": 0, "no_sgg": 0, "sgg_by_coord": 0, "cl_rows": 0, "cl_no_content": 0}
        cur.execute("SELECT location_id, kofa_place_no, poi_id, name, address_road, lat, lng FROM location")
        self.by_kofa, self.by_poi, self.by_name = {}, {}, {}
        # kcisa 가 같은 장소를 또 만들지 않도록 기존 행을 (이름, 주소) / 이름+좌표 키로도 찾는다.
        #   numbered_*: 번호(kofa/poi)가 있는 행. kofa 가 poi(명소 레이어)보다 우선, 같은 순위가 둘 이상이면 애매(None)
        #   plain_by_geo: 번호 없는 kcisa 행. 이름만 달리 적힌 같은 장소(주소 표기 차이)를 알아보는 용도
        self.numbered_by_name, self.numbered_by_geo, self.plain_by_geo = {}, {}, {}
        # 이름(공백·괄호 제외)이 같은 행 목록 — 110m 칸을 벗어난 같은 장소(좌표·주소 표기 차이)를 찾는 용도
        self.by_nkey = {}
        for lid, kofa, poi, name, addr, lat, lng in cur.fetchall():
            self._nkey_add(lid, 2 if kofa else 1 if poi else 0, name, addr, lat, lng)
            if kofa:
                self.by_kofa[kofa] = lid
            elif poi:
                self.by_poi[poi] = lid
            else:
                self.by_name[(name, addr)] = lid
            rank = 2 if kofa else 1 if poi else 0
            gk = geo_key(name, lat, lng) if valid_coord(lat, lng) else None
            if rank:
                if addr:
                    self._index(self.numbered_by_name, (name, addr), lid, rank)
                if gk:
                    self._index(self.numbered_by_geo, gk, lid, rank)
            elif gk:
                self._index(self.plain_by_geo, gk, lid, 0)

    def _nkey_add(self, lid, rank, name, addr, lat, lng):
        rows = self.by_nkey.setdefault(core_key(name), [])
        rows[:] = [r for r in rows if r[0] != lid]          # 같은 행을 다시 등록하면 새 값으로 바꾼다
        rows.append((lid, rank, addr, lat, lng, name_key(name)))

    def _fuzzy_twin(self, name, addr, lat, lng, min_rank, max_rank):
        """이름(공백·괄호 제외)이 같고, 거리가 NEAR_M 안이거나 주소가 같은 행의 location_id.
        순위(kofa 2, poi 1, 번호 없음 0)가 min_rank~max_rank 인 행만 본다. 가장 높은 순위가 둘 이상이면 이름(괄호 포함)이 정확히 같은 행 하나만 인정하고, 아니면 애매하므로 None."""
        found = []
        for lid, rank, a, la, ln, nk in self.by_nkey.get(core_key(name), ()):
            if not (min_rank <= rank <= max_rank):
                continue
            near = valid_coord(lat, lng) and valid_coord(la, ln) and dist_m(lat, lng, la, ln) <= NEAR_M
            same_addr = bool(addr_key(addr)) and addr_key(addr) == addr_key(a)
            if near or same_addr:
                found.append((rank, lid, nk))
        if not found:
            return None
        top = max(r for r, _, _ in found)
        best = [(lid, nk) for r, lid, nk in found if r == top]
        if len(best) == 1:
            return best[0][0]
        # 후보가 여럿이면 괄호까지 포함해 이름이 정확히 같은 행을 우선한다 ('북촌한옥마을' ↔ '북촌 한옥마을 (유나의 집)' 은 다른 장소)
        exact = [lid for lid, nk in best if nk == name_key(name)]
        return exact[0] if len(exact) == 1 else None

    @staticmethod
    def _index(table, key, lid, rank):
        """같은 키에 여러 행이 오면 순위가 높은 쪽을 쓰고, 순위가 같으면 애매하므로 None."""
        cur = table.get(key)
        if cur is None:
            table[key] = (lid, rank)
            return
        old, old_rank = cur
        if old == lid:                      # 같은 행을 다시 등록하는 것(재실행)은 애매함이 아니다
            return
        if rank > old_rank:
            table[key] = (lid, rank)
        elif rank == old_rank:
            table[key] = (None, rank)

    def _register(self, lid, f, rank):
        """이번 실행에서 저장한 행도 kcisa 가 찾을 수 있게 한다 (rank: kofa 2, poi 1, 번호 없음 0)."""
        gk = geo_key(f["name"], f["lat"], f["lng"]) if valid_coord(f["lat"], f["lng"]) else None
        self._nkey_add(lid, rank, f["name"], f["address_road"], f["lat"], f["lng"])
        if rank:
            if f["address_road"]:
                self._index(self.numbered_by_name, (f["name"], f["address_road"]), lid, rank)
            if gk:
                self._index(self.numbered_by_geo, gk, lid, rank)
        elif gk:
            self._index(self.plain_by_geo, gk, lid, 0)

    @staticmethod
    def _hit(table, key):
        cur = table.get(key) if key else None
        return cur[0] if cur else None

    def _numbered_twin(self, name, addr, lat, lng):
        """kcisa 장소와 같은 kofa/poi 행의 location_id. 없거나 애매하면 None."""
        found = self._hit(self.numbered_by_name, (name, addr) if addr else None)
        if found:
            return found
        gk = geo_key(name, lat, lng) if valid_coord(lat, lng) else None
        return self._hit(self.numbered_by_geo, gk)

    def _plain_twin(self, name, lat, lng):
        """번호 없는 기존 행 중 같은 장소(공백·괄호 뺀 이름이 같고 약 110m 안)의 location_id. 없거나 애매하면 None."""
        gk = geo_key(name, lat, lng) if valid_coord(lat, lng) else None
        return self._hit(self.plain_by_geo, gk)

    def _save(self, existing, f):
        if not valid_coord(f["lat"], f["lng"]):
            self.stats["bad_coord"] += 1
            return None
        point = f"POINT({f['lng']} {f['lat']})"      # 경도 x, 위도 y
        if f["sgg_code"] is None:
            f["sgg_code"] = self._nearest_sgg(f, point)
        if f["sgg_code"] is None:
            self.stats["no_sgg"] += 1
        vals = [f[c] for c in COLS]
        if existing:
            sets = ", ".join(f"{c}=COALESCE(%s,{c})" if c in KEEP_COLS else f"{c}=%s" for c in COLS)
            self.cur.execute(f"UPDATE location SET {sets}, geo={GEO} WHERE location_id=%s",
                             vals + [point, existing])
            self.stats["loc_upd"] += 1
            return existing
        self.cur.execute(f"INSERT INTO location ({', '.join(COLS)}, geo) VALUES ({', '.join(['%s'] * len(COLS))}, {GEO})",
                         vals + [point])
        self.stats["loc_new"] += 1
        return self.cur.lastrowid

    def _nearest_sgg(self, f, point):
        """'부천시 신흥로 140'처럼 일반구 없이 도로명만 있으면, 같은 시의 구 중 2km 안 가장 가까운 장소의 구를 쓴다."""
        cands = []
        for a in (f["address_road"], f["address_jibun"]):
            cands = self.regions.candidates(a)
            if cands:
                break
        if not cands:
            return None
        self.cur.execute(
            f"SELECT sgg_code FROM location WHERE sgg_code IN ({', '.join(['%s'] * len(cands))}) "
            f"AND ST_Distance_Sphere(geo, {GEO}) < 2000 ORDER BY ST_Distance_Sphere(geo, {GEO}) LIMIT 1",
            cands + [point, point])
        row = self.cur.fetchone()
        if row:
            self.stats["sgg_by_coord"] += 1
        return row[0] if row else None

    @staticmethod
    def _blank():
        f = {c: None for c in COLS}
        f["is_landmark"] = 0          # NOT NULL. poi만 1
        return f

    # ---------------------------------------------------------------- poi
    def poi(self):
        n = 0
        for d in self.raw.raw_poi.find({}, {"payload": 1}):
            p = d["payload"]
            f = self._blank()
            road = " ".join(x for x in (p.get("CTPRVN_NM"), p.get("SIGNGU_NM"), clean(p.get("RDNMADR_NM")), clean(p.get("BULD_NO"))) if x) \
                if clean(p.get("RDNMADR_NM")) else None
            jibun = " ".join(x for x in (p.get("CTPRVN_NM"), p.get("SIGNGU_NM"), clean(p.get("LEGALDONG_NM")),
                                         clean(p.get("LI_NM")), clean(p.get("LNBR_NO"))) if x)
            code = (p.get("LEGALDONG_CD") or "")[:5]
            f.update(name=cut(clean(p.get("POI_NM")), 200), category="landmark", is_landmark=1,
                     address_road=cut(road, 300), address_jibun=cut(jibun or None, 300),
                     sgg_code=code if code in self.regions.codes else None,
                     lat=to_float(p.get("LC_LA")), lng=to_float(p.get("LC_LO")), poi_id=cut(clean(p.get("ID")), 30))
            if f["name"] and f["poi_id"]:
                if f["poi_id"] not in self.by_poi and valid_coord(f["lat"], f["lng"]) \
                        and self._fuzzy_twin(f["name"], f["address_road"], f["lat"], f["lng"], 2, 2):
                    self.stats["poi_skip"] = self.stats.get("poi_skip", 0) + 1     # 같은 장소의 kofa 행이 이미 있으면 새로 만들지 않는다
                    continue
                lid = self._save(self.by_poi.get(f["poi_id"]), f)
                if lid:
                    self.by_poi[f["poi_id"]] = lid
                    self._register(lid, f, 1)
                    n += 1
        return n

    # ---------------------------------------------------------------- kofa
    def kofa(self, source_content):
        cl, done = [], {}
        for d in self.raw.raw_kofa.find({}, {"payload": 1}):
            p = d["payload"]
            place = clean(p.get("장소일련번호"))
            if not place:
                continue
            if place not in done:
                f = self._blank()
                f.update(name=cut(clean(p.get("촬영장소명")), 200), category="etc",
                         address_road=cut(clean(p.get("도로명주소")), 300), address_jibun=cut(clean(p.get("지번주소")), 300),
                         sgg_code=self.regions.from_names(p.get("시도"), p.get("시군구"), clean(p.get("지번주소")), clean(p.get("도로명주소"))),
                         lat=to_float(p.get("위도")), lng=to_float(p.get("경도")), kofa_place_no=cut(place, 20))
                done[place] = self._save(self.by_kofa.get(place), f) if f["name"] else None
                if done[place]:
                    self.by_kofa[place] = done[place]
                    self._register(done[place], f, 2)
            lid = done[place]
            cid, season = source_content.get(("kofa", (p.get("영화작품코드") or "").strip()), (None, None))
            if not lid or not cid:
                self.stats["cl_no_content"] += 1
                continue
            cl.append((cid, lid, season, None, clean(p.get("장면설명")), cut(clean(p.get("등장인물")), 300), "kofa",
                       cut(f"kofa:{p.get('사건일련번호')}", 40), cut(clean(p.get("출처 웹페이지주소(URL)")), 300)))
        return cl

    # ---------------------------------------------------------------- kcisa
    def kcisa(self, source_content):
        cl, done = [], {}
        for d in self.raw.raw_kcisa.find({"payload.미디어타입": {"$in": ["drama", "show", "movie"]}}, {"payload": 1}):
            p = d["payload"]
            name, addr = cut(clean(p.get("장소명")), 200), cut(clean(p.get("주소")), 300)
            if not name:
                continue
            k = (name, addr)
            if k not in done:
                f = self._blank()
                f.update(name=name, category=cut((p.get("장소타입") or "etc").strip() or "etc", 20), address_road=addr,
                         sgg_code=self.regions.from_address(addr), lat=to_float(p.get("위도")), lng=to_float(p.get("경도")),
                         phone=cut(clean(p.get("전화번호")), 30), open_hours=cut(clean(p.get("영업시간")), 200),
                         break_time=cut(clean(p.get("브레이크타임")), 100), holiday=cut(clean(p.get("휴무일")), 100))
                twin = self._numbered_twin(name, addr, f["lat"], f["lng"]) \
                    or self._fuzzy_twin(name, addr, f["lat"], f["lng"], 1, 2)
                if not twin and k not in self.by_name:
                    # (이름, 주소)가 정확히 같은 번호 없는 행이 없을 때만: 주소 표기만 다른 같은 장소를 찾는다
                    twin = self._plain_twin(name, f["lat"], f["lng"]) \
                        or self._fuzzy_twin(name, addr, f["lat"], f["lng"], 0, 0)
                if twin:
                    # 이미 있는 장소: 새로 만들지 않고 연결만 붙인다.
                    # kofa 의 category 는 'etc'(미분류)라서 kcisa 의 구체 값이 있으면 채운다.
                    if f["category"] != "etc":
                        self.cur.execute("UPDATE location SET category=%s WHERE location_id=%s AND category='etc'",
                                         (f["category"], twin))
                    # kcisa 에만 있는 연락처(전화·영업시간·휴게·휴무)는 붙인 행의 빈 칸을 채운다.
                    contact = [f[c] for c in KEEP_COLS]
                    if any(v is not None for v in contact):
                        self.cur.execute("UPDATE location SET " + ", ".join(f"{c}=COALESCE({c},%s)" for c in KEEP_COLS)
                                         + " WHERE location_id=%s", contact + [twin])
                    done[k] = twin
                    self.stats["loc_twin"] = self.stats.get("loc_twin", 0) + 1
                else:
                    done[k] = self._save(self.by_name.get(k), f)
                    if done[k]:
                        self.by_name[k] = done[k]
                        self._register(done[k], f, 0)
            lid = done[k]
            cid, season = source_content.get(("kcisa", kcisa_ref(p.get("미디어타입"), p.get("제목"))), (None, None))
            if not lid or not cid:
                self.stats["cl_no_content"] += 1
                continue
            desc = clean(p.get("장소설명"))
            cl.append((cid, lid, season, episode_of(desc), desc, None, "kcisa", cut(f"kcisa:{p.get('연번')}", 40), None))
        return cl

    def save_links(self, rows):
        self.cur.executemany(
            "INSERT INTO content_location (content_id, location_id, season_no, episode_no, scene_desc, characters, source, source_key, source_url) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE content_id=VALUES(content_id), location_id=VALUES(location_id), "
            "season_no=VALUES(season_no), episode_no=VALUES(episode_no), scene_desc=VALUES(scene_desc), "
            "characters=VALUES(characters), source_url=VALUES(source_url)", rows)
        self.stats["cl_rows"] += len(rows)
