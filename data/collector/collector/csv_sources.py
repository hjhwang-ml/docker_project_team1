"""CSV 3종 → raw.csv.kcisa / raw.csv.kofa / raw.csv.poi

payload 는 CSV 한 행을 손대지 않고 그대로 둔다 (값은 모두 문자열, 빈 칸은 ""). 해석은 정제기가 한다.
"""
import csv
import logging
import os

from .common import envelope

log = logging.getLogger("collector")

# (토픽, 파일 이름, source, 키 컬럼)
CSV_SOURCES = [
    ("raw.csv.kcisa", "kcisa.csv", "kcisa", "연번"),
    ("raw.csv.kofa", "kofa.csv", "kofa", "사건일련번호"),
    ("raw.csv.poi", "poi.csv", "poi", "ID"),
]


def read_csv(path):
    """UTF-8(BOM 포함)이면 그대로, 아니면 CP949로 읽는다 (C1: 수집기에서 UTF-8로 변환)."""
    with open(path, "rb") as f:
        head = f.read(3)
    encoding = "utf-8-sig" if head == b"\xef\xbb\xbf" else "cp949"
    with open(path, encoding=encoding, newline="") as f:
        rows = list(csv.DictReader(f))
    log.info("CSV %s: %d행 (%s)", os.path.basename(path), len(rows), encoding)
    return rows


def load_all(csv_dir):
    """{source: rows} — TMDB·KMDb 수집에도 제목 목록으로 쓴다."""
    return {source: read_csv(os.path.join(csv_dir, fname)) for _, fname, source, _ in CSV_SOURCES}


def publish(sink, data):
    for topic, _, source, key_col in CSV_SOURCES:
        seen = set()
        for row in data[source]:
            key = (row.get(key_col) or "").strip()
            if not key or key in seen:
                log.warning("%s: 키(%s) 없음 또는 중복 → 건너뜀: %r", source, key_col, key)
                continue
            seen.add(key)
            sink.send(topic, envelope(f"{source}:{key}", source, key, row))
