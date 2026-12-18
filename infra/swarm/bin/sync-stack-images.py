#!/usr/bin/env python3
"""docker service update 로 바꾼 이미지를 스택 파일에 따라 적는다 (팀원이 update 를 써도 다음 배포 때 되돌아가지 않게).
   판단 기준 3가지 (서비스마다):
     파일   = 스택 파일의 image:
     배포값 = 마지막 docker stack deploy 때 파일에 있던 이미지 (스택 배포가 서비스에 붙이는 라벨 com.docker.stack.image)
     실행값 = 지금 서비스 설정의 이미지 (docker service update 로 바뀌는 값)
   ┌ 실행값 ≠ 배포값, 파일 = 배포값  → 누가 update 로 바꿈        → [update 반영] 파일을 실행값으로 (--apply 때)
   ├ 실행값 = 배포값, 파일 ≠ 배포값  → 파일을 고쳤고 아직 배포 전 → [배포 대기] 파일 유지
   ├ 셋 다 다름                       → 양쪽에서 바꿈              → [충돌] 손대지 않음, 직접 판단
   └ 라벨이 없음(스택 배포가 아님)    → 예전 방식: 파일을 실행값으로 (--apply 때)
   user: 는 라벨이 없어 파일과 실행값만 비교한다 (차이는 알려 주고 --apply 때 실행값으로).
   환경변수·개수(replicas)는 보지 않는다 → 바꾼 사람이 알려 줘야 함.
   사용(매니저):  python3 sync-stack-images.py            → 차이만 출력 (파일 안 바꿈)
                  python3 sync-stack-images.py --apply    → [update 반영] 항목을 파일에 적용 (원본은 <파일>.bak-sync)
   언제: docker stack deploy·rm 직전 (발표 때 내리기 전)."""
import os, re, subprocess, sys, shutil

ROOT = os.environ.get("SYNC_STACK_ROOT", "/home/kevin/stack")   # 시험용으로만 바꿈
STACKS = {                                   # 스택 이름 → 스택 파일
    "app":        f"{ROOT}/app-stack.yml",
    "data-app":   f"{ROOT}/data-app-stack.yml",
    "db":         f"{ROOT}/db-stack.yml",
    "edge":       f"{ROOT}/haproxy-stack.yml",
    "monitoring": f"{ROOT}/monitoring/central-stack.yml",
    "mon-agent":  f"{ROOT}/monitoring/monitoring-stack.yml",
    "db-monitor": f"{ROOT}/monitoring/db-monitor/db-monitor.yml",
}
APPLY = "--apply" in sys.argv
LABEL = "com.docker.stack.image"

