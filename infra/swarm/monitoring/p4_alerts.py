#!/usr/bin/env python3
"""SceneSpot 알림 규칙 + 'P4 알림 현황' 대시보드 생성기.
worker1 서버의 ~/monitoring 에서 실행한다. 임계값을 바꾸려면 아래 R(...) 규칙만 고치고 다시 실행."""
import base64, getpass, json, os, pathlib, sys, urllib.request

J = '{job="journal"}'
def ev(tag, window="2m"):
    return f'sum by (host, target, detail) (count_over_time({J} |= "{tag}" | logfmt [{window}]))'

FS = 'fstype=~"ext4|xfs"'
def disk_free(extra=""):
    s = f'{{{FS}{extra}}}'
    return f'100 * node_filesystem_avail_bytes{s} / node_filesystem_size_bytes{s}'
NIC = '{device!~"lo|veth.*|br.*|docker.*"}'
DROP = (f'100 * sum by (host, device) (rate(node_network_receive_drop_total{NIC}[1m]) + rate(node_network_transmit_drop_total{NIC}[1m]))'
        f' / sum by (host, device) (rate(node_network_receive_packets_total{NIC}[1m]) + rate(node_network_transmit_packets_total{NIC}[1m]))')
ERR = ('100 * sum by (proxy) (rate(haproxy_backend_http_responses_total{code="5xx"}[1m]))'
       ' / sum by (proxy) (rate(haproxy_backend_http_responses_total[1m]))')
LAT = 'haproxy_backend_response_time_average_seconds'
def down(sel): return f'time() - max by (host) (max_over_time(timestamp(node_time_seconds{{{sel}}})[1d:15s])) > 45'
DIE = ('{job="docker-events", event_action="die"%s} | json code="Actor.Attributes.exitCode" | code!="0"')
JOBS = '.*(collector|refine).*'
APPS = ("frontend", "be-content", "be-search", "be-user")   # 스택의 목표 개수 2 (.env.swarm APP_REPLICAS)
def gone(metric, name):
    """하루 안에는 있었는데 지금은 없는 지표. 서버가 꺼진 경우는 '서버 꺼짐'이 알리므로 제외"""
    return (f'label_replace(count by (host) (max_over_time({metric}[1d])) unless count by (host) ({metric}), "name", "{name}", "", "")'
            ' and on (host) node_time_seconds')
GONE = " or ".join(gone(m, n) for m, n in (("mysql_up", "MariaDB"), ("mongodb_up", "MongoDB"),
    ("elasticsearch_cluster_health_status", "Elasticsearch"), ("kafka_brokers", "Kafka"),
    ("etl_success_25h", "정제 결과(etl_log)"), ("kafka_connect_connector_info", "Kafka Connect")))
def replicas():
    sel = 'container_last_seen{host=~"worker.*", service=~"%s"}' % "|".join(APPS)
    zero = " or ".join(f'label_replace(vector(0), "service", "{a}", "", "")' for a in APPS)
    return f'(count by (service) ({sel}) or {zero}) < 2'

RULES = []
def R(group, uid, title, sev, ds, expr, for_, what, impact, todo, value="", event=False, paused=False):
    RULES.append(dict(group=group, uid="p4-" + uid, title=title, sev=sev, ds=ds, expr=expr, for_=for_,
                      what=what, impact=impact, todo=todo, value=value, event=event, paused=paused))
P, L = "prometheus", "loki"
V = lambda fmt="%.1f": '{{ printf "' + fmt + '" .Values.A.Value }}'
H = "{{ .Labels.host }}"

# 1. 인프라
R("인프라","host-down","서버 꺼짐 / 연결 끊김","critical",P, down('host!~"backup|swarm-manager|test|mon"'), "0s",
  H+" 서버의 지표가 45초 넘게 들어오지 않습니다.", "VM 정지, PC 절전, 랜선·VirtualBox 랜카드 문제일 수 있고 그 서버의 서비스가 멈춥니다.",
  "1) VirtualBox에서 VM 실행 여부  2) ping  3) docker ps -a / systemctl status alloy", V("%.0f")+"초째 수신 없음")
