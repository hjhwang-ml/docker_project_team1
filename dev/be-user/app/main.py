"""be-user: 회원·찜·추천·방문인증 API.

- 쓰기는 MARIADB_HOST(스웜에서는 master), 읽기는 MARIADB_READ_HOST(slave).
  단, 방금 쓴 내용을 바로 다시 읽는 곳(가입 직후 조회 등)은 복제 지연을 피하려고 master에서 읽는다.
- 로그인 상태는 JWT를 HttpOnly 쿠키에 담아 유지한다(세션 저장소 없음 → Valkey는 캐시 전용 유지).
- 테이블: 수집 파트 스키마 app_users, wishlist_location, location_visit, location(+region_sgg)
  (SQL 근거: data 파트 '백엔드 연동 안내서' 3-2, test 서버 MariaDB 에서 실행 확인)
"""
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Path, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from scenespot_common import ID_PATTERN
from scenespot_common.app import client_ip, create_app
from scenespot_common.settings import env, env_bool, env_int

KST = timezone(timedelta(hours=9))   # 한국시간 (tzdata 없이도 동작)

app = create_app("be-user", {"mariadb", "valkey"})

JWT_SECRET = env("JWT_SECRET", required=True)
TOKEN_HOURS = env_int("TOKEN_HOURS", 12)
COOKIE = "ss_token"
COOKIE_SECURE = env_bool("COOKIE_SECURE", False)   # HTTPS(HAProxy TLS) 적용 후 true
VISIT_RADIUS_M = env_int("VISIT_RADIUS_M", 300)
LOGIN_MAX_TRY = env_int("LOGIN_MAX_TRY", 10)       # IP당 10분에 10번
TTL_RECO = 600

# Argon2id. OWASP 권장 최소값(m=19MiB, t=2, p=1).
# 라이브러리 기본값(64MiB)은 동시 로그인 몇 건만으로 컨테이너 메모리 상한(256MB)을 넘길 수 있어 낮췄다.
hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
# 없는 이메일로 로그인해도 해시 검증 시간만큼 걸리게 해서, 응답 시간으로 가입 여부를 알아내지 못하게 한다.
DUMMY_HASH = hasher.hash("dummy-password-for-timing")

LocationId = Annotated[str, Path(pattern=ID_PATTERN, examples=["52"])]

# 장소 목록 공통 컬럼 (시도는 region_sgg 에서. 주소를 못 찾은 장소는 NULL → LEFT JOIN)
LOC_COLS = ("l.location_id AS id, l.name, COALESCE(l.address_road, l.address_jibun) AS address, "
            "r.sido_short AS region, CAST(l.lat AS DOUBLE) AS lat, CAST(l.lng AS DOUBLE) AS lng")


# ---- 공통 ----------------------------------------------------------------
async def rw_rows(req: Request, sql: str, **params) -> list[dict]:
    async with req.app.state.stores.db_rw.begin() as conn:
        res = await conn.execute(text(sql), params)
        return [dict(r._mapping) for r in res] if res.returns_rows else []


async def ro_rows(req: Request, sql: str, **params) -> list[dict]:
    async with req.app.state.stores.db_ro.connect() as conn:
        res = await conn.execute(text(sql), params)
        return [dict(r._mapping) for r in res]


def issue_cookie(resp: Response, user_id: int, nickname: str) -> None:
    now = int(time.time())
    token = jwt.encode({"sub": str(user_id), "nick": nickname, "iat": now, "exp": now + TOKEN_HOURS * 3600},
                       JWT_SECRET, algorithm="HS256")
    # HttpOnly: 자바스크립트가 토큰을 읽을 수 없어 XSS로 토큰이 새지 않는다(localStorage 대비 장점).
    # SameSite=Lax: 다른 사이트에서 보낸 POST/PUT/DELETE에는 쿠키가 실리지 않아 CSRF를 막는다.
    resp.set_cookie(COOKIE, token, max_age=TOKEN_HOURS * 3600, httponly=True, samesite="lax",
                    secure=COOKIE_SECURE, path="/api/")


async def current_user(req: Request) -> int:
    token = req.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "로그인이 필요합니다")
    try:
        return int(jwt.decode(token, JWT_SECRET, algorithms=["HS256"])["sub"])
    except jwt.PyJWTError:
        raise HTTPException(401, "로그인이 만료되었습니다")


User = Annotated[int, Depends(current_user)]


async def location_or_404(req: Request, location_id: str) -> dict:
    found = await ro_rows(req, "SELECT location_id AS id, name, CAST(lat AS DOUBLE) AS lat, "
                               "CAST(lng AS DOUBLE) AS lng FROM location WHERE location_id = :id", id=location_id)
    if not found:
        raise HTTPException(404, "장소를 찾을 수 없습니다")
    return found[0]


