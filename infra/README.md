# infra — 인프라

담당 범위: VM, 네트워크·Swarm 오버레이, HAProxy, NAT, Harbor, 모니터링 / 운영

| 폴더 | 상태 | 내용 |
|---|---|---|
| [`harbor/`](harbor/) | 완료 | Harbor 레지스트리 인증서·방화벽·systemd 설정 |
| `network/` | 예정 | hosts, NAT(iptables), 브리지·VXLAN |
| `swarm/` | 예정 | 스웜 초기화, 오버레이 네트워크(frontend·backend·monitoring), stack 파일 |
| `haproxy/` | 예정 | HAProxy 설정, TLS |
| `monitoring/` | 예정 | Prometheus·Grafana·Loki·Tempo·Alloy |

폴더는 필요할 때 만들면 됩니다. 설정 파일 맨 위에 **서버 위치**와 **고른 이유**를 주석으로 적어 주세요.
