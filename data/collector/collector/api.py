"""외부 API 호출: 초당 호출 수 제한, 재시도(429·5xx·연결 오류). 키가 들어간 URL은 로그에 남기지 않는다."""
import json
import logging
import threading
import time

import requests

log = logging.getLogger("collector")


class NotFound(Exception):
    pass


class Api:
    def __init__(self, name, rps, headers=None, timeout=20, retries=5):
        self.name = name
        self.interval = 1.0 / rps if rps > 0 else 0
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "scenespot-collector"})
        if headers:
            self.session.headers.update(headers)
        self._last = 0.0
        self._lock = threading.Lock()
        self.calls = 0
        self.errors = 0

    def _wait_turn(self):
        with self._lock:
            gap = self._last + self.interval - time.monotonic()
            if gap > 0:
                time.sleep(gap)
            self._last = time.monotonic()

    def get_json(self, url, params, label):
        """label: 로그용 짧은 설명 (키 없는 값만 넣는다)."""
        for attempt in range(1, self.retries + 1):
            self._wait_turn()
            self.calls += 1
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                wait = min(2 ** attempt, 30)
                log.warning("%s %s 연결 오류 (%s), %ds 후 재시도 %d/%d", self.name, label, type(e).__name__, wait, attempt, self.retries)
                time.sleep(wait)
                continue
            if r.status_code == 404:
                raise NotFound(label)
            if r.status_code == 429 or r.status_code >= 500:
                wait = int(r.headers.get("Retry-After") or min(2 ** attempt, 30))
                log.warning("%s %s HTTP %d, %ds 후 재시도 %d/%d", self.name, label, r.status_code, wait, attempt, self.retries)
                time.sleep(wait)
                continue
            if r.status_code != 200:
                self.errors += 1
                log.error("%s %s HTTP %d", self.name, label, r.status_code)
                return None
            try:
                return r.json()
            except ValueError:
                try:   # KMDb는 문자열 안에 제어 문자가 섞여 오는 경우가 있어 느슨하게 한 번 더 읽는다
                    return json.loads(r.text, strict=False)
                except ValueError:
                    self.errors += 1
                    log.error("%s %s JSON 해석 실패", self.name, label)
                    return None
        self.errors += 1
        log.error("%s %s 재시도 %d회 모두 실패", self.name, label, self.retries)
        return None
