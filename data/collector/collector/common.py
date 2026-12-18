"""수집기 공통: 설정값 읽기, 공통 껍데기, Kafka 전송(또는 파일 출력), 로그."""
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))   # tzdata 없는 slim 이미지에서도 동작하도록 고정 오프셋
MAX_MESSAGE_BYTES = 1_000_000        # Kafka 기본 max.request.size(1MB)보다 조금 작게. 넘으면 보내지 않고 실패로 센다

log = logging.getLogger("collector")


def setup_logging():
    logging.basicConfig(stream=sys.stdout, level=os.getenv("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s")


def env(name, default=None):
    return os.getenv(name, default)


def secret(name):
    """NAME 환경변수 또는 NAME_FILE(도커 secret 파일 경로)에서 읽는다. 값은 로그에 남기지 않는다."""
    path = os.getenv(f"{name}_FILE")
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return os.getenv(name)


def now_kst():
    return datetime.now(KST).isoformat(timespec="seconds")


def norm_title(title):
    """정규화 제목: 공백·특수문자 제거, 소문자 (DB_설계.md 3장). 한글·영문·숫자만 남는다."""
    return re.sub(r"[\W_]+", "", title or "").lower()


def envelope(_id, source, source_key, payload, query=None):
    doc = {"_id": _id, "source": source, "source_key": source_key,
           "collected_at": now_kst(), "payload": payload}
    if query is not None:
        doc["query"] = query
    return doc


class Sink:
    """메시지를 Kafka로 보낸다. DRY_RUN_FILE 이 있으면 Kafka 대신 그 파일에 한 줄씩 쓴다(로컬 확인용)."""

    def __init__(self):
        self.sent = {}       # topic -> 보낸 건수 (전송 확인 전)
        self.failed = {}     # topic -> 실패 건수
        self.dry_file = None
        self.producer = None
        dry = env("DRY_RUN_FILE")
        if dry:
            self.dry_file = open(dry, "w", encoding="utf-8")
            log.info("DRY RUN: Kafka 대신 %s 에 기록", dry)
        else:
            from confluent_kafka import Producer   # DRY RUN 때는 라이브러리 없이도 돌게 여기서 import
            self.producer = Producer({
                "bootstrap.servers": env("KAFKA_BOOTSTRAP", "kafka:9092"),
                "client.id": "scenespot-collector",
                "acks": "all",                     # replica 2대 이상 기록돼야 성공 (Kafka_정리.md 5-2)
                "enable.idempotence": True,        # 재시도로 같은 메시지가 두 번 들어가지 않게
                "compression.type": "lz4",         # TMDB 응답이 커서 압축
                "linger.ms": 50,
                "message.max.bytes": 1_048_576,
            })

    def _fail(self, topic, reason, key):
        self.failed[topic] = self.failed.get(topic, 0) + 1
        log.error("전송 실패 topic=%s key=%s reason=%s", topic, key, reason)

    def _on_delivery(self, err, msg):
        if err is not None:
            self._fail(msg.topic(), err, msg.key().decode("utf-8", "replace"))

    def send(self, topic, doc):
        key = doc["_id"]
        value = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(value) > MAX_MESSAGE_BYTES:
            self._fail(topic, f"too large {len(value)} bytes", key)
            return
        self.sent[topic] = self.sent.get(topic, 0) + 1
        if self.dry_file:
            self.dry_file.write(json.dumps({"topic": topic, "key": key, "value": doc}, ensure_ascii=False) + "\n")
            return
        while True:
            try:
                self.producer.produce(topic, key=key.encode("utf-8"), value=value, on_delivery=self._on_delivery)
                break
            except BufferError:            # 내부 큐가 차면 전송이 진행되도록 잠깐 기다렸다 다시
                self.producer.poll(0.5)
        self.producer.poll(0)

    def close(self):
        """남은 메시지를 모두 보낸다. 끝내 못 보낸 건수를 돌려준다."""
        if self.dry_file:
            self.dry_file.close()
            return 0
        left = self.producer.flush(120)
        if left:
            log.error("flush 후에도 %d건 미전송", left)
        return left