# ---- 10~12. 가입·로그인·로그아웃 -------------------------------------------
class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    nickname: str = Field(min_length=2, max_length=20)
    # 취향: 장르는 필수(1~5개), 구독 OTT 는 선택. 추천(같은 장르 촬영지)과 OTT 표시에 쓴다
    genre_ids: list[int] = Field(min_length=1, max_length=5)
    ott_ids: list[int] = Field(default_factory=list, max_length=10)


SIGNUP_MIN_GENRE_CONTENTS = 20   # 작품이 이만큼 이상 있는 장르만 가입 화면에 보여 준다 (TV 영화·서부처럼 거의 없는 장르 제외)


def in_params(prefix: str, values) -> tuple[str, dict]:
    """IN (...) 바인딩: [3, 5] → (':g0, :g1', {'g0': 3, 'g1': 5})"""
    names = {f"{prefix}{i}": v for i, v in enumerate(values)}
    return ", ".join(":" + k for k in names), names


@app.get("/api/v1/auth/options", summary="회원가입 취향 선택지 (장르·OTT)")
async def signup_options(req: Request):
    async def load():
        genres = await ro_rows(req, """
            SELECT g.genre_id AS id, g.name FROM genre g JOIN content_genre cg USING (genre_id)
            GROUP BY g.genre_id HAVING COUNT(*) >= :n ORDER BY COUNT(*) DESC""", n=SIGNUP_MIN_GENRE_CONTENTS)
        otts = await ro_rows(req, "SELECT provider_id AS id, name, logo_path FROM ott_provider "
                                  "WHERE is_main = 1 ORDER BY name")
        return {"genres": genres, "otts": otts}
    return await req.app.state.cache.get_or_load("options", "signup", 3600, load)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


@app.post("/api/v1/auth/signup", status_code=201, summary="회원가입 (가입 후 바로 로그인)")
async def signup(req: Request, body: SignupIn, resp: Response):
    genre_ids, ott_ids = sorted(set(body.genre_ids)), sorted(set(body.ott_ids))
    # 없는 번호로 FK 오류가 나면 '이미 가입된 이메일'과 구분이 안 되므로 먼저 확인한다
    ph, prm = in_params("g", genre_ids)
    if (await ro_rows(req, f"SELECT COUNT(*) AS n FROM genre WHERE genre_id IN ({ph})", **prm))[0]["n"] != len(genre_ids):
        raise HTTPException(422, "알 수 없는 장르가 있습니다")
    if ott_ids:
        ph, prm = in_params("o", ott_ids)
        if (await ro_rows(req, f"SELECT COUNT(*) AS n FROM ott_provider WHERE provider_id IN ({ph})",
                          **prm))[0]["n"] != len(ott_ids):
            raise HTTPException(422, "알 수 없는 OTT가 있습니다")

    pw_hash = await run_in_threadpool(hasher.hash, body.password)   # 해시는 CPU 작업이라 이벤트 루프를 막지 않게
    try:
        # 회원·장르·OTT 를 한 트랜잭션으로: 중간에 실패하면 취향 없는 회원이 남지 않는다
        async with req.app.state.stores.db_rw.begin() as conn:
            await conn.execute(text("INSERT INTO app_users (email, password_hash, nickname) VALUES (:e, :p, :n)"),
                               {"e": body.email.lower(), "p": pw_hash, "n": body.nickname})
            uid = (await conn.execute(text("SELECT LAST_INSERT_ID()"))).scalar_one()
            await conn.execute(text("INSERT INTO user_genre (user_id, genre_id) VALUES (:u, :g)"),
                               [{"u": uid, "g": g} for g in genre_ids])
            if ott_ids:
                await conn.execute(text("INSERT INTO user_ott (user_id, provider_id) VALUES (:u, :o)"),
                                   [{"u": uid, "o": o} for o in ott_ids])
    except IntegrityError:
        raise HTTPException(409, "이미 가입된 이메일입니다")
    user = {"id": uid, "email": body.email.lower(), "nickname": body.nickname}
    issue_cookie(resp, user["id"], user["nickname"])
    return user


async def login_rate_limited(req: Request) -> bool:
    """IP당 10분에 LOGIN_MAX_TRY번까지. 비밀번호 대입 공격 방어.
    카운터가 사라져도 되는 값이라 캐시 전용 Valkey에 둬도 된다. Valkey 장애 시에는 제한을 건너뛴다."""
    ip = client_ip(req)   # X-Real-IP 는 프록시 IP 라 쓰지 않는다(scenespot_common.app.client_ip 참고)
    key = f"rl:user:login:{ip}"
    try:
        cnt = await req.app.state.stores.valkey.incr(key)
        if cnt == 1:
            await req.app.state.stores.valkey.expire(key, 600)
        return cnt > LOGIN_MAX_TRY
    except Exception:  # noqa: BLE001
        return False


