# SceneSpot MariaDB = 공식 이미지 + 우리 설정 + 스키마
# 빌드(저장소 루트에서): docker build -f data/mariadb/Dockerfile -t harbor.internal:8443/p4/mariadb:<태그> data
#
# 이미지에 넣는 것 : 서버 설정(utf8mb4, 버퍼, binlog 7일), 한국시간, 테이블 스키마(빈 DB 처음 기동 때 1회 자동 실행)
# 넣지 않는 것    : 비밀번호(MARIADB_ROOT_PASSWORD, MARIADB_PASSWORD) → compose/.env 또는 스웜 secret
#                   데이터 → 볼륨. 실서버 이전은 jobs/export_data.sh · import_data.sh (덤프·복원)
ARG REG=harbor.internal:8443/p4/base
FROM ${REG}/mariadb:11.4
# [sec] 보안 업데이트, DB 엔진 패키지는 hold 로 버전 고정
RUN h="$(dpkg-query -W -f='${binary:Package}\n' | grep -E '^(mariadb|galera|libmariadb|mysql-common)')"; apt-mark hold $h && apt-get update && apt-get upgrade -y --no-install-recommends && apt-mark unhold $h && rm -rf /var/lib/apt/lists/*

ENV TZ=Asia/Seoul \
    MARIADB_DATABASE=scenespot \
    MARIADB_USER=app

COPY --chmod=644 mariadb/scenespot.cnf /etc/mysql/conf.d/scenespot.cnf
# /docker-entrypoint-initdb.d 는 데이터 폴더가 비어 있을 때만 실행된다 (기존 볼륨에는 영향 없음)
COPY --chmod=644 schema/mariadb_schema.sql /docker-entrypoint-initdb.d/01_schema.sql

HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=10 \
  CMD ["healthcheck.sh", "--connect", "--innodb_initialized"]
# [sec] 처음부터 mysql 로 실행(/DATA/mariadb 는 999 소유 확인됨)
USER mysql
