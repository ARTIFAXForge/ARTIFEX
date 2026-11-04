# 补跑 T61 的 SkillSpan 一致性阶梯（`t48 --pair qwen35`）

这是 C2（Qwen3-8B → Qwen3.5-9B，T61 改动 1）里唯一还没做的分析：SkillSpan 上专家与两个模型、两个模型之间的一致性阶梯（E1）。探索性，只写进附录，只跑一次。

**为什么 11-04 的云端会话没跑**：它要 bge-m3 模型，还要用到 `data/t48/` 下已有的嵌入缓存（只在你电脑上，不进 git）。那个会话的网络策略是会话开始时定的，你后来放开全部域名，它也还是连不上 Hugging Face 和 arXiv。

**规矩**（同 `HANDOFF.md`）：
- 只跑一次 `--final`；
- 跑之前先在 `data/t33/plan_sha256.txt` 追加一行「看结果前的说明」，跑完登记结果文件的校验值；
- 登记表只追加、不改旧行，换行用 LF。

## 1. 最省事：交给本机的 Claude Code

在仓库根目录打开 Claude Code，说：

> 先读 paper/HANDOFF.md，再按 paper/local_run_t48_qwen35.md 第 2 节跑 t48 qwen35：跑前登记，只跑一次 --final，跑后登记校验值，然后提交推送。

## 2. 自己跑（Git Bash，在 `paper/` 下）

**2.0 拉最新代码，设好两个 Python**

拉代码用 `HANDOFF.md` 里绕开代理的写法，把 `push` 换成 `pull`。

```bash
cd paper
PY=../backend/.venv/Scripts/python.exe
TPY=/d/interview-assistant/.venv/Scripts/python.exe
```

`PY` 是后端的虚拟环境；`TPY` 是装了 torch 和 transformers 的那个。`local_paths.json` 里的 `bge_m3_hub` 之前已经填好。

**2.1 核对脚本是登记过的那一版**

```bash
sha256sum scripts/t48_english_e1.py
```

应该打印 `86e51d393ae5509f192315d0dbf1d33b1dc3d572bf652879a116e97078349d91`（登记表里 t48 最后一次登记的值）。不一样就停下来，不要往下跑。

**2.2 写出要嵌入的字符串**

这一步只写名字列表，不算一致性。

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t48_english_e1.py --strings --pair qwen35
```

**2.3 在 CPU 上补算缓存里缺的嵌入**

只补缺的，默认 4 个线程。

```bash
PYTHONIOENCODING=utf-8 $TPY scripts/t48_english_e1.py --embed
```

**2.4 看结果前的说明（追加一行）**

```bash
PYTHONIOENCODING=utf-8 $PY - <<'EOF'
import datetime, hashlib, io
now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
h = hashlib.sha256(open("scripts/t48_english_e1.py", "rb").read()).hexdigest()
line = (f"Pre-look note for t48 --pair qwen35 (T61 amendment 1, exploratory, appendix only), written {now} on the user's "
        f"computer before its one run: scripts/t48_english_e1.py sha256 {h} (unchanged since logged); the strings were "
        f"written with --strings --pair qwen35 and the missing embeddings added to the local cache with --embed (CPU, "
        f"bge-m3 from the local hub); no E1 result for this pair has been computed or seen. Next: --final --pair qwen35 once.\n")
io.open("data/t33/plan_sha256.txt", "a", encoding="utf-8", newline="\n").write(line)
print(line)
EOF
```

**2.5 只跑一次**

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t48_english_e1.py --final --pair qwen35
```

它会写出 `artifacts/t48_e1_skillspan_qwen35.{md,json}`。万一报错退出，先别重跑：把报错发给云端会话，按规矩记一行修复说明再跑。

**2.6 登记结果文件的校验值**

```bash
PYTHONIOENCODING=utf-8 $PY - <<'EOF'
import datetime, hashlib, io
now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
files = ("artifacts/t48_e1_skillspan_qwen35.json", "artifacts/t48_e1_skillspan_qwen35.md")
out = [f"{hashlib.sha256(open(f, 'rb').read()).hexdigest()} *{f}\n" for f in files]
out.append(f"Result of t48 --pair qwen35 (T61 amendment 1, exploratory, appendix only), logged {now} after its one run "
           f"on the user's computer: the two files above.\n")
io.open("data/t33/plan_sha256.txt", "a", encoding="utf-8", newline="\n").writelines(out)
print("".join(out))
EOF
```

**2.7 提交、推送**

```bash
git add artifacts/t48_e1_skillspan_qwen35.json artifacts/t48_e1_skillspan_qwen35.md
git add -f data/t33/plan_sha256.txt
git commit -m "data(paper): T61 探索组 SkillSpan 一致性阶梯（t48 --pair qwen35，本机跑一次），结果校验值已登记"
```

推送用 `HANDOFF.md` 里绕开代理的那条命令。`data/t48/` 下的缓存不进 git，不用管。

推完告诉云端会话。它会把结果写进 v3 和会议版的附录 G，并删掉局限性里「还没算」那句。

## 3. 也可以交给新开的云端会话

网络设置放开以后，新开的云端会话应该连得上 Hugging Face。说：

> 先读 paper/HANDOFF.md，按 paper/local_run_t48_qwen35.md 第 3 节在云端跑 t48 qwen35，我同意下载 bge-m3。

云端的做法：
1. 从 Hugging Face 下 `BAAI/bge-m3`（约 2.3 GB），装 CPU 版 torch 和 transformers；
2. 用环境变量 `ARTIFEX_PAPER_BGE_M3_HUB` 指向下载目录；
3. 按第 2 节的 2.1–2.7 做，不用绕代理。

云端没有你的嵌入缓存，要在 CPU 上把这一对用到的字符串全算一遍：同一个模型、同一段代码，和本机算的只会在最后几位小数上不同。这一点和模型的版本号一起写进看结果前的说明。