R("인프라","mem","메모리 부족","critical",P, 'node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes * 100 < 10', "30s",
  H+" 의 남은 메모리가 10% 미만입니다.", "서버가 버벅이고 컨테이너가 강제 종료(OOM)될 수 있습니다.",
  "free -h, docker stats --no-stream 으로 많이 쓰는 컨테이너 확인", "남은 메모리 "+V()+"%")
R("인프라","cpu","CPU 과부하","warning",P, '100 * (1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[1m]))) > 85', "30s",
  H+" 의 CPU 사용률이 85%를 넘었습니다.", "요청 처리와 DB 응답이 느려질 수 있습니다.",
  "top, docker stats 로 원인 확인. 부하 테스트 중이면 정상일 수 있음", "CPU "+V()+"%")
R("인프라","disk-warn","디스크 부족 (주의)","warning",P, f'{disk_free()} < 20 and {disk_free()} >= 10', "15s",
  H+" 의 {{ .Labels.mountpoint }} 남은 공간이 20% 미만입니다.", "로그·이미지·DB 데이터가 계속 쌓이면 쓰기가 실패합니다.",
  "df -h, du -xhd1 <경로>, docker system df", "남은 공간 "+V()+"%")
R("인프라","disk-crit","디스크 부족 (긴급)","critical",P, f'{disk_free()} < 10', "15s",
  H+" 의 {{ .Labels.mountpoint }} 남은 공간이 10% 미만입니다.", "곧 DB 쓰기와 컨테이너 실행이 실패합니다.",
  "불필요한 이미지·로그를 정리하고 원인 디렉터리 확인", "남은 공간 "+V()+"%")

# 2. 네트워크
R("네트워크","haproxy-down","HAProxy 꺼짐","critical",P, 'absent(up{job="haproxy"} == 1)', "15s",
  "HAProxy가 응답하지 않습니다.", "사이트 입구가 막혀 사용자가 접속할 수 없습니다.",
  "매니저에서 docker service ps haproxy, docker service logs haproxy")
R("네트워크","no-server","연결 가능한 서버 0대","critical",P, 'haproxy_backend_active_servers{proxy!~"stats|prometheus|metrics"} == 0', "15s",
  "HAProxy 백엔드 {{ .Labels.proxy }} 에 살아 있는 서버가 없습니다.", "HAProxy는 떠 있지만 사용자에게 503 오류가 나갑니다.",
  "docker service ps front, docker service logs front")
R("네트워크","5xx","서버 에러 급증","critical",P, f'({ERR} > 5) and sum by (proxy) (rate(haproxy_backend_http_responses_total[1m])) > 0.2', "30s",
  "{{ .Labels.proxy }} 응답 중 서버 에러(5xx)가 5%를 넘었습니다.", "백엔드나 DB 문제로 사용자에게 오류 화면이 보입니다.",
  "be-* 로그와 DB 상태 확인 (P4 컨테이너 관제)", "5xx 비율 "+V()+"%")
R("네트워크","drop","패킷 손실","warning",P, f'{DROP} > 1', "30s",
  H+" 의 {{ .Labels.device }} 에서 패킷이 1% 넘게 버려지고 있습니다.", "페이지가 가끔 멈추거나 반쯤 뜰 수 있습니다.",
  "ip -s link show {{ .Labels.device }}, VirtualBox 어댑터와 MTU 확인", "손실률 "+V("%.2f")+"%")

# 3. 트래픽·부하
R("트래픽","spike","트래픽 급증","warning",P, 'sum(rate(haproxy_frontend_http_requests_total{proxy="fe_https"}[1m])) > 100', "30s",
  "초당 요청이 기준을 넘었습니다.", "한계에 가까워지면 응답 지연과 대기열이 생깁니다.",
  "접속 로그에서 요청 출처 확인, replicas 확장 검토", "초당 "+V("%.0f")+"건", paused=True)
R("트래픽","lat-warn","응답 지연 (주의)","warning",P, f'{LAT} > 1 and {LAT} <= 3', "30s",
  "{{ .Labels.proxy }} 평균 응답 시간이 1초를 넘었습니다.", "사용자가 느리다고 느낍니다.",
  "트레이스에서 오래 걸린 구간 확인", "평균 "+V("%.2f")+"초")
