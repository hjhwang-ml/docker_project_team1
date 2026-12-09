# security — 보안

담당 범위: 이미지 취약점 점검, 코드 정적 분석, 방화벽·접근 통제, 계정·비밀값 관리

## 넣을 것 (예시 구조)

```
security/
├── checklist.md     점검표 (서버·컨테이너·앱·레지스트리)
├── trivy/           Harbor Trivy 스캔 결과와 조치 기록
├── sonarqube/       SonarQube 분석 결과와 조치 기록
└── policy.md        비밀값·계정·포트 관리 규칙
```

## 지금 적용된 것

| 항목 | 내용 | 위치 |
|---|---|---|
| 레지스트리 TLS | 자체 CA + `harbor.internal` 인증서 | [`infra/harbor/cert/`](../infra/harbor/cert/) |
| Harbor 방화벽 | 0.x·56.x·57.x 대역만 22·80·8443·9000 허용 | [`infra/harbor/harbor-fw.sh`](../infra/harbor/harbor-fw.sh) |
| 이미지 스캔 | Harbor + Trivy | Harbor 화면 |
| 비밀값 주입 | 이미지에 굽지 않고 실행 시 환경변수로 | [`dev/compose.app.yml`](../dev/compose.app.yml) |
| 최소 권한 | 백엔드마다 필요한 환경변수만 전달, 프론트는 DB망에 붙지 않음 | 〃 |
| 비밀번호 저장 | Argon2id, 로그인 시도 IP당 10분 10회 제한 | [`dev/README.md`](../dev/README.md) |
| 토큰 | JWT를 HttpOnly + SameSite=Lax 쿠키에 | 〃 |

## 남은 일

- Mongo·ES 앱 전용 읽기 계정 (지금은 root/elastic)
- HAProxy TLS 적용 후 `COOKIE_SECURE=true`, CSP를 Report-Only에서 강제로
- 이 저장소는 공개이므로 비밀값이 올라가지 않았는지 주기적으로 확인
