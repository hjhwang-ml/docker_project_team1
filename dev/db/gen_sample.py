"""테스트용 샘플 데이터 생성기.

수집·정제 파이프라인이 붙기 전에 프론트·백엔드를 시험하려고 만든 데이터다.
- source를 'sample'로 둬서 나중에 들어올 진짜 데이터(tmdb:..., kcisa:...)와 ID가 겹치지 않는다.
- 작품·장소 이름은 실제지만 좌표는 근사값이고, 장면 설명은 시험용 문구다. 발표·시연에는 실제 데이터를 쓴다.
- 같은 데이터를 MariaDB(정제), Mongo(원본 봉투 형식), ES(Monstache가 만들 형태)로 동시에 만든다.

실행: python3 db/gen_sample.py  → db/mariadb/02_sample.sql, db/mongo/sample.js, db/es/sample.ndjson
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
NOW = "2026-12-08T00:00:00Z"

CONTENTS = [
    # id, type, title, original, year-date, popularity, genres, overview
    ("sample:tv:1", "tv", "도깨비", "쓸쓸하고 찬란하神 - 도깨비", "2016-12-02", 95.0, ["판타지", "로맨스", "드라마"],
     "불멸의 삶을 끝내기 위해 인간 신부가 필요한 도깨비와 기억을 잃은 저승사자의 이야기."),
    ("sample:tv:2", "tv", "사랑의 불시착", "사랑의 불시착", "2019-12-14", 90.0, ["로맨스", "코미디", "드라마"],
     "패러글라이딩 사고로 북한에 불시착한 재벌 상속녀와 북한 장교의 이야기."),
    ("sample:tv:3", "tv", "이태원 클라쓰", "이태원 클라쓰", "2020-01-31", 80.0, ["드라마"],
     "이태원 작은 거리에서 창업에 도전하는 청년들의 이야기."),
    ("sample:tv:4", "tv", "미스터 션샤인", "미스터 션샤인", "2018-07-07", 70.0, ["시대극", "로맨스", "드라마"],
     "신미양요 때 미국으로 건너간 소년이 미국 군인이 되어 조선으로 돌아오며 벌어지는 이야기."),
    ("sample:movie:5", "movie", "기생충", "기생충", "2019-05-30", 99.0, ["스릴러", "드라마", "코미디"],
     "전원 백수인 기택네 장남이 고액 과외 면접을 위해 박사장네 집에 발을 들이며 시작되는 이야기."),
    ("sample:tv:6", "tv", "동백꽃 필 무렵", "동백꽃 필 무렵", "2019-09-18", 75.0, ["로맨스", "코미디", "스릴러"],
     "편견에 갇힌 동백과 그를 응원하는 순박한 청년 용식의 이야기."),
    ("sample:tv:7", "tv", "갯마을 차차차", "갯마을 차차차", "2021-08-28", 85.0, ["로맨스", "코미디"],
     "바닷가 마을 공진에 내려온 치과의사와 동네 만능 백수의 이야기."),
    ("sample:movie:8", "movie", "올드보이", "올드보이", "2003-11-21", 60.0, ["스릴러", "액션"],
     "15년 동안 이유도 모른 채 갇혀 있던 남자가 풀려난 뒤 5일 동안 벌이는 추적."),
]

LOCATIONS = [
    # id, name, address, region, sigungu, lat, lng, description
    ("sample:location:1", "영진해변 방파제", "강원 강릉시 주문진읍 해안로 1609", "강원", "강릉시", 37.8920, 128.8267,
     "바다를 배경으로 한 방파제. 꽃다발 장면 재현 사진을 많이 찍는다."),
    ("sample:location:2", "배다리 헌책방거리", "인천 동구 금곡로 일대", "인천", "동구", 37.4753, 126.6362,
     "오래된 헌책방이 모여 있는 거리."),
    ("sample:location:3", "비내섬", "충북 충주시 앙성면 조천리", "충북", "충주시", 37.0890, 127.8090,
     "남한강의 넓은 갈대밭 섬."),
    ("sample:location:4", "녹사평 육교", "서울 용산구 녹사평대로 일대", "서울", "용산구", 37.5345, 126.9870,
     "이태원 방향 도로가 내려다보이는 육교."),
    ("sample:location:5", "이태원 거리", "서울 용산구 이태원로 일대", "서울", "용산구", 37.5340, 126.9945,
     "식당과 가게가 늘어선 거리."),
    ("sample:location:6", "선샤인 스튜디오", "충남 논산시 연무읍 봉황로 102", "충남", "논산시", 36.1295, 127.1000,
     "근대 거리 세트장."),
    ("sample:location:7", "돼지쌀슈퍼", "서울 마포구 손기정로 일대", "서울", "마포구", 37.5540, 126.9550,
     "동네 골목의 작은 슈퍼."),
    ("sample:location:8", "자하문 터널 계단", "서울 종로구 자하문로 일대", "서울", "종로구", 37.5900, 126.9680,
     "비 오는 밤 장면으로 알려진 계단."),
    ("sample:location:9", "구룡포 일본인가옥거리", "경북 포항시 남구 구룡포읍 구룡포길 일대", "경북", "포항시", 35.9890, 129.5560,
     "근대 건물이 남아 있는 골목."),
    ("sample:location:10", "청하공진시장", "경북 포항시 북구 청하면 청하로 일대", "경북", "포항시", 36.1980, 129.3430,
     "작은 전통시장."),
    ("sample:location:11", "청진리 해변", "경북 포항시 북구 청하면 청진리", "경북", "포항시", 36.1960, 129.3720,
     "작은 어촌 마을 앞 해변."),
    ("sample:location:12", "영진해변 백사장", "강원 강릉시 주문진읍 영진리", "강원", "강릉시", 37.8935, 128.8250,
     "방파제 옆 백사장."),
    ("sample:location:13", "부산 장산마을 골목", "부산 해운대구 일대", "부산", "해운대구", 35.1700, 129.1750,
     "오르막 골목 (시험용 장소)."),
]

# 장소 분류·운영시간(시험용). 실제 가게의 영업시간·전화번호는 지어내지 않고 비워 둔다.
LOC_EXTRA = {
    "sample:location:1": ("명소", "상시 개방"), "sample:location:2": ("거리", None),
    "sample:location:3": ("명소", "상시 개방"), "sample:location:4": ("명소", "상시 개방"),
    "sample:location:5": ("거리", None), "sample:location:6": ("세트장", None),
    "sample:location:7": ("가게", None), "sample:location:8": ("명소", "상시 개방"),
    "sample:location:9": ("거리", None), "sample:location:10": ("시장", None),
    "sample:location:11": ("명소", "상시 개방"), "sample:location:12": ("명소", "상시 개방"),
    "sample:location:13": ("거리", None),
}

# 등장 회차(시험용 값). 영화는 None.
EPISODES = {
    ("sample:tv:1", "sample:location:1"): "1", ("sample:tv:1", "sample:location:12"): "1,2",
    ("sample:tv:1", "sample:location:2"): "3", ("sample:tv:2", "sample:location:3"): "1,2",
    ("sample:tv:3", "sample:location:4"): "2,3,4,6", ("sample:tv:3", "sample:location:5"): "1,2",
    ("sample:tv:4", "sample:location:6"): "1,5", ("sample:tv:6", "sample:location:9"): "1",
    ("sample:tv:7", "sample:location:10"): "1,3", ("sample:tv:7", "sample:location:11"): "2",
}

LINKS = [
    ("sample:tv:1", "sample:location:1", "방파제 장면"),
    ("sample:tv:1", "sample:location:12", "해변 산책 장면"),
    ("sample:tv:1", "sample:location:2", "헌책방 거리 장면"),
    ("sample:tv:2", "sample:location:3", "마을 들판 장면"),
    ("sample:tv:3", "sample:location:4", "육교 장면"),
    ("sample:tv:3", "sample:location:5", "가게 거리 장면"),
    ("sample:tv:4", "sample:location:6", "근대 거리 장면"),
    ("sample:movie:5", "sample:location:7", "골목 슈퍼 장면"),
    ("sample:movie:5", "sample:location:8", "빗속 계단 장면"),
    ("sample:tv:6", "sample:location:9", "골목 장면"),
    ("sample:tv:7", "sample:location:10", "시장 장면"),
    ("sample:tv:7", "sample:location:11", "바닷가 장면"),
    ("sample:movie:8", "sample:location:13", "골목 추적 장면"),
]


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''") + "'"


def ott(title):
    # 실제 제공 여부를 단정하지 않으려고 '검색 링크'만 넣는다. 실제 값은 TMDB watch/providers에서 정제한다.
    from urllib.parse import quote
    return json.dumps([{"name": "Netflix에서 찾기", "url": f"https://www.netflix.com/search?q={quote(title)}"},
                       {"name": "TVING에서 찾기", "url": f"https://www.tving.com/search?keyword={quote(title)}"}],
                      ensure_ascii=False)


def titles_for(loc_id):
    by_id = {c[0]: c[2] for c in CONTENTS}
    return ", ".join(by_id[c] for c, l, _ in LINKS if l == loc_id)


def main():
    sql = ["-- 테스트용 샘플 데이터 (gen_sample.py로 생성). 다시 넣어도 중복되지 않게 ON DUPLICATE KEY UPDATE를 쓴다.\n-- REPLACE는 DELETE 후 INSERT라서 FK CASCADE로 사용자 찜·방문 기록까지 지워지므로 쓰지 않는다.",
           "SET NAMES utf8mb4;"]
    for cid, typ, title, orig, date, pop, genres, ov in CONTENTS:
        sql.append(f"INSERT INTO contents (id,type,title,original_title,overview,poster_url,release_date,popularity,ott_providers) "
                   f"VALUES ({q(cid)},{q(typ)},{q(title)},{q(orig)},{q(ov)},NULL,{q(date)},{pop},{q(ott(title))}) "
                   f"ON DUPLICATE KEY UPDATE title=VALUES(title), overview=VALUES(overview), popularity=VALUES(popularity), "
                   f"ott_providers=VALUES(ott_providers);")
        for g in genres:
            sql.append(f"INSERT IGNORE INTO content_genres VALUES ({q(cid)},{q(g)});")
    for lid, name, addr, region, sgg, lat, lng, desc in LOCATIONS:
        cat, hours = LOC_EXTRA.get(lid, (None, None))
        sql.append(f"INSERT INTO locations (id,name,address,region,sigungu,lat,lng,description,category,opening_hours) "
                   f"VALUES ({q(lid)},{q(name)},{q(addr)},{q(region)},{q(sgg)},{lat},{lng},{q(desc)},{q(cat)},{q(hours)}) "
                   f"ON DUPLICATE KEY UPDATE name=VALUES(name), address=VALUES(address), lat=VALUES(lat), lng=VALUES(lng), "
                   f"category=VALUES(category), opening_hours=VALUES(opening_hours);")
    for cid, lid, scene in LINKS:
        ep = EPISODES.get((cid, lid))
        sql.append(f"INSERT INTO content_locations (content_id,location_id,scene,episodes) VALUES ({q(cid)},{q(lid)},{q(scene)},{q(ep)}) "
                   f"ON DUPLICATE KEY UPDATE scene=VALUES(scene), episodes=VALUES(episodes);")
    (HERE / "mariadb/02_sample.sql").write_text("\n".join(sql) + "\n", encoding="utf-8")

    raw_contents, raw_locations = [], []
    for cid, typ, title, orig, date, pop, genres, ov in CONTENTS:
        source, _, sid = cid.split(":")
        key = "title" if typ == "movie" else "name"
        raw_contents.append({
            "_id": cid, "schema_version": 1, "source": source, "type": typ, "source_id": sid, "collected_at": NOW,
            "payload": {key: title, f"original_{key}": orig, "overview": ov, "popularity": pop,
                        "genres": [{"name": g} for g in genres],
                        "credits": {"cast": [{"name": "배우 A", "character": "주인공"},
                                             {"name": "배우 B", "character": "상대역"}]},
                        "videos": {"results": []}},
        })
    for lid, name, addr, region, sgg, lat, lng, desc in LOCATIONS:
        source, typ, sid = lid.split(":")
        raw_locations.append({
            "_id": lid, "schema_version": 1, "source": source, "type": typ, "source_id": sid, "collected_at": NOW,
            "payload": {"name": name, "address": addr, "region": region, "lat": lat, "lng": lng,
                        "title": titles_for(lid)},
        })

    js = ["// 테스트용 샘플 원본 (gen_sample.py로 생성). mongosh로 실행한다.",
          "const d = db.getSiblingDB(process.env.MONGO_DB || 'scenespot');"]
    for coll, docs in (("raw_contents", raw_contents), ("raw_locations", raw_locations)):
        for doc in docs:
            js.append(f"d.{coll}.replaceOne({{_id: {json.dumps(doc['_id'])}}}, "
                      f"{json.dumps(doc, ensure_ascii=False)}, {{upsert: true}});")
    js.append("print('raw_contents=' + d.raw_contents.countDocuments() + ' raw_locations=' + d.raw_locations.countDocuments());")
    (HERE / "mongo/sample.js").write_text("\n".join(js) + "\n", encoding="utf-8")

    # Monstache가 하는 일을 흉내 낸다: _id는 ES 문서 ID로, 나머지는 _source로.
    nd = []
    for index, docs in (("contents_v1", raw_contents), ("locations_v1", raw_locations)):
        for doc in docs:
            src = {k: v for k, v in doc.items() if k != "_id"}
            nd.append(json.dumps({"index": {"_index": index, "_id": doc["_id"]}}))
            nd.append(json.dumps(src, ensure_ascii=False))
    (HERE / "es/sample.ndjson").write_text("\n".join(nd) + "\n", encoding="utf-8")
    print(f"contents={len(CONTENTS)} locations={len(LOCATIONS)} links={len(LINKS)}")


if __name__ == "__main__":
    main()