def sh(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

def strip_digest(img):                       # 스웜은 이미지 뒤에 @sha256:… 를 붙여 고정함 → 태그만 비교
    return img.split("@sha256")[0]

# 실행 중인 서비스: 이름 → (실행 이미지, 배포 때 이미지, 실행 계정)
running = {}
for name in sh("docker", "service", "ls", "--format", "{{.Name}}").split():
    out = sh("docker", "service", "inspect", "-f",
             "{{.Spec.TaskTemplate.ContainerSpec.Image}}|{{index .Spec.Labels \"" + LABEL + "\"}}|{{.Spec.TaskTemplate.ContainerSpec.User}}",
             name).strip()
    img, lab, user = out.split("|", 2)
    lab = "" if lab in ("", "<no value>") else lab
    running[name] = (strip_digest(img), strip_digest(lab), user)

SVC_RE   = re.compile(r'^  ([A-Za-z0-9_.-]+):\s*(#.*)?$')          # 서비스 이름 줄 (2칸)
IMAGE_RE = re.compile(r'^(    image:\s*)(["\']?)([^"\'\s#]+)(["\']?)(.*)$')
USER_RE  = re.compile(r'^(    user:\s*)(["\']?)([^"\'\s#]*)(["\']?)(.*)$')

seen, changed_any, problems, pending = set(), False, 0, 0
for stack, path in STACKS.items():
    if not os.path.isfile(path):
        print(f"[없음] {path}"); problems += 1; continue
    lines = open(path, encoding="utf-8").read().split("\n")
    in_services, svc, img_idx, user_idx, changed = False, None, None, None, False
    blocks = []                                                    # (서비스, image 줄 번호, user 줄 번호)
    for i, l in enumerate(lines):
        if re.match(r'^services:\s*(#.*)?$', l): in_services = True; continue
        if re.match(r'^\S', l) and not l.startswith("#"):          # 다른 최상위 키 → services 끝
            if svc: blocks.append((svc, img_idx, user_idx)); svc = None
            in_services = False; continue
        if not in_services: continue
        m = SVC_RE.match(l)
        if m:
            if svc: blocks.append((svc, img_idx, user_idx))
            svc, img_idx, user_idx = m.group(1), None, None; continue
        if svc and IMAGE_RE.match(l): img_idx = i
        if svc and USER_RE.match(l):  user_idx = i
    if svc: blocks.append((svc, img_idx, user_idx))

    inserts = []
    for svc, img_idx, user_idx in blocks:
        name = f"{stack}_{svc}"; seen.add(name)
        if name not in running:
            print(f"[실행 안 함] {name} (파일에만 있음)"); continue
        r_img, l_img, r_user = running[name]
        if img_idx is not None:
            m = IMAGE_RE.match(lines[img_idx]); f_img = m.group(3)
            take = False
            if f_img == r_img:
                pass                                                # 같음
            elif not l_img:
                print(f"[이미지] {name}: 파일 {f_img} → 실행 {r_img} (배포 라벨 없음)"); take = True
            elif r_img != l_img and f_img == l_img:
                print(f"[update 반영] {name}: 파일 {f_img} → 실행 {r_img}"); take = True
            elif r_img == l_img and f_img != l_img:
                print(f"[배포 대기] {name}: 파일 {f_img} (실행 {r_img}) — 파일을 고친 뒤 아직 배포 안 함, 파일 유지"); pending += 1
            else:
                print(f"[충돌] {name}: 파일 {f_img} / 배포 때 {l_img} / 실행 {r_img} — 양쪽에서 바뀜, 직접 판단"); problems += 1
            if take:
                lines[img_idx] = f"{m.group(1)}{m.group(2)}{r_img}{m.group(4)}{m.group(5)}"; changed = True
        else:
            print(f"[확인 필요] {name}: 서비스 블록에 image: 줄이 없음 (앵커 사용 등)"); problems += 1
        f_user = USER_RE.match(lines[user_idx]).group(3) if user_idx is not None else ""
        if r_user != f_user:
            print(f"[계정]   {name}: 파일 '{f_user or '(없음)'}' → 실행 '{r_user or '(이미지 기본값)'}'")
            if r_user and user_idx is not None:
                m = USER_RE.match(lines[user_idx])
                lines[user_idx] = f'{m.group(1)}"{r_user}"{m.group(5)}'; changed = True
            elif r_user and img_idx is not None:
                inserts.append((img_idx + 1, f'    user: "{r_user}"')); changed = True
            else:
                print(f"         ↳ 실행 쪽에 계정 지정이 없음: 파일의 user 줄을 지울지 직접 판단")
    for pos, text in sorted(inserts, reverse=True):
        lines.insert(pos, text)
    if changed:
        changed_any = True
        if APPLY:
            shutil.copy2(path, path + ".bak-sync")
            open(path, "w", encoding="utf-8").write("\n".join(lines))
            print(f"  → 반영: {path} (원본 {path}.bak-sync)")

for name in sorted(set(running) - seen):
    stack = name.split("_", 1)[0]
    if stack in STACKS:
        print(f"[파일에 없음] {name} (실행 중인데 스택 파일에서 못 찾음)"); problems += 1

if problems:
    print(f"\n확인 필요 {problems}건: 위 [없음]/[충돌]/[확인 필요]/[파일에 없음] 항목은 직접 확인하세요.")
if not changed_any and not problems:
    print("차이 없음: 스택 파일이 실행 중인 서비스와 같습니다." + (f" (배포 대기 {pending}건은 파일 유지)" if pending else ""))
elif changed_any and not APPLY:
    print("\n위 [update 반영]·[이미지]·[계정] 항목을 파일에 적으려면: python3 sync-stack-images.py --apply")
