#!/bin/bash
# T69 amendment 2（分段并行）：ge69_glm47_r1 的一段，跑约 1 小时 55 分。
# 要作为 harness 的后台任务启动：云端容器空闲会被挂起，只有在跑的后台任务能让它一直开着（nohup 不行）。
# 用法：PUSH=1 bash paper/scripts/t69_part_chunk.sh <p1|p2|p3> <start> <stop>
#   PY：python 解释器（默认 python3）；PUSH=1：跑完把本段的运行文件提交并推到 paper/workspace（只提交这一个文件）。
# 先去掉被打断时留下的半行，再接着跑（跳过已完成的编号）。本段读完打印 DONE；额度用完或密钥无效打印 STOPPED。
# 没有 T66 池文件的会话先跑 scripts/t69_fetch_sample.py，这里会自动改用它重建的样本（样本哈希照样核对）。
set -u
part=$1; start=$2; stop=$3; PY=${PY:-python3}
cd "$(dirname "$0")/.." || exit 1
runs=data/goemotions/t69/runs
f=$runs/ge69_glm47_r1.$part.jsonl
raw=$runs/_raw/ge69_glm47_r1.$part.jsonl
log=$runs/_raw/ge69_glm47_r1.$part.log
mkdir -p "$runs/_raw"
pool_arg=""
[ -f data/goemotions/t66/t66_pool.jsonl ] || pool_arg="--pool data/goemotions/t69/t69_sample.jsonl"
"$PY" - "$f" "$raw" <<'PY'
import io, json, os, sys
for p in sys.argv[1:]:
    if not os.path.exists(p):
        continue
    good, bad = [], 0
    for line in io.open(p, encoding="utf-8").read().split("\n"):
        if line.strip():
            try:
                json.loads(line)
                good.append(line)
            except ValueError:
                bad += 1
    if bad:
        io.open(p, "w", encoding="utf-8", newline="\n").write("".join(x + "\n" for x in good))
        print("dropped", bad, "partial line(s) in", p)
PY
count() { if [ -f "$f" ]; then grep -c . "$f"; else echo 0; fi; }
before=$(count)
echo "$(date -u +%FT%TZ) chunk start: $part [$start, $stop) $before rows"
timeout 6900 "$PY" scripts/t69_glm_runner.py --label ge69_glm47_r1 --model glm-4.7-flash --workers 6 \
  --start "$start" --stop "$stop" --part "$part" $pool_arg >> "$log" 2>&1
code=$?
after=$(count)
echo "$(date -u +%FT%TZ) chunk end: exit $code, $after of $((stop - start)) rows (+$((after - before)))"
if [ "$code" -eq 3 ]; then
  grep -E "STOPPED|Fatal|HTTP" "$log" | tail -n 2 | cut -c1-300
  echo STOPPED
fi
[ "$code" -eq 0 ] && [ "$after" -ge $((stop - start)) ] && echo DONE
if [ "${PUSH:-0}" = 1 ] && [ "$after" -gt "$before" ]; then
  git fetch -q origin paper/workspace && { git merge -q --ff-only FETCH_HEAD 2>/dev/null || git merge -q --no-edit FETCH_HEAD || git merge --abort; }
  git add -f "$f" && git commit -q -m "data(t69): ge69_glm47_r1 第 ${part#p} 段 $after/$((stop - start)) 条" -- "$f"
  for i in 1 2 3 4; do
    out=$(git push -q -u origin paper/workspace 2>&1); rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "pushed $(git rev-parse --short HEAD)"
      break
    fi
    echo "$out" | tail -n 2
    sleep $((2 ** i))
    git fetch -q origin paper/workspace && { git merge -q --no-edit FETCH_HEAD || git merge --abort; }
  done
fi
exit 0
