"""Valkey 캐시 도우미.

규칙
- 키 형식: cache:{서비스}:{리소스}:{식별자}  (인터페이스 계약서 규칙)
- 모든 키에 TTL을 붙인다. Valkey는 영속화를 끈 캐시 전용이라 재시작하면 비어도 된다.
- TTL에 최대 10% 무작위 값을 더한다. 같은 시각에 만든 키가 한꺼번에 만료돼서
  DB로 요청이 몰리는 것(캐시 스탬피드)을 줄이기 위해서다.
- Valkey가 죽어도 서비스는 DB에서 바로 읽어 응답한다(fail-open). 캐시는 성능 장치이지
  정합성 장치가 아니므로, 캐시 장애가 서비스 장애로 번지면 안 된다.
"""
import hashlib
import json
import logging
import random
from typing import Any, Awaitable, Callable

import valkey.asyncio as valkey
from valkey.exceptions import ValkeyError

log = logging.getLogger("cache")


def hkey(text: str) -> str:
    """검색어처럼 길이·문자를 예측할 수 없는 값은 해시해서 키에 넣는다."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


class Cache:
    def __init__(self, client: valkey.Valkey, service: str):
        self.client = client
        self.service = service

    def key(self, resource: str, ident: Any) -> str:
        return f"cache:{self.service}:{resource}:{ident}"

    async def get_or_load(self, resource: str, ident: Any, ttl: int,
                          loader: Callable[[], Awaitable[Any]]) -> Any:
        key = self.key(resource, ident)
        try:
            raw = await self.client.get(key)
            if raw is not None:
                return json.loads(raw)
        except (ValkeyError, OSError) as e:
            log.warning("cache get 실패, DB로 진행", extra={"extra_fields": {"key": key, "err": type(e).__name__}})
        value = await loader()
        # 일부 저장소가 죽어 '부분 결과'를 만든 경우 loader가 _nocache를 붙인다. 부분 결과는 캐시하지 않는다.
        if isinstance(value, dict) and value.pop("_nocache", False):
            return value
        if value is not None:
            try:
                ex = ttl + random.randint(0, max(1, ttl // 10))
                await self.client.set(key, json.dumps(value, ensure_ascii=False, default=str), ex=ex)
            except (ValkeyError, OSError) as e:
                log.warning("cache set 실패", extra={"extra_fields": {"key": key, "err": type(e).__name__}})
        return value

    async def delete(self, resource: str, ident: Any) -> None:
        try:
            await self.client.delete(self.key(resource, ident))
        except (ValkeyError, OSError):
            log.warning("cache delete 실패", extra={"extra_fields": {"key": self.key(resource, ident)}})