R("트래픽","lat-crit","응답 지연 (긴급)","critical",P, f'{LAT} > 3', "30s",
  "{{ .Labels.proxy }} 평균 응답 시간이 3초를 넘었습니다.", "요청이 쌓여 타임아웃이 날 수 있습니다.",
  "트레이스, DB 상태, CPU·메모리 확인", "평균 "+V("%.2f")+"초")
R("트래픽","queue","대기열 발생","warning",P, 'sum by (proxy) (haproxy_backend_current_queue) >= 1', "15s",
  "{{ .Labels.proxy }} 에 처리를 기다리는 요청이 있습니다.", "서버가 모두 바빠 응답이 늦어집니다.",
  "서버별 CPU와 maxconn 확인", "대기 "+V("%.0f")+"건")
R("트래픽","ctr-mem","컨테이너 메모리 한계 근접","critical",P,
  '100 * container_memory_working_set_bytes{service!=""} / (container_spec_memory_limit_bytes{service!=""} > 0) > 90', "30s",
  H+" 의 {{ .Labels.service }} 컨테이너가 메모리 제한의 90%를 넘었습니다.", "곧 강제 종료(OOM)될 수 있습니다.",
  "docker stats, 로그 확인 후 누수인지 제한이 작은지 판단", "제한 대비 "+V()+"%")
R("트래픽","429","요청 차단(429) 급증","warning",P, 'sum by (proxy) (increase(haproxy_frontend_requests_denied_total[1m])) > 50', "30s",
  "{{ .Labels.proxy }} 에서 차단된 요청이 늘었습니다.", "한 IP가 요청을 몰아치고 있거나 제한이 너무 낮을 수 있습니다.",
  "HAProxy 접속 로그에서 429 출처 IP 확인", "1분간 "+V("%.0f")+"건", paused=True)

# 4. 스웜
R("스웜","mgr-down","매니저 꺼짐","critical",P, down('host="swarm-manager"'), "0s",
  "swarm-manager 지표가 45초 넘게 들어오지 않습니다.", "배포와 자동 복구가 멈춥니다. 떠 있던 서비스는 유지되지만 HAProxy가 같은 서버라 접속도 확인해야 합니다.",
  "VM 상태 확인 후 docker node ls", V("%.0f")+"초째 수신 없음")
R("스웜","replica","복제본 부족","critical",P, replicas(), "1m",
  "{{ .Labels.service }} 컨테이너가 목표 2개보다 적게 떠 있습니다.", "처리 용량이 줄고, 남은 것도 죽으면 서비스가 중단됩니다.",
  "docker service ps p4_{{ .Labels.service }} --no-trunc", "현재 "+V("%.0f")+"개", paused=True)
R("스웜","restart","컨테이너 재시작 반복","warning",L,
  'sum by (host, svc) (count_over_time(' + DIE % (', event_container!~"%s"' % JOBS) +
  ' | label_format svc=`{{ regexReplaceAll "[.][0-9]+[.].*" .event_container "" }}` [2m])) >= 2', "0s",
  H+" 의 {{ .Labels.svc }} 가 2분 안에 2번 이상 비정상 종료했습니다.", "계속 떴다 죽으면 해당 기능이 불안정합니다.",
  "docker service logs 또는 docker logs 로 종료 직전 오류 확인", "2분간 "+V("%.0f")+"회")
R("스웜","harbor","Harbor 응답 없음","critical",P, 'probe_success{job=~"integrations/blackbox.*"} < 1', "1m",
  "이미지 저장소 Harbor가 응답하지 않습니다.", "새 배포와 컨테이너 재생성 때 이미지를 못 받습니다.",
  "Harbor VM에서 docker compose ps (~/harbor/harbor)")

# 5. 백업·복구
R("백업","bk-ok","백업 성공","info",L, ev("P4BACKUP result=success"), "0s",
  "{{ .Labels.target }} 백업이 완료됐습니다.", "{{ .Labels.detail }}", "조치 필요 없음", event=True)
R("백업","bk-fail","백업 실패","critical",L, ev("P4BACKUP result=fail"), "0s",
  "{{ .Labels.target }} 백업이 실패했습니다.", "{{ .Labels.detail }}", "DB 접속, NFS 마운트(findmnt /BACKUP), 권한 확인 후 재실행", event=True)
