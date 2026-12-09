// SceneSpot MongoDB 원본 저장소 초기화
// 실행: mongosh "mongodb://<계정>@mongo1:27017,mongo2:27017,mongo3:27017/?replicaSet=rs0" mongodb_init.js
//
// 규칙
//  - Kafka 토픽 1개 = 컬렉션 1개
//  - 모든 문서는 같은 껍데기: { _id, source, source_key, collected_at, payload }
//  - _id = Kafka 메시지 키 = 원본 행 키. 같은 키가 다시 오면 덮어쓴다(upsert).
//  - payload 안은 원본 CSV 행 / API 응답을 손대지 않고 그대로 둔다.

const dbRaw = db.getSiblingDB("scenespot_raw");

const envelope = {
  $jsonSchema: {
    bsonType: "object",
    required: ["_id", "source", "source_key", "collected_at", "payload"],
    properties: {
      _id:          { bsonType: "string" },
      source:       { bsonType: "string" },
      source_key:   { bsonType: "string" },
      collected_at: { bsonType: ["date", "string"] },  // Connect가 ISO 문자열로 넣을 수 있음
      payload:      { bsonType: "object" }
    }
  }
};

// 컬렉션          토픽                 _id 예시
const collections = [
  ["raw_kcisa",          "raw.csv.kcisa",       "kcisa:1"],
  ["raw_kofa",           "raw.csv.kofa",        "kofa:K17686-A-011"],
  ["raw_poi",            "raw.csv.poi",         "poi:KCMPLPO26N000000001"],
  ["raw_tmdb_search",    "raw.tmdb.search",     "tmdb_search:tv:이태원클라쓰:none"],
  ["raw_tmdb_detail",    "raw.tmdb.detail",     "tmdb:tv:96162"],
  ["raw_tmdb_providers", "raw.tmdb.providers",  "tmdb_prov:tv:96162"],
  ["raw_kmdb",           "raw.kmdb",            "kmdb:K17686"]
];

const existing = dbRaw.getCollectionNames();
for (const [name] of collections) {
  if (!existing.includes(name)) {
    dbRaw.createCollection(name, {
      validator: envelope,
      validationLevel: "moderate",
      validationAction: "error"
    });
  }
  // 정제기가 "마지막 실행 이후 들어온 문서"만 읽을 때 사용
  dbRaw[name].createIndex({ collected_at: 1 });
}

// 출처별 추가 인덱스
dbRaw.raw_kcisa.createIndex({ "payload.제목": 1 });
dbRaw.raw_kcisa.createIndex({ "payload.미디어타입": 1 });
dbRaw.raw_kofa.createIndex({ "payload.영화작품코드": 1 });
dbRaw.raw_tmdb_search.createIndex({ "query.title": 1, "query.media_type": 1 });
dbRaw.raw_tmdb_detail.createIndex({ "payload.id": 1 });
dbRaw.raw_tmdb_providers.createIndex({ "payload.id": 1 });

// ---------------------------------------------------------
// 검색용 DB (방법 A): 정제기가 MariaDB에 넣을 때 같이 만들어 둔다.
// Monstache는 이 DB만 감시해서 Elasticsearch로 보낸다. 원본(scenespot_raw)은 ES로 가지 않는다.
//   search_content  : _id = content_id (숫자 문자열). 작품 검색용 (제목, 장르, 출연진, OTT, 촬영지 수)
//   search_location : _id = location_id (숫자 문자열). 장소 검색용 (장소명, 주소, 좌표, 촬영 작품)
// ---------------------------------------------------------
const dbSearch = db.getSiblingDB("scenespot_search");
const searchExisting = dbSearch.getCollectionNames();
for (const name of ["search_content", "search_location"]) {
  if (!searchExisting.includes(name)) dbSearch.createCollection(name);
}
dbSearch.search_content.createIndex({ updated_at: 1 });
dbSearch.search_location.createIndex({ updated_at: 1 });
dbSearch.search_location.createIndex({ location: "2dsphere" });   // { type: "Point", coordinates: [lng, lat] }

print("scenespot_search collections:");
printjson(dbSearch.getCollectionNames().sort());

print("scenespot_raw collections:");
printjson(dbRaw.getCollectionNames().sort());

