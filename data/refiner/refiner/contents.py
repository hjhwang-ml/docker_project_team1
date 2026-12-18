"""작품: 출처 제목 매칭 → content / content_source / genre / person / content_cast / OTT

한 작품의 키 (같은 키면 같은 content 행):
  ('tmdb', 'tv'|'movie', id)  TMDB와 매칭된 작품 (+ KMDb로 빈 칸 보강)
  ('kmdb', DOCID)             TMDB에 없고 KMDb에만 있는 영화 (kofa 작품코드)
  ('title', source, ref)      둘 다 없는 작품 → 출처 제목만 (A2: 예능 등 포스터 없이 제목만)
content_id 는 자체 번호라서, 이전 실행에서 만든 행을 tmdb_id / kmdb_id / content_source 로 다시 찾아 갱신한다.
"""
import logging
import re

from .common import clean, cut, kst_naive, to_date, to_int
from .matching import clean_kmdb_title, find_search, pick, pick_kmdb, season_of

log = logging.getLogger("refiner")

KCISA_TYPES = {"drama": "tv", "show": "tv", "movie": "movie"}   # artist 는 넣지 않음 (A1)


def kcisa_ref(media_type, title):
    """kcisa 출처 키. 제목만 쓰면 영화 「괴물」과 드라마 「괴물」이 한 행으로 합쳐지므로 tv/movie 를 붙인다.
    drama·show 는 같은 tv 라서, 같은 제목이 두 타입으로 적혀 있어도 한 작품이 된다."""
    return f"{KCISA_TYPES.get(media_type, media_type)}:{(title or '').strip()}"

# TMDB 장르 한글 이름. TV 전용 장르는 ko-KR 이어도 영문으로 와서 여기서 바꾼다 (DB_설계.md 5장 시험 결과)
GENRE_KO = {
    28: "액션", 12: "모험", 16: "애니메이션", 35: "코미디", 80: "범죄", 99: "다큐멘터리", 18: "드라마",
    10751: "가족", 14: "판타지", 36: "역사", 27: "공포", 10402: "음악", 9648: "미스터리", 10749: "로맨스",
    878: "SF", 10770: "TV 영화", 53: "스릴러", 10752: "전쟁", 37: "서부",
    10759: "액션·모험", 10762: "키즈", 10763: "뉴스", 10764: "리얼리티", 10765: "SF·판타지",
    10766: "연속극", 10767: "토크", 10768: "전쟁·정치",
}
# KMDb 장르 → TMDB 장르 번호 (DB_설계.md 5-1)
KMDB_GENRE = {
    "드라마": 18, "멜로/로맨스": 10749, "멜로드라마": 10749, "코메디": 35, "판타지": 14, "액션": 28, "어드벤처": 12,
    "범죄": 80, "공포(호러)": 27, "스릴러": 53, "SF": 878, "전쟁": 10752, "미스터리": 9648, "가족": 10751,
    "애니메이션": 16, "다큐멘터리": 99, "역사": 36, "뮤지컬": 10402, "서부극(웨스턴)": 37,
    # 2026-12-10 실제 수집에서 나온 이름 중 뜻이 같은 TMDB 장르가 있는 것
    "공포": 27, "느와르": 80, "무협": 28, "활극": 28, "시대극/사극": 36, "뮤직": 10402,
    "군사": 10752, "반공/분단": 10752, "아동": 10751,
}
# 계몽·사회·문예·인권·종교·지역·옴니버스·인물·전기·재난·스포츠·청춘영화 등은 맞는 TMDB 장르가 없어 넣지 않는다 (요약에 남김)
MAIN_OTT = {"netflix", "disney plus", "wavve", "tving", "watcha", "coupang play", "apple tv plus", "amazon prime video"}
OFFER_TYPES = ("flatrate", "rent", "buy", "free", "ads")


def has_hangul(s):
    return bool(re.search(r"[가-힣]", s or ""))