for t in ("mariadb", "mongo", "es"):
    R("백업",f"bk-miss-{t}",f"백업 누락 ({t})","critical",L, f'absent_over_time({J} |= "P4BACKUP result=success target={t} " [48h])', "0s",
      f"{t} 백업 성공 기록이 48시간 동안 없습니다.", "지금 장애가 나면 오래된 시점으로만 복구할 수 있습니다.",
      "cron 동작과 백업 서버 마운트 확인", paused=True)
R("백업","bk-binlog-stale","binlog 백업 지연","critical",P, '(time() - max by (host) (last_over_time(scenespot_backup_last_success_timestamp_seconds{target="binlog"}[7d]))) / 60 > 120', "1m",
  H+" 의 binlog 백업이 2시간 넘게 성공하지 못했습니다.", "지금 장애가 나면 마지막 성공 이후 데이터를 복구하지 못할 수 있습니다.",
  "systemctl status scenespot-backup-binlog.service, findmnt /NFSBACKUP, backup 서버 dmesg 확인", V("%.0f")+"분째 성공 없음")
R("백업","bk-space","백업 공간 부족","warning",P, f'{disk_free(",host=\"backup\",mountpoint=~\"/NFS.*\"")} < 20', "15s",
  "백업 서버 {{ .Labels.mountpoint }} 남은 공간이 20% 미만입니다.", "다음 백업부터 실패할 수 있습니다.",
  "오래된 백업 정리, 보관 개수 확인", "남은 공간 "+V()+"%")
R("백업","bk-down","백업 서버 꺼짐","critical",P, down('host="backup"'), "0s",
  "backup 서버 지표가 45초 넘게 들어오지 않습니다.", "서비스 영향은 없지만 백업이 실패합니다.", "VM 상태와 NFS 서비스 확인", V("%.0f")+"초째 수신 없음")
R("백업","rs-ok","복원 성공","info",L, ev("P4RESTORE result=success"), "0s",
  "{{ .Labels.target }} 복원과 검증이 끝났습니다.", "{{ .Labels.detail }}", "조치 필요 없음", event=True)
R("백업","rs-fail","복원 실패","critical",L, ev("P4RESTORE result=fail"), "0s",
  "{{ .Labels.target }} 복원이 실패했습니다.", "이 백업은 쓸 수 없습니다. {{ .Labels.detail }}", "이전 백업본으로 다시 복원", event=True)

# 6. 데이터 (수호 파트)
R("데이터","job-exit","수집기·정제기 비정상 종료","critical",L,
  'sum by (host, event_container, code) (count_over_time(' + DIE % (', event_container=~"%s"' % JOBS) + ' [5m]))', "0s",
  "{{ .Labels.event_container }} 가 종료 코드 {{ .Labels.code }} 로 끝났습니다.", "137이면 메모리 부족입니다. 새 데이터가 반영되지 않습니다.",
  "컨테이너 로그 확인, 137이면 메모리 제한 조정", event=True)
R("데이터","etl-fail","정제 실패","critical",P, 'etl_last_fail > 0', "0s",
  "{{ .Labels.name }} 작업의 마지막 실행이 fail 입니다.", "MariaDB에 새 데이터가 반영되지 않았습니다.",
  "etl_log.message 와 정제기 로그 확인 후 재실행")
R("데이터","etl-stale","25시간 동안 정제 성공 없음","critical",P, 'etl_success_25h < 1', "0s",
  "최근 25시간 안에 정제 성공 기록이 없습니다.", "수집 실패, cron 미실행, 서버 문제 중 하나로 데이터가 멈췄습니다.",
  "crontab -l, 수집기 로그, 정제기 로그 순서로 확인")
R("데이터","etl-zero","3일 연속 새 데이터 0건","warning",P, 'etl_zero_3d > 0', "0s",
  "{{ .Labels.name }} 작업이 3일 연속 0건을 처리했습니다.", "작업은 돌지만 원본에서 새 데이터를 못 가져오고 있을 수 있습니다.",
  "수집 로그의 API 응답 확인")
