#!/usr/bin/env bash
# container 별 CPU, memory, swap 의 최댓값을 기록 (읽기만 함). 사용: bash usage.sh 90
SEC=${1:-90}
CG=${CG:-/sys/fs/cgroup/system.slice}
declare -A NAME U T CPU MEM LIM SW0 SWM OOM0 OOM RS0 TH0 TH
val() { awk -v k="$2" '$1==k{print $2}' "$1" 2>/dev/null; }
end=$((SECONDS + SEC))
while [ $SECONDS -lt $end ]; do
  while read -r id name; do
    d=$CG/docker-$id.scope
    u=$(val "$d/cpu.stat" usage_usec); t=$(date +%s%6N)
    cur=$(cat "$d/memory.current" 2>/dev/null)
    [ -n "$u" ] && [ -n "$cur" ] || continue
    mem=$((cur - $(val "$d/memory.stat" inactive_file)))
    sw=$(cat "$d/memory.swap.current" 2>/dev/null || echo 0)
    if [ -z "${NAME[$id]}" ]; then
      NAME[$id]=$name; CPU[$id]=0; MEM[$id]=0; SWM[$id]=0; SW0[$id]=$sw
      OOM0[$id]=$(val "$d/memory.events" oom_kill); TH0[$id]=$(val "$d/cpu.stat" nr_throttled)
      RS0[$id]=$(docker inspect -f '{{.RestartCount}}' "$id")
    else
      c=$(((u - U[$id]) * 1000 / (t - T[$id])))
      [ $c -gt ${CPU[$id]} ] && CPU[$id]=$c
    fi
    U[$id]=$u; T[$id]=$t
    [ $mem -gt ${MEM[$id]} ] && MEM[$id]=$mem
    [ $sw -gt ${SWM[$id]} ] && SWM[$id]=$sw
    LIM[$id]=$(cat "$d/memory.max"); OOM[$id]=$(val "$d/memory.events" oom_kill); TH[$id]=$(val "$d/cpu.stat" nr_throttled)
  done < <(docker ps --no-trunc --format '{{.ID}} {{.Names}}')
  sleep 2
done
mib() { [ "$1" = max ] && echo - || echo $(($1 / 1048576)); }
printf '%-24s %8s %10s %10s %10s %10s %8s %8s %10s\n' NAME CPU_MAX% MEM_MAX MEM_LIMIT SWAP_START SWAP_MAX OOM_KILL RESTART THROTTLED
for id in "${!NAME[@]}"; do
  rs=$(docker inspect -f '{{.RestartCount}}' "$id" 2>/dev/null || echo "${RS0[$id]}")
  printf '%-24s %8s %10s %10s %10s %10s %8s %8s %10s\n' "${NAME[$id]}" "$((CPU[$id] / 10)).$((CPU[$id] % 10))" \
    "$(mib ${MEM[$id]})" "$(mib ${LIM[$id]})" "$(mib ${SW0[$id]})" "$(mib ${SWM[$id]})" \
    "$((${OOM[$id]:-0} - ${OOM0[$id]:-0}))" "$((rs - RS0[$id]))" "$((${TH[$id]:-0} - ${TH0[$id]:-0}))"
done | sort