class Contents:
    def __init__(self, cur, raw):
        self.cur, self.raw = cur, raw
        self.stats = {"sources": 0, "matched": 0, "multiple": 0, "not_found": 0, "manual": 0,
                      "content_new": 0, "content_upd": 0, "cast": 0, "providers": 0}
        self.unmapped_genres = set()
        self.genres_done = set()
        cur.execute("SELECT content_id, tmdb_type, tmdb_id, kmdb_id FROM content")
        self.tmdb_map, self.kmdb_map, self.title_only = {}, {}, set()
        self.pinned = {}     # content_id -> (작품 키, kmdb DOCID): manual 출처가 가리키는 작품을 계속 갱신하려고
        for cid, tt, tid, kid in cur.fetchall():
            if tid:
                self.tmdb_map[(tt, tid)] = cid
            if kid:
                self.kmdb_map[kid] = cid
            if not tid and not kid:
                self.title_only.add(cid)
            if tid:
                self.pinned[cid] = (("tmdb", tt, tid), kid)
            elif kid:
                self.pinned[cid] = (("kmdb", kid), kid)
        cur.execute("SELECT source, source_ref, content_id, match_status FROM content_source")
        self.src_map = {(s, r): (cid, st) for s, r, cid, st in cur.fetchall()}
        cur.execute("SELECT genre_id FROM genre")
        self.genres_done = {g for (g,) in cur.fetchall()}

    # ---------------------------------------------------------------- 원본 읽기
    def _sources(self):
        """[(source, ref, title, year, content_type, media)] — 출처별 작품 1건씩."""
        out = []
        for d in self.raw.raw_kcisa.aggregate([
                {"$match": {"payload.미디어타입": {"$in": list(KCISA_TYPES)}}},
                {"$group": {"_id": {"t": "$payload.제목", "m": "$payload.미디어타입"}}}]):
            title = (d["_id"]["t"] or "").strip()
            if title:
                out.append(("kcisa", kcisa_ref(d["_id"]["m"], title), title, None, d["_id"]["m"], KCISA_TYPES[d["_id"]["m"]]))
        for d in self.raw.raw_kofa.aggregate([
                {"$group": {"_id": "$payload.영화작품코드", "t": {"$first": "$payload.작품명"}, "y": {"$first": "$payload.제작연도"}}}]):
            code = (d["_id"] or "").strip()
            if code:
                out.append(("kofa", code, (d["t"] or "").strip(), to_int(d["y"], 1900, 2100), "movie", "movie"))
        out.sort(key=lambda s: (s[0], s[1], s[4]))   # Mongo 집계 순서는 매번 달라서, 다시 돌려도 같은 결과가 나오게 정렬
        seen, uniq = set(), []
        for s in out:                       # content_source PK (source, source_ref) 중복 제거 (같은 제목이 drama·show 둘 다인 경우)
            if (s[0], s[1]) not in seen:
                seen.add((s[0], s[1]))
                uniq.append(s)
        return uniq

    # ---------------------------------------------------------------- 1) 매칭
    def resolve(self):
        searches = {d["_id"]: d["payload"] for d in self.raw.raw_tmdb_search.find({}, {"payload.results": 1})}
        fields = {f"payload.{k}": 1 for k in ("DOCID", "title", "prodYear", "nation", "repRlsDate", "directors",
                                                 "plots", "runtime", "posters", "genre", "staffs")}
        self.kmdb = {d["payload"]["DOCID"]: d["payload"] for d in self.raw.raw_kmdb.find({}, fields) if d.get("payload", {}).get("DOCID")}
        kmdb_list = list(self.kmdb.values())
        log.info("원본: TMDB 검색 %d, KMDb %d", len(searches), len(self.kmdb))

        groups = {}      # key -> {"type", "title", "year", "kmdb", "sources": [...]}
        rows = []        # content_source 행 (key 는 나중에 content_id 로)
        for source, ref, title, year, ctype, media in self._sources():
            self.stats["sources"] += 1
            prev = self.src_map.get((source, ref))
            if prev and prev[1] == "manual":
                # 사람이 고정한 연결은 그대로 둔다. 다만 그 작품이 TMDB·KMDb 작품이면 그 키로 묶어서
                # 포스터·줄거리 등 내용은 계속 갱신되게 한다 (manual 만 붙은 작품도 빈 칸이 안 생기게).
                self.stats["manual"] += 1
                pin = self.pinned.get(prev[0])
                if pin:
                    g = groups.setdefault(pin[0], {"type": ctype, "title": title, "year": year, "kmdb": None, "sources": []})
                    if pin[1] and not g["kmdb"]:
                        g["kmdb"] = self.kmdb.get(pin[1])
                    g["sources"].append((source, ref))
                continue
            doc, used, names = find_search(searches, media, title, year)
            status, hit, note, season = "not_found", None, "검색 결과에 제목이 맞는 한국어 작품 없음", None
            if doc:
                status, hit, note = pick(doc.get("results", []), names, year, exclude_kids=ctype in ("drama", "show"))
                season = season_of(title, used) if hit else None
            self.stats[status] += 1
            kdoc = None
            if ctype == "movie":
                if source == "kofa":
                    kdoc = self.kmdb.get(ref)
                else:
                    tyear = None
                    if hit:
                        d = hit.get("release_date") or ""
                        tyear = int(d[:4]) if d[:4].isdigit() else None
                    kdoc = pick_kmdb(kmdb_list, title, tyear)
            if hit:
                key = ("tmdb", media, int(hit["id"]))
            elif kdoc:
                key = ("kmdb", kdoc["DOCID"])
                note += " → KMDb 작품으로 생성"
            else:
                key = ("title", source, ref)
            g = groups.setdefault(key, {"type": ctype, "title": title, "year": year, "kmdb": None, "sources": []})
            if kdoc and not g["kmdb"]:
                g["kmdb"] = kdoc
            g["sources"].append((source, ref))
            rows.append({"key": key, "source": source, "ref": ref, "title": title, "year": year,
                         "season": season, "status": status, "note": note})
        self.groups, self.source_rows = groups, rows
        log.info("매칭: 출처 %d (matched %d, multiple %d, not_found %d, manual 유지 %d) → 작품 %d",
                 self.stats["sources"], self.stats["matched"], self.stats["multiple"], self.stats["not_found"],
                 self.stats["manual"], len(groups))

    # ---------------------------------------------------------------- 2) 작품 행
    def _existing_id(self, key, g, used_kmdb):
        cid = None
        if key[0] == "tmdb":
            cid = self.tmdb_map.get((key[1], key[2]))
        if cid is None and g["kmdb"] and g["kmdb"]["DOCID"] not in used_kmdb:
            cid = self.kmdb_map.get(g["kmdb"]["DOCID"])
        if cid is None:                      # 예전엔 제목만이던 작품이 이번에 TMDB·KMDb와 이어진 경우 그 행을 살린다
            for s in g["sources"]:
                prev = self.src_map.get(s)
                if prev and prev[0] in self.title_only:
                    return prev[0]
        return cid

    def _tmdb_fields(self, media, d):
        movie = media == "movie"
        date = to_date(d.get("release_date") if movie else d.get("first_air_date"))
        if movie:
            runtime = d.get("runtime")
        else:
            runtime = (d.get("episode_run_time") or [None])[0] or (d.get("last_episode_to_air") or {}).get("runtime")
        crew = (d.get("credits") or {}).get("crew") or []
        director = next((c["name"] for c in crew if c.get("job") == "Director"), None)
        if not movie and d.get("created_by"):
            director = d["created_by"][0].get("name") or director
        vids = [v for v in (d.get("videos") or {}).get("results") or [] if v.get("site") == "YouTube" and v.get("key")]
        vids.sort(key=lambda v: v.get("published_at") or "", reverse=True)
        trailer = (next((v for v in vids if v.get("type") == "Trailer" and v.get("official")), None)
                   or next((v for v in vids if v.get("type") == "Trailer"), None)
                   or next((v for v in vids if v.get("type") == "Teaser"), None))
        return {
            "title": cut(clean(d.get("title") if movie else d.get("name")), 200),
            "original_title": cut(clean(d.get("original_title") if movie else d.get("original_name")), 200),
            "release_year": int(date[:4]) if date else None, "release_date": date,
            "director": cut(director, 100), "overview": clean(d.get("overview")),
            "runtime": to_int(runtime, 1), "number_of_seasons": None if movie else to_int(d.get("number_of_seasons"), 0),
            "poster_path": cut(d.get("poster_path"), 200), "backdrop_path": cut(d.get("backdrop_path"), 200),
            "trailer_key": cut(trailer["key"], 20) if trailer else None,
            "vote_average": d.get("vote_average"), "popularity": d.get("popularity"),
            "tmdb_type": media, "tmdb_id": int(d["id"]),
        }

    @staticmethod
    def _kmdb_fields(k):
        directors = (k.get("directors") or {}).get("director") or []
        plot = next((p.get("plotText") for p in (k.get("plots") or {}).get("plot") or [] if p.get("plotLang") == "한국어"), None)
        return {
            "title": cut(clean_kmdb_title(k.get("title")) or None, 200),
            "release_year": to_int(k.get("prodYear"), 1900, 2100), "release_date": to_date(k.get("repRlsDate")),
            "director": cut(clean(directors[0].get("directorNm")) if directors else None, 100),
            "overview": clean(plot), "runtime": to_int(k.get("runtime"), 1),
            "kmdb_poster_url": cut(clean((k.get("posters") or "").split("|")[0]), 300), "kmdb_id": k["DOCID"],
        }

    def _ensure_genre(self, gid, name):
        if gid in self.genres_done:
            return
        self.cur.execute("INSERT INTO genre (genre_id, name) VALUES (%s,%s) ON DUPLICATE KEY UPDATE name=VALUES(name)",
                         (gid, cut(name, 50)))
        self.genres_done.add(gid)

    def _person(self, tmdb_id=None, kmdb_id=None, name=None, profile=None):
        if tmdb_id:
            self.cur.execute("INSERT INTO person (tmdb_person_id, name, profile_path) VALUES (%s,%s,%s) "
                             "ON DUPLICATE KEY UPDATE name=VALUES(name), profile_path=VALUES(profile_path), "
                             "person_id=LAST_INSERT_ID(person_id)", (tmdb_id, cut(name, 100), cut(profile, 200)))
            return self.cur.lastrowid
        if kmdb_id:
            self.cur.execute("INSERT INTO person (kmdb_person_id, name) VALUES (%s,%s) "
                             "ON DUPLICATE KEY UPDATE name=VALUES(name), person_id=LAST_INSERT_ID(person_id)",
                             (kmdb_id, cut(name, 100)))
            return self.cur.lastrowid
        # 키 없는 KMDb 배우: 이름이 같은 '키 없는 사람' 행을 다시 쓴다 (다시 돌릴 때마다 행이 늘지 않게)
        self.cur.execute("SELECT person_id FROM person WHERE name=%s AND tmdb_person_id IS NULL AND kmdb_person_id IS NULL LIMIT 1",
                         (cut(name, 100),))
        r = self.cur.fetchone()
        if r:
            return r[0]
        self.cur.execute("INSERT INTO person (name) VALUES (%s)", (cut(name, 100),))
        return self.cur.lastrowid

    COLS = ("content_type", "title", "original_title", "release_year", "release_date", "director", "overview", "runtime",
            "number_of_seasons", "poster_path", "kmdb_poster_url", "backdrop_path", "trailer_key", "vote_average",
            "popularity", "tmdb_type", "tmdb_id", "kmdb_id")

    def build(self):
        used_kmdb = set()
        self.key_to_cid = {}
        for key, g in self.groups.items():
            f = {c: None for c in self.COLS}
            f["content_type"] = g["type"]
            f["title"] = cut(g["title"], 200)
            f["release_year"] = g["year"]
            tdoc = None
            if key[0] == "tmdb":
                d = self.raw.raw_tmdb_detail.find_one({"_id": f"tmdb:{key[1]}:{key[2]}"})
                if d:
                    tdoc = d["payload"]
                    f.update({k: v for k, v in self._tmdb_fields(key[1], tdoc).items() if v is not None})
                else:
                    f.update(tmdb_type=key[1], tmdb_id=key[2])
            k = g["kmdb"]
            if k and k["DOCID"] in used_kmdb:
                k = None                      # 다른 작품이 이미 이 KMDb 작품을 썼음 (uq_kmdb)
            if k:
                used_kmdb.add(k["DOCID"])
                for c, v in self._kmdb_fields(k).items():
                    if f.get(c) is None or (c == "title" and key[0] == "kmdb"):
                        f[c] = v
            cid = self._existing_id(key, g, used_kmdb - ({k["DOCID"]} if k else set()))
            for col, mp, val in (("kmdb_id", self.kmdb_map, f["kmdb_id"]), ("tmdb_id", self.tmdb_map, (f["tmdb_type"], f["tmdb_id"]))):
                other = mp.get(val) if f[col] else None
                if other is not None and other != cid:   # 다른 행이 이미 이 키를 가짐 → 유니크 키 충돌 방지 (확인용 로그)
                    log.warning("작품 키 충돌: %s=%s 는 content_id %s 가 사용 중 → 이 작품(%s)에는 넣지 않음", col, val, other, f["title"])
                    if col == "kmdb_id":
                        f["kmdb_id"] = None
                    else:
                        f["tmdb_type"] = f["tmdb_id"] = None
            vals = [f[c] for c in self.COLS]
            if cid:
                self.cur.execute("UPDATE content SET " + ", ".join(f"{c}=%s" for c in self.COLS) + " WHERE content_id=%s",
                                 vals + [cid])
                self.stats["content_upd"] += 1
            else:
                self.cur.execute(f"INSERT INTO content ({', '.join(self.COLS)}) VALUES ({', '.join(['%s'] * len(self.COLS))})", vals)
                cid = self.cur.lastrowid
                self.stats["content_new"] += 1
            if f["tmdb_id"] or f["kmdb_id"]:
                self.title_only.discard(cid)
            else:
                self.title_only.add(cid)
            if f["tmdb_id"]:
                self.tmdb_map[(f["tmdb_type"], f["tmdb_id"])] = cid
            if f["kmdb_id"]:
                self.kmdb_map[f["kmdb_id"]] = cid
            self.key_to_cid[key] = cid
            self._genres_and_cast(cid, tdoc, k)
        log.info("작품: 새로 %d, 갱신 %d, 출연 %d건", self.stats["content_new"], self.stats["content_upd"], self.stats["cast"])

    def _genres_and_cast(self, cid, tdoc, kdoc):
        gids = []
        if tdoc:
            for g in tdoc.get("genres") or []:
                name = g.get("name") if has_hangul(g.get("name")) else GENRE_KO.get(g["id"], g.get("name"))
                self._ensure_genre(g["id"], name)
                gids.append(g["id"])
        if not gids and kdoc:
            for name in [x.strip() for x in (kdoc.get("genre") or "").split(",") if x.strip()]:
                gid = KMDB_GENRE.get(name)
                if gid is None:
                    self.unmapped_genres.add(name)
                    continue
                self._ensure_genre(gid, GENRE_KO.get(gid, name))
                gids.append(gid)
        self.cur.execute("DELETE FROM content_genre WHERE content_id=%s", (cid,))
        if gids:
            self.cur.executemany("INSERT IGNORE INTO content_genre (content_id, genre_id) VALUES (%s,%s)",
                                 [(cid, g) for g in dict.fromkeys(gids)])

        cast = []
        if tdoc:
            people = sorted(((tdoc.get("credits") or {}).get("cast") or []), key=lambda c: c.get("order", 999))[:10]
            cast = [(self._person(tmdb_id=c["id"], name=c.get("name"), profile=c.get("profile_path")), c.get("character"))
                    for c in people if c.get("id") and c.get("name")]
        if not cast and kdoc:
            people = [s for s in (kdoc.get("staffs") or {}).get("staff") or [] if s.get("staffRoleGroup") == "출연"][:10]
            cast = [(self._person(kmdb_id=clean(s.get("staffId")), name=clean(s.get("staffNm"))), s.get("staffRole"))
                    for s in people if clean(s.get("staffNm"))]
        self.cur.execute("DELETE FROM content_cast WHERE content_id=%s", (cid,))
        if cast:
            self.cur.executemany("INSERT INTO content_cast (content_id, ord, person_id, character_name) VALUES (%s,%s,%s,%s)",
                                 [(cid, i, pid, cut(clean(ch), 200)) for i, (pid, ch) in enumerate(cast)])
            self.stats["cast"] += len(cast)

    # ---------------------------------------------------------------- 3) content_source
    def save_sources(self):
        data = []
        for r in self.source_rows:
            data.append((r["source"], cut(r["ref"], 200), cut(r["title"], 200), r["year"], self.key_to_cid.get(r["key"]),
                         r["season"], r["status"], cut(r["note"], 500)))
        self.cur.executemany(
            "INSERT INTO content_source (source, source_ref, source_title, source_year, content_id, season_no, match_status, match_note) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
            "source_title=VALUES(source_title), source_year=VALUES(source_year), content_id=VALUES(content_id), "
            "season_no=VALUES(season_no), match_status=VALUES(match_status), match_note=VALUES(match_note)", data)
        # manual 행은 위에서 건너뛰었으므로 그대로 남는다.
        # 이번 원본에 없는 출처(원본에서 빠졌거나 키 형식이 바뀐 것)는 manual 이 아니면 지운다.
        now = {(r["source"], cut(r["ref"], 200)) for r in self.source_rows}
        self.cur.execute("SELECT source, source_ref FROM content_source WHERE match_status <> 'manual'")
        stale = [k for k in self.cur.fetchall() if tuple(k) not in now]
        if stale:
            self.cur.executemany("DELETE FROM content_source WHERE source=%s AND source_ref=%s", stale)
            log.info("매칭표: 원본에 없는 출처 %d행 삭제", len(stale))
        self.stats["source_removed"] = len(stale)
        # 어느 출처에도 연결되지 않은 작품은 서비스에서 뺀다 (행은 남겨 찜·방문 기록 보호)
        self.cur.execute("UPDATE content c SET in_service = EXISTS (SELECT 1 FROM content_source s WHERE s.content_id = c.content_id)")
        self.cur.execute("SELECT source, source_ref, content_id, season_no FROM content_source")
        self.source_content = {(s, r): (cid, sn) for s, r, cid, sn in self.cur.fetchall()}
        return len(data)

    # ---------------------------------------------------------------- 4) OTT
    def providers(self):
        """TMDB 작품 전부: content_provider 를 작품 단위로 지우고 다시 넣는다 (KR 없으면 비움)."""
        self.cur.execute("SELECT content_id, tmdb_type, tmdb_id FROM content WHERE tmdb_id IS NOT NULL")
        targets = self.cur.fetchall()
        seen_prov = set()
        for cid, tt, tid in targets:
            d = self.raw.raw_tmdb_providers.find_one({"_id": f"tmdb_prov:{tt}:{tid}"}, {"payload.results.KR": 1, "collected_at": 1})
            if not d:
                continue                       # 아직 수집 안 됨: 기존 값 유지
            kr = ((d.get("payload") or {}).get("results") or {}).get("KR") or {}
            at = kst_naive(d.get("collected_at"))
            rows = []
            for offer in OFFER_TYPES:
                for p in kr.get(offer) or []:
                    pid = p.get("provider_id")
                    if not pid:
                        continue
                    if pid not in seen_prov:
                        name = p.get("provider_name") or str(pid)
                        self.cur.execute("INSERT INTO ott_provider (provider_id, name, logo_path, is_main) VALUES (%s,%s,%s,%s) "
                                         "ON DUPLICATE KEY UPDATE name=VALUES(name), logo_path=VALUES(logo_path)",
                                         (pid, cut(name, 50), cut(p.get("logo_path"), 200), int(name.lower() in MAIN_OTT)))
                        seen_prov.add(pid)
                    rows.append((cid, pid, offer, to_int(p.get("display_priority")), at))
            self.cur.execute("DELETE FROM content_provider WHERE content_id=%s", (cid,))
            if rows:
                self.cur.executemany("INSERT IGNORE INTO content_provider (content_id, provider_id, offer_type, display_priority, collected_at) "
                                     "VALUES (%s,%s,%s,%s,%s)", rows)
                self.stats["providers"] += len(rows)
            self.cur.execute("UPDATE content SET watch_link=%s WHERE content_id=%s", (cut(kr.get("link"), 500), cid))
        log.info("OTT: 작품 %d개 확인, 제공 %d건, 제공처 %d곳", len(targets), self.stats["providers"], len(seen_prov))