R("데이터","api","외부 API 오류 (TMDB·KMDB)","warning",L,
  'sum by (host, container) (count_over_time({container=~".*collector.*"} |~ "(?i)(HTTP[^0-9]{0,12}|status[^0-9]{0,8})(401|403|429)|401 Unauthorized|403 Forbidden|429 Too Many" [5m]))', "0s",
  "수집기 로그에 401·403·429 응답이 있습니다.", "401/403은 API 키 문제, 429는 호출 한도 초과입니다.",
  "키 값 확인 또는 호출 간격 늘리기", "5분간 "+V("%.0f")+"건", event=True)
R("데이터","connector","Kafka 커넥터 실패","critical",P, 'count by (host) ({__name__=~"kafka_connect_(connector|task)_info", state="FAILED"}) > 0', "0s",
  "Kafka Connect에 FAILED 상태가 있습니다.", "Kafka 데이터가 MongoDB에 적재되지 않습니다.",
  "curl localhost:8083/connectors?expand=status 로 원인 확인 후 task 재시작", "FAILED "+V("%.0f")+"개")
R("데이터","lag","Kafka 컨슈머 지연","warning",P, 'sum by (host, consumergroup) (kafka_consumergroup_uncommitted_offsets >= 0) > 1000', "5m",
  "컨슈머 지연(lag)이 1000건을 넘은 채 5분이 지났습니다.", "검색·화면에 새 데이터 반영이 늦어집니다.",
  "Connect 로그와 처리량 확인", "lag "+V("%.0f"))
R("데이터","mongo","MongoDB PRIMARY 없음","critical",P, 'count by (host) (mongodb_up) unless count by (host) (mongodb_mongod_replset_my_state == 1)', "1m",
  "레플리카셋 rs0 에 1분 넘게 PRIMARY가 없습니다.", "Mongo 쓰기와 ES 동기화가 멈춥니다.",
  "mongosh 에서 rs.status(), 멤버 컨테이너 상태 확인")
R("데이터","maria-down","MariaDB 접속 불가","critical",P, 'mysql_up < 1', "1m",
  "MariaDB에 1분 넘게 접속할 수 없습니다.", "웹 기능이 멈추고 정제기도 결과를 저장하지 못합니다.",
  "docker ps -a, docker logs, 디스크 공간 확인")
R("데이터","maria-conn","MariaDB 연결 수 80% 이상","warning",P, '100 * max by (host, instance) (mysql_global_status_threads_connected) / max by (host, instance) (mysql_global_variables_max_connections) >= 80', "1m",
  "연결 수가 max_connections의 80%를 넘었습니다.", "꽉 차면 사용자의 새 요청이 오류가 됩니다.",
  "SHOW PROCESSLIST 로 오래 잡힌 연결 확인", V("%.0f")+"%")
R("데이터","repl-stop","MariaDB 복제 중단","critical",P, 'min by (host, instance) ({__name__=~"mysql_slave_status_slave_(io|sql)_running"}) < 1', "1m",
  "slave의 복제 스레드가 멈췄습니다.", "slave 데이터가 뒤처지고 장애 전환 때 데이터가 빠질 수 있습니다.",
  "SHOW SLAVE STATUS 의 Last_Error 확인")
R("데이터","repl-lag","MariaDB 복제 지연","warning",P, 'mysql_slave_status_seconds_behind_master > 30', "1m",
  "slave가 master보다 30초 넘게 뒤처졌습니다.", "방금 쓴 내용이 조회에 안 보일 수 있습니다.",
  "slave의 부하와 긴 쿼리 확인", V("%.0f")+"초")
R("데이터","es-yellow","ES 상태 yellow","warning",P, 'elasticsearch_cluster_health_status{color="yellow"} == 1', "2m",
  "Elasticsearch 상태가 yellow 입니다.", "데이터는 모두 있고 검색도 되지만 복사본 일부가 없습니다.",
  "_cat/shards 확인. 1대 구성이면 number_of_replicas=0 인지 확인")
R("데이터","es-red","ES 상태 red","critical",P, 'elasticsearch_cluster_health_status{color="red"} == 1', "0s",
  "Elasticsearch 상태가 red 입니다.", "검색 결과가 빠지거나 오류가 납니다.", "_cluster/allocation/explain 확인")