@app.post("/api/v1/auth/login", summary="로그인")
async def login(req: Request, body: LoginIn, resp: Response):
    if await login_rate_limited(req):
        raise HTTPException(429, "로그인 시도가 너무 많습니다. 10분 뒤 다시 시도하세요")
    found = await ro_rows(req, "SELECT user_id AS id, email, nickname, password_hash FROM app_users "
                               "WHERE email = :e", e=body.email.lower())
    stored = found[0]["password_hash"] if found else DUMMY_HASH
    try:
        await run_in_threadpool(hasher.verify, stored, body.password)
        ok = bool(found)
    except (VerificationError, InvalidHashError):
        ok = False
    if not ok:
        # 이메일이 없는지 비밀번호가 틀렸는지 구분하지 않는다(가입 여부 노출 방지).
        raise HTTPException(401, "이메일 또는 비밀번호가 올바르지 않습니다")
    user = found[0]
    issue_cookie(resp, user["id"], user["nickname"])
    return {"id": user["id"], "email": user["email"], "nickname": user["nickname"]}


@app.post("/api/v1/auth/logout", status_code=204, summary="로그아웃")
async def logout(resp: Response):
    resp.delete_cookie(COOKIE, path="/api/")


# ---- 13. 내 정보 -----------------------------------------------------------
@app.get("/api/v1/me", summary="내 정보")
async def me(req: Request, uid: User):
    found = await ro_rows(req, """
        SELECT u.user_id AS id, u.email, u.nickname, u.signup_at AS created_at,
               (SELECT COUNT(*) FROM wishlist_location f WHERE f.user_id = u.user_id) AS favorite_count,
               (SELECT COUNT(DISTINCT v.location_id) FROM location_visit v WHERE v.user_id = u.user_id) AS visited_count
        FROM app_users u WHERE u.user_id = :id""", id=uid)
    if not found:
        raise HTTPException(401, "사용자가 없습니다")
    me = found[0]
    me["genres"] = [r["name"] for r in await ro_rows(req, """
        SELECT g.name FROM user_genre ug JOIN genre g USING (genre_id) WHERE ug.user_id = :id ORDER BY g.name""", id=uid)]
    me["otts"] = [r["name"] for r in await ro_rows(req, """
        SELECT o.name FROM user_ott uo JOIN ott_provider o USING (provider_id) WHERE uo.user_id = :id ORDER BY o.name""",
        id=uid)]
    return me


# ---- 14~16. 찜 ------------------------------------------------------------
@app.get("/api/v1/me/favorites", summary="찜한 장소 목록")
async def favorites(req: Request, uid: User):
    # 찜은 바로 반영돼야 하므로 캐시하지 않고, 방금 쓴 내용이 보이도록 쓰기 DB에서 읽는다.
    items = await rw_rows(req, f"""
        SELECT {LOC_COLS}, f.created_at,
               EXISTS (SELECT 1 FROM location_visit v
                        WHERE v.user_id = f.user_id AND v.location_id = l.location_id) AS visited
        FROM wishlist_location f
        JOIN location l ON l.location_id = f.location_id
        LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code
        WHERE f.user_id = :uid ORDER BY f.created_at DESC""", uid=uid)
    for i in items:
        i["visited"] = bool(i["visited"])
    return items


@app.put("/api/v1/me/favorites/{location_id}", status_code=204, summary="찜 추가 (여러 번 호출해도 1건)")
async def add_favorite(req: Request, uid: User, location_id: LocationId):
    await location_or_404(req, location_id)
    await rw_rows(req, "INSERT IGNORE INTO wishlist_location (user_id, location_id) VALUES (:u, :l)",
                  u=uid, l=location_id)
    await req.app.state.cache.delete("reco", uid)   # 찜이 바뀌면 추천이 달라지므로 캐시를 지운다


@app.delete("/api/v1/me/favorites/{location_id}", status_code=204, summary="찜 해제")
async def remove_favorite(req: Request, uid: User, location_id: LocationId):
    await rw_rows(req, "DELETE FROM wishlist_location WHERE user_id = :u AND location_id = :l",
                  u=uid, l=location_id)
    await req.app.state.cache.delete("reco", uid)


