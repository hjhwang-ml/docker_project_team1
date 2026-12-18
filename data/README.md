# data — 데이터 수집·적재

담당 범위: 수집기, Kafka(KRaft), 정제 스크립트, DB 설계, Elasticsearch, Kafka→DB/ES sink, DB 백업·복구

## 데이터 흐름

```
수집기(TMDB 등) → Kafka → Kafka Connect(MongoDB Sink) → MongoDB
                                                         ├─ 정제기 → MariaDB(master) → slave
                                                         └─ Monstache → Elasticsearch
```

## 넣을 것 (예시 구조)

```
data/
├── collector/     수집기 소스·Dockerfile
├── kafka/         토픽·Kafka Connect 설정
├── refiner/       정제 스크립트
├── schema/        MariaDB DDL(최종), Mongo 컬렉션 설계, ES 매핑(nori)
└── backup/        백업·복구 스크립트, RTO/RPO 정리
```

## 개발 파트와 맞출 것

- 앱이 지금 쓰는 MariaDB 스키마(안)와 ES 인덱스는 [`dev/db/`](../dev/db/)에 있습니다. 최종 DDL·매핑이 정해지면 여기 `schema/`에 올리고 개발 담당에게 알려 주세요.
- ID 규칙: `{source}:{type}:{source_id}` 하나로 통일 (MariaDB PK = Mongo `_id` = ES `_id`)

- 수집 파트 DB는 작품·장소 ID를 숫자로 씁니다 (MariaDB PK = ES _id = Mongo 검색용 _id는 같은 값). Mongo 원본 _id만 README 규칙({source}:{type}:{id})을 따릅니다. - 12/9 19:56 정수호 작성

- API 키·DB 비밀번호는 올리지 않습니다. `.env.example`에 이름만 적어 주세요.