ES_USED = f'100 - ({disk_free(",host=\"worker3\",mountpoint=\"/DATA\"")})'
R("데이터","es-disk","ES 디스크 85% 이상","warning",P, f'{ES_USED} >= 85 and {ES_USED} < 90', "1m",
  "ES 데이터 디스크 사용률이 85%를 넘었습니다.", "95%가 되면 인덱스가 읽기 전용이 되어 새 작품·촬영지가 검색에 반영되지 않습니다.",
  "오래된 인덱스 정리, 디스크 확장", "사용률 "+V()+"%")
R("데이터","es-disk-crit","ES 디스크 90% 이상","critical",P, f'{ES_USED} >= 90', "0s",
  "ES 데이터 디스크 사용률이 90%를 넘었습니다.", "95%에서 쓰기가 차단되고 Monstache 동기화가 멈춥니다.",
  "즉시 공간 확보", "사용률 "+V()+"%")
R("점검","db-gone","DB 상태 수집 끊김","warning",P, GONE, "3m",
  "{{ .Labels.host }} 의 {{ .Labels.name }} 상태 지표가 들어오지 않습니다.", "이 대상의 알림이 동작하지 않거나, 대상 자체가 응답하지 않는 상태입니다.",
  "docker ps, docker logs alloy / sql-exporter / json-exporter")

TEMPLATE = '''{{ define "p4.title" -}}
{{ if eq .Status "resolved" }}✅ [해제]{{ else if eq .CommonLabels.severity "critical" }}🔴 [긴급]{{ else if eq .CommonLabels.severity "warning" }}🟡 [주의]{{ else }}🔵 [정보]{{ end }} {{ .CommonLabels.alertname }}{{ if gt (len .Alerts) 1 }} ({{ len .Alerts }}건){{ end }}
{{- end }}
{{ define "p4.text" -}}
{{ range .Alerts -}}
{{ if eq .Status "resolved" -}}
*정상으로 돌아왔습니다*
• 해제된 상황: {{ .Annotations.what }}
• 발생: {{ (.StartsAt.Add 32400000000000).Format "01/02 15:04:05" }} → 해제: {{ (.EndsAt.Add 32400000000000).Format "01/02 15:04:05" }} (KST)
{{- else -}}
*상황*  {{ .Annotations.what }}
{{ if .Annotations.value }}*측정값*  {{ .Annotations.value }}
{{ end }}*영향*  {{ .Annotations.impact }}
*확인할 것*  {{ .Annotations.todo }}
*발생 시각*  {{ (.StartsAt.Add 32400000000000).Format "01/02 15:04:05" }} KST
{{- end }}

{{ end }}
{{- end }}'''

def ds_uids():
    pw = os.environ.get("GF_SECURITY_ADMIN_PASSWORD")
    envf = pathlib.Path(".env")
    if not pw and envf.exists():
        for line in envf.read_text().splitlines():
            if line.startswith("GF_SECURITY_ADMIN_PASSWORD="):
                pw = line.split("=", 1)[1].strip().strip("'\"")
    pw = pw or getpass.getpass("Grafana admin 비밀번호: ")
    req = urllib.request.Request("http://localhost:3000/api/datasources",
          headers={"Authorization": "Basic " + base64.b64encode(f"admin:{pw}".encode()).decode()})
    found = {d["type"]: d["uid"] for d in json.load(urllib.request.urlopen(req, timeout=10))}
    return found["prometheus"], found["loki"]

def rule(r, uids):
    q = {"refId": "A", "expr": r["expr"], "instant": True, "range": False}
    if r["ds"] == L: q["queryType"] = "instant"
    return {
        "uid": r["uid"], "title": r["title"], "condition": "C", "for": r["for_"], "isPaused": r["paused"],
        # 결과가 있으면 발생, 비어 있으면 정상 (조건은 쿼리 안에 있음)
        "noDataState": "OK", "execErrState": "KeepLast",
        "labels": {"severity": r["sev"], "kind": "event" if r["event"] else "state", "team": "p4"},
        "annotations": {k: r[k] for k in ("what", "impact", "todo", "value") if r[k]},
        "data": [
            {"refId": "A", "relativeTimeRange": {"from": 600, "to": 0}, "datasourceUid": uids[r["ds"]], "model": q},
            {"refId": "C", "relativeTimeRange": {"from": 600, "to": 0}, "datasourceUid": "__expr__",
             "model": {"refId": "C", "type": "threshold", "expression": "A",
                       "conditions": [{"evaluator": {"type": "gt", "params": [-1]}}]}},
        ],
    }

