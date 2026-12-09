import re

# 작품·장소 ID 형식: {source}:{type}:{source_id}  예) tmdb:movie:12345, kcisa:location:881
# MariaDB PK, Mongo _id, ES _id가 모두 이 값이라 세 저장소를 같은 키로 바로 찾는다.
ID_PATTERN = r"^[a-z0-9_]{1,16}:[a-z_]{1,16}:[A-Za-z0-9_\-]{1,40}$"
ID_RE = re.compile(ID_PATTERN)
