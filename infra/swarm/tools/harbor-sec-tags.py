#!/usr/bin/env python3
"""Harbor p4 프로젝트의 -sec 태그 전체를 나열하고, 지금 스웜에서 쓰는지 표시한다.
   목적: 실행 중인 이미지보다 더 새 -sec 이 Harbor 에 올라와 있는지(=스택에 반영할 후보) 찾기.
   사용(매니저):  python3 harbor-sec-tags.py            (Harbor 계정 이름과 비밀번호를 물어봄, 화면에 안 보임)
   출력: 저장소  태그  push시각(KST)  [사용중]/[미사용]  ← 같은 저장소에 [미사용] 이 더 최근이면 확인 대상"""
import getpass, json, os, ssl, subprocess, urllib.request, urllib.parse, base64
from datetime import datetime, timezone, timedelta

HARBOR = "https://harbor.internal:8443"
PROJECT = "p4"
CA = "/etc/docker/certs.d/harbor.internal:8443/ca.crt"      # 도커가 Harbor 를 믿을 때 쓰는 CA (있으면 사용)
KST = timezone(timedelta(hours=9))

ctx = ssl.create_default_context(cafile=CA) if os.path.isfile(CA) else ssl._create_unverified_context()
ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT   # 우리 사설 CA 는 keyUsage 확장이 없어 3.13+ 엄격 검사에서 거절됨 → 엄격 항목만 끄고 CA 검증은 유지
user = input("Harbor 계정 이름: ").strip()
pw = getpass.getpass("Harbor 비밀번호: ")
auth = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
del pw

def get(path, **q):
    url = f"{HARBOR}/api/v2.0{path}?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"Authorization": auth, "Accept": "application/json"})
    with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
        return json.load(r)

def pages(path, **q):
    page = 1
    while True:
        items = get(path, page=page, page_size=100, **q)
        if not items: return
        yield from items
        if len(items) < 100: return
        page += 1

# 지금 스웜에서 쓰는 이미지 (저장소:태그)
used = set()
for img in subprocess.run(["docker", "service", "ls", "--format", "{{.Image}}"],
                          capture_output=True, text=True, check=True).stdout.split():
    used.add(img.split("@sha256")[0].replace("harbor.internal:8443/", ""))

rows = []
for repo in pages(f"/projects/{PROJECT}/repositories"):
    name = repo["name"]                                   # 예: p4/base/haproxy
    short = name.split("/", 1)[1]                         # 예: base/haproxy
    enc = urllib.parse.quote(short, safe="").replace("%2F", "%252F")   # Harbor 는 / 를 %252F 로 받음
    for art in pages(f"/projects/{PROJECT}/repositories/{enc}/artifacts", with_tag="true"):
        for t in art.get("tags") or []:
            if not t["name"].endswith("-sec"): continue
            pt = datetime.fromisoformat(t["push_time"].replace("Z", "+00:00")).astimezone(KST)
            rows.append((short, t["name"], pt, f"{name}:{t['name']}" in used))

rows.sort(key=lambda r: (r[0], r[2]))
last = None
for short, tag, pt, inuse in rows:
    if short != last: print(); last = short
    print(f"{short:22} {tag:28} {pt:%m-%d %H:%M}  {'[사용중]' if inuse else '[미사용]'}")
newer = [r for r in rows if not r[3] and any(o[0] == r[0] and o[3] and o[2] < r[2] for o in rows)]
print("\n사용 중인 것보다 나중에 올라온 미사용 -sec:", ", ".join(f"{r[0]}:{r[1]}" for r in newer) or "없음")