# ---- 17. 맞춤 추천 ---------------------------------------------------------
@app.get("/api/v1/me/recommendations", summary="사용자 기반 맞춤 추천")
async def recommendations(req: Request, uid: User):
    async def load():
        # ① 사용자 기반 협업 필터링: 나와 같은 장소를 찜한 사람들이 찜한 다른 장소를,
        #    겹치는 사람이 많은 순으로 추천한다. 별도 ML 없이 SQL 한 번으로 설명 가능한 추천을 만든다.
        items = await ro_rows(req, f"""
            SELECT {LOC_COLS}, COUNT(DISTINCT other.user_id) AS score, 'similar_users' AS reason
            FROM wishlist_location mine
            JOIN wishlist_location other ON other.location_id = mine.location_id AND other.user_id <> mine.user_id
            JOIN wishlist_location theirs ON theirs.user_id = other.user_id
            JOIN location l ON l.location_id = theirs.location_id
            LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code
            WHERE mine.user_id = :uid
              AND theirs.location_id NOT IN (SELECT location_id FROM wishlist_location WHERE user_id = :uid)
            GROUP BY l.location_id ORDER BY score DESC, l.name LIMIT 10""", uid=uid)
        if len(items) < 10:
            # ② 콜드 스타트 보완: 가입 때 고른 장르 + 찜한 장소의 작품 장르(이름 기준)와 같은 작품의 촬영지,
            #    그것도 없으면 인기 작품 촬영지. 찜이 하나도 없는 새 회원도 취향 장르로 바로 추천받는다.
            seen = {f"s{n}": i["id"] for n, i in enumerate(items)}
            not_seen = f"AND l.location_id NOT IN ({', '.join(':' + k for k in seen)})" if seen else ""
            extra = await ro_rows(req, f"""
                SELECT {LOC_COLS}, MAX(c.popularity) AS score,
                       MAX(CASE WHEN g.name IN (
                               SELECT g2.name FROM wishlist_location f
                               JOIN content_location cl2 ON cl2.location_id = f.location_id
                               JOIN content_genre cg ON cg.content_id = cl2.content_id
                               JOIN genre g2 ON g2.genre_id = cg.genre_id
                               WHERE f.user_id = :uid
                               UNION
                               SELECT g3.name FROM user_genre ug JOIN genre g3 ON g3.genre_id = ug.genre_id
                               WHERE ug.user_id = :uid) THEN 1 ELSE 0 END) AS genre_match
                FROM location l
                LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code
                JOIN content_location cl ON cl.location_id = l.location_id
                JOIN content c ON c.content_id = cl.content_id AND c.in_service = 1
                LEFT JOIN content_genre cg0 ON cg0.content_id = c.content_id
                LEFT JOIN genre g ON g.genre_id = cg0.genre_id
                WHERE l.location_id NOT IN (SELECT location_id FROM wishlist_location WHERE user_id = :uid) {not_seen}
                GROUP BY l.location_id
                ORDER BY genre_match DESC, score DESC, l.name LIMIT :n""",
                uid=uid, n=10 - len(items), **seen)
            for e in extra:
                e["reason"] = "same_genre" if e.pop("genre_match") else "popular"
            items += extra
        for i in items:
            i["score"] = float(i["score"] or 0)
        return items

    return await req.app.state.cache.get_or_load("reco", uid, TTL_RECO, load)


# ---- (선택) 방문 인증 -----------------------------------------------------
class VisitIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


def distance_m(lat1, lng1, lat2, lng2) -> float:
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@app.post("/api/v1/me/visits/{location_id}", status_code=201, summary="방문 인증 (현재 위치가 반경 안이면 기록)")
async def visit(req: Request, uid: User, location_id: LocationId, body: VisitIn):
    loc = await location_or_404(req, location_id)
    d = round(distance_m(body.lat, body.lng, loc["lat"], loc["lng"]))
    if d > VISIT_RADIUS_M:
        raise HTTPException(422, f"촬영지에서 {d}m 떨어져 있습니다. {VISIT_RADIUS_M}m 안에서 인증할 수 있습니다")
    # visit_date 는 DB 가 visited_at(NOW, KST)에서 자동 계산한다 → 같은 장소 하루 1회는 UNIQUE(uq_visit_daily)가 막음
    today = datetime.now(KST).date()   # 응답 표시용 (DB 와 같은 한국 날짜)
    try:
        await rw_rows(req, "INSERT INTO location_visit (user_id, location_id, distance_m) VALUES (:u, :l, :m)",
                      u=uid, l=location_id, m=d)
    except IntegrityError:
        raise HTTPException(409, "오늘 이미 인증한 장소입니다")
    return {"location_id": location_id, "name": loc["name"], "distance_m": d, "visit_date": str(today)}


@app.get("/api/v1/me/visits", summary="내 방문 인증 기록")
async def visits(req: Request, uid: User):
    return await rw_rows(req, """
        SELECT v.location_id, l.name, r.sido_short AS region, v.visit_date, v.distance_m
        FROM location_visit v
        JOIN location l ON l.location_id = v.location_id
        LEFT JOIN region_sgg r ON r.sgg_code = l.sgg_code
        WHERE v.user_id = :uid ORDER BY v.visited_at DESC, v.visit_id DESC LIMIT 100""", uid=uid)

