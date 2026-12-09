"""환경변수 읽기.

- 이름은 테스트 서버 compose(.env)에서 이미 쓰는 이름을 그대로 따른다.
- 스웜의 docker secret을 쓰려면 같은 이름 뒤에 _FILE을 붙여 파일 경로를 주면 된다.
  예) MARIADB_PASSWORD_FILE=/run/secrets/mariadb_password
"""
import os


def env(name: str, default: str | None = None, required: bool = False) -> str | None:
    path = os.environ.get(f"{name}_FILE")
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    value = os.environ.get(name, default)
    if required and not value:
        raise RuntimeError(f"환경변수 {name}(또는 {name}_FILE)가 필요합니다")
    return value


def env_int(name: str, default: int) -> int:
    return int(env(name, str(default)))


def env_bool(name: str, default: bool = False) -> bool:
    return (env(name, "true" if default else "false") or "").lower() in ("1", "true", "yes")
