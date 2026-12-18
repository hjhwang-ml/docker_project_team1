"""정제기 공통: 설정값, DB 연결, 로그, 작은 변환 함수."""
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone

log = logging.getLogger("refiner")
KST = timezone(timedelta(hours=9))


def setup_logging():
    logging.basicConfig(stream=sys.stdout, level=os.getenv("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s")


def env(name, default=None):
    return os.getenv(name, default)


def secret(name):
    """NAME 또는 NAME_FILE(도커 secret 경로)에서 읽는다. 값은 로그에 남기지 않는다."""
    path = os.getenv(f"{name}_FILE")
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return os.getenv(name)


def connect_mariadb():
    import pymysql
    return pymysql.connect(
        host=env("MARIADB_HOST", "mariadb"), port=int(env("MARIADB_PORT", "3306")),
        user=secret("MARIADB_USER"), password=secret("MARIADB_PASSWORD"),
        database=env("MARIADB_DATABASE", "scenespot"), charset="utf8mb4", autocommit=False)


def connect_mongo():
    from pymongo import MongoClient
    uri = secret("MONGO_URI")
    if not uri:
        raise SystemExit("MONGO_URI(또는 MONGO_URI_FILE)가 없습니다")
    return MongoClient(uri, serverSelectionTimeoutMS=15000)


def norm_title(title):
    """정규화 제목: 공백·특수문자 제거, 소문자 (수집기와 같은 규칙)."""
    return re.sub(r"[\W_]+", "", title or "").lower()


def clean(value):
    """빈 문자열·'정보없음' → None, 앞뒤 공백 제거."""
    if value is None:
        return None
    v = str(value).strip()
    return None if v in ("", "정보없음", "없음", "-") else v


def to_float(value):
    try:
        f = float(str(value).strip())
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def to_int(value, lo=0, hi=65535):
    try:
        i = int(str(value).strip())
        return i if lo <= i <= hi else None
    except (TypeError, ValueError):
        return None


def to_date(value):
    """'2020-01-31' 또는 '20200131' → '2020-01-31'. 잘못된 날짜·빈 값은 None."""
    v = re.sub(r"[^0-9]", "", str(value or ""))
    if len(v) != 8:
        return None
    try:
        return datetime.strptime(v, "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def kst_naive(iso):
    """수집 시각(ISO 문자열) → MariaDB DATETIME 값. 모든 서비스가 TZ=Asia/Seoul 이라 DB 시각도 한국시간으로 맞춘다."""
    try:
        dt = datetime.fromisoformat(str(iso))
    except ValueError:
        return datetime.now(KST).replace(tzinfo=None)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST).replace(tzinfo=None)


def cut(value, n):
    return None if value is None else str(value)[:n]