def build(uids):
    groups = {}
    for r in RULES: groups.setdefault(r["group"], []).append(rule(r, uids))
    slack = lambda uid, resolved_off: {"uid": uid, "type": "slack", "disableResolveMessage": resolved_off,
        "settings": {"url": "$SLACK_WEBHOOK_URL", "title": '{{ template "p4.title" . }}', "text": '{{ template "p4.text" . }}'}}
    route = lambda recv, matchers, repeat: {"receiver": recv, "object_matchers": matchers, "repeat_interval": repeat}
    alerting = {
        "apiVersion": 1,
        "groups": [{"orgId": 1, "name": f"p4-{g}", "folder": "P4 알림", "interval": "30s", "rules": rs} for g, rs in groups.items()],
        "contactPoints": [
            {"orgId": 1, "name": "p4-slack", "receivers": [slack("p4-slack-state", False)]},
            {"orgId": 1, "name": "p4-slack-event", "receivers": [slack("p4-slack-event", True)]}],
        "deleteRules": [{"orgId": 1, "uid": u} for u in ("p4-node", "p4-check-stopped")],
        "templates": [{"orgId": 1, "name": "p4_slack", "template": TEMPLATE}],
        "policies": [{"orgId": 1, "receiver": "p4-slack", "group_by": ["grafana_folder", "alertname"],
            "group_wait": "10s", "group_interval": "1m", "repeat_interval": "4h",
            "routes": [route("p4-slack-event", [["kind", "=", "event"]], "24h"),
                       route("p4-slack", [["severity", "=", "critical"]], "1h")]}],
    }
    loki = {"type": "loki", "uid": uids[L]}
    prom = {"type": "prometheus", "uid": uids[P]}
    def logs(i, title, expr, y):
        return {"id": i, "type": "logs", "title": title, "datasource": loki, "gridPos": {"h": 9, "w": 24, "x": 0, "y": y},
                "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending"},
                "targets": [{"refId": "A", "datasource": loki, "expr": expr}]}
    dash = {"uid": "p4-alerts", "title": "P4 알림 현황", "tags": ["p4"], "timezone": "browser", "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "links": [{"type": "dashboards", "tags": ["p4"], "asDropdown": True, "title": "P4 대시보드", "keepTime": True}],
        "panels": [
            {"id": 1, "type": "alertlist", "title": "지금 울리는 알림", "gridPos": {"h": 11, "w": 24, "x": 0, "y": 0},
             "options": {"viewMode": "list", "groupMode": "default", "sortOrder": 3, "maxItems": 50,
                         "stateFilter": {"firing": True, "pending": True}}},
            {"id": 2, "type": "stat", "title": "DB·Harbor 상태 (1 = 정상)", "gridPos": {"h": 9, "w": 24, "x": 0, "y": 11},
             "datasource": prom, "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "textMode": "value_and_name", "colorMode": "background"},
             "fieldConfig": {"defaults": {"thresholds": {"mode": "absolute", "steps": [{"color": "red", "value": None}, {"color": "green", "value": 1}]}}, "overrides": []},
             "targets": [{"refId": i, "datasource": prom, "expr": e, "legendFormat": n} for i, e, n in (
                 ("A", "mysql_up", "MariaDB {{host}}"), ("B", "mongodb_up", "MongoDB {{host}}"),
                 ("C", 'elasticsearch_cluster_health_status{color="green"}', "ES green {{host}}"),
                 ("D", "kafka_brokers", "Kafka 브로커 {{host}}"), ("E", 'probe_success{job=~"integrations/blackbox.*"}', "Harbor"))]},
            logs(3, "백업·복원 기록", '{job="journal"} |~ "P4(BACKUP|RESTORE)"', 20)]}
    return alerting, dash

if __name__ == "__main__":
    alerting, dash = build(dict(zip((P, L), ds_uids())))
    base = pathlib.Path("grafana/provisioning")
    for rel, obj in (("alerting/p4-alerting.yaml", alerting), ("dashboards/p4-alerts.json", dash)):
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2))   # JSON은 YAML로도 읽힌다
        print("생성:", p)
    print(f"규칙 {len(RULES)}개 (일시중지 {sum(r['paused'] for r in RULES)}개)")
