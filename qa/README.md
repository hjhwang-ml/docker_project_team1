# qa — 테스트

담당 범위: 기능 테스트, 부하 테스트, 장애 테스트, 컴포즈 vs 스웜 성능 비교

## 넣을 것 (예시 구조)

```
qa/
├── plan.md          테스트 계획 — 무엇을, 어떤 기준으로 통과로 볼지
├── scenarios/       기능 테스트 시나리오 (API 17개, 화면)
├── load/            부하 테스트 스크립트와 결과 (자동 scale in/out 확인)
├── failover/        DB 장애 전환·복구 시나리오와 결과
└── results/         컴포즈·스웜 비교 결과 (같은 조건으로 측정)
```

## 참고

- 앱 스모크 테스트: [`dev/scripts/smoke.sh`](../dev/scripts/smoke.sh) — Nginx를 거쳐 대표 API를 호출합니다.
- API 목록과 캐시 TTL: [`dev/README.md`](../dev/README.md#api-목록)
- 결과에는 **측정 환경(서버, 버전, 동시 사용자 수, 시간)** 을 꼭 같이 적어 주세요. 최종 발표의 벤치마크 근거로 씁니다.
