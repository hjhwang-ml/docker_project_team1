"""저장소 연결.

서비스마다 필요한 저장소만 연다(be-search는 ES와 Valkey만, be-content는 MariaDB·Mongo·Valkey 등).
드라이버도 필요한 서비스 이미지에만 설치하므로 import는 함수 안에서 한다.

모든 클라이언트는 '처음 쓸 때' 연결한다. 그래서 DB가 아직 안 떠 있어도 컨테이너는 정상 기동하고,
DB가 올라오면 다음 요청부터 자동으로 붙는다. 스웜은 depends_on을 무시하므로 이 방식이어야 한다.
"""
from urllib.parse import quote_plus

from .settings import env, env_int


class Stores:
    def __init__(self, use: set[str]):
        self.use = use
        self.db_rw = self.db_ro = self.mongo = self.mongo_db = self.valkey = self.es = None

    async def open(self) -> None:
        if "mariadb" in self.use:
            from sqlalchemy.ext.asyncio import create_async_engine

            user = quote_plus(env("MARIADB_USER", required=True))
            pw = quote_plus(env("MARIADB_PASSWORD", required=True))
            port = env_int("MARIADB_PORT", 3306)
            name = env("MARIADB_DATABASE", "scenespot")
            rw_host = env("MARIADB_HOST", "mariadb")
            # 읽기 전용 주소가 따로 없으면(컴포즈 단일 DB) 쓰기 주소를 같이 쓴다.
            ro_host = env("MARIADB_READ_HOST") or rw_host

            def make(host: str):
                return create_async_engine(
                    f"mysql+aiomysql://{user}:{pw}@{host}:{port}/{name}?charset=utf8mb4",
                    pool_size=env_int("DB_POOL_SIZE", 5),
                    max_overflow=5,
                    pool_pre_ping=True,     # 끊긴 연결을 쓰기 전에 걸러낸다(DB 재시작·장애전환 대비)
                    pool_recycle=1800,      # MariaDB wait_timeout보다 먼저 연결을 교체한다
                    connect_args={"connect_timeout": 3},
                )

            self.db_rw = make(rw_host)
            self.db_ro = self.db_rw if ro_host == rw_host else make(ro_host)

        if "mongo" in self.use:
            from pymongo import AsyncMongoClient

            self.mongo = AsyncMongoClient(env("MONGO_URI", required=True),
                                          serverSelectionTimeoutMS=3000, connectTimeoutMS=3000)
            self.mongo_db = self.mongo[env("MONGO_DB", "scenespot")]

        if "valkey" in self.use:
            import valkey.asyncio as valkey

            self.valkey = valkey.Valkey(
                host=env("VALKEY_HOST", "valkey"), port=env_int("VALKEY_PORT", 6379),
                password=env("VALKEY_PASSWORD"), decode_responses=True,
                socket_connect_timeout=1, socket_timeout=1,   # 캐시가 느리면 기다리지 않고 DB로 간다
            )

        if "es" in self.use:
            from elasticsearch import AsyncElasticsearch

            urls = [u.strip() for u in env("ES_URL", "http://elasticsearch:9200").split(",") if u.strip()]
            self.es = AsyncElasticsearch(
                urls, basic_auth=(env("ES_USER", "elastic"), env("ELASTIC_PASSWORD", required=True)),
                request_timeout=3, retry_on_timeout=True, max_retries=2,
            )

    async def close(self) -> None:
        for eng in {self.db_rw, self.db_ro} - {None}:
            await eng.dispose()
        if self.mongo:
            await self.mongo.close()
        if self.valkey:
            await self.valkey.aclose()
        if self.es:
            await self.es.close()

    async def check(self) -> dict[str, str]:
        """의존 저장소 상태. /health에서 쓴다."""
        result: dict[str, str] = {}

        async def run(name, fn):
            try:
                await fn()
                result[name] = "ok"
            except Exception as e:  # noqa: BLE001 - 상태 보고용
                result[name] = f"fail: {type(e).__name__}"

        if self.db_rw:
            from sqlalchemy import text

            async def ping_db(engine):
                async with engine.connect() as c:
                    await c.execute(text("SELECT 1"))

            await run("mariadb", lambda: ping_db(self.db_rw))
            if self.db_ro is not self.db_rw:
                await run("mariadb_read", lambda: ping_db(self.db_ro))
        if self.mongo:
            await run("mongo", lambda: self.mongo.admin.command("ping"))
        if self.valkey:
            await run("valkey", self.valkey.ping)
        if self.es:
            await run("elasticsearch", self.es.info)
        return result
