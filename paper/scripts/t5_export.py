# -*- coding: utf-8 -*-
"""T5 · 标完后导出：T5 项目和各「T5-双标-*」项目的全部任务与标注，外加用户名单（只读，不改服务器上的任何东西）

导出写在 data/annotation_results/（已在 .gitignore，含账号信息）：
  T5_export_<时间>.json             T5 项目的 JSON 导出（含没人标的任务，用来核对 300 条是否都标了）
  T5_double_<项目ID>_<时间>.json    每个双标项目一份（还没建双标项目时没有）
  LS_users.json                     用户 ID → 名字（双标分配、T6 分配时对人用）
  T5_export_record.json             每次导出的项目、条数、sha256、导出时间，逐次追加（论文写「冻结于某次导出」）

令牌同部署脚本：环境变量 LABEL_STUDIO_API_KEY，或运行时从隐藏输入框粘贴（不回显、不写盘、不打印）。

用法（在 paper/ 下）：
  python scripts/t5_export.py --url <地址>
  python scripts/t5_export.py --self-test        （模拟接口，不联网）
"""
from __future__ import annotations

import argparse
import collections
import datetime
import getpass
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("dbl", os.path.join(paths.PAPER, "scripts", "t5_double_annotation.py"))
dbl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dbl)                  # 复用：LabelStudio 客户端（dbl.dep）、找 T5 项目、用户名单、双标项目名

OUT = os.path.join(paths.DATA, "annotation_results")
RECORD = "T5_export_record.json"
DOUBLE_PREFIX = dbl.DOUBLE_TITLE.split("{")[0]          # 「T5-双标-」


def write(path, obj) -> str:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    with open(path, "wb") as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


def summarize(tasks: list) -> dict:
    people = [{dbl.who(a) for a in t.get("annotations") or [] if not a.get("was_cancelled")} for t in tasks]
    return {"tasks": len(tasks), "annotated": sum(1 for s in people if s), "two_or_more": sum(1 for s in people if len(s) >= 2),
            "cancelled": sum(1 for t in tasks for a in t.get("annotations") or [] if a.get("was_cancelled")),
            "record_ids": len({(t.get("data") or {}).get("record_id") for t in tasks}),
            "by_user": collections.Counter(u for s in people for u in s)}


def export_all(ls, out=OUT, now=None) -> dict:
    now = now or datetime.datetime.now()
    stamp = now.strftime("%Y%m%d-%H%M")
    os.makedirs(out, exist_ok=True)
    targets = [(dbl.t5_project(ls), f"T5_export_{stamp}.json")]
    for p in sorted(ls.projects(), key=lambda p: p["id"]):
        if (p.get("title") or "").startswith(DOUBLE_PREFIX) and dbl.dep.MARKER in (p.get("description") or ""):
            targets.append((p, f"T5_double_{p['id']}_{stamp}.json"))
    names = dbl.user_names(ls)
    run = {"exported_at": now.isoformat(timespec="seconds"), "files": []}
    for p, name in targets:
        tasks = ls.call("GET", f"/api/projects/{p['id']}/export?exportType=JSON&download_all_tasks=true", timeout=300)
        sha = write(os.path.join(out, name), tasks)
        s = summarize(tasks)
        run["files"].append({"file": name, "project_id": p["id"], "title": p.get("title"), "sha256": sha,
                             **{k: v for k, v in s.items() if k != "by_user"}})
        print(f"{p.get('title')}（项目 {p['id']}）：{s['tasks']} 条任务，已标 {s['annotated']}，"
              f"两人及以上标过 {s['two_or_more']}，跳过/作废的标注 {s['cancelled']} → {name}")
        print("  按人：" + "，".join(f"{names.get(u, '用户 ' + str(u))} {n}" for u, n in s["by_user"].most_common()))
        if s["annotated"] < s["tasks"]:
            print(f"  还没人标的任务：{s['tasks'] - s['annotated']} 条")
    write(os.path.join(out, "LS_users.json"), {str(k): v for k, v in sorted(names.items())})
    path = os.path.join(out, RECORD)
    runs = json.load(io.open(path, encoding="utf-8")) if os.path.exists(path) else []
    write(path, runs + [run])
    print(f"用户名单 {len(names)} 人 → LS_users.json；导出记录已追加到 {RECORD}")
    return run


class _FakeLS:
    def __init__(self, projects, exports, users):
        self._projects, self._exports, self._users = projects, exports, users

    def projects(self):
        return self._projects

    def call(self, method, path, **kw):
        assert method == "GET", "导出脚本只能读"
        if path.startswith("/api/users/"):
            return self._users
        return self._exports[int(path.split("/")[3])]


def self_test() -> int:
    def task(tid, *uids):
        return {"id": tid, "data": {"record_id": f"r{tid}"},
                "annotations": [{"completed_by": {"id": u}, "was_cancelled": False} for u in uids]}
    marker = dbl.dep.MARKER
    projects = [{"id": 10, "title": dbl.dep.TITLE, "description": "论文 T5 " + marker},
                {"id": 11, "title": DOUBLE_PREFIX + "甲", "description": marker},
                {"id": 12, "title": DOUBLE_PREFIX + "乙", "description": "别人建的"},       # 没有标记：不导出
                {"id": 13, "title": "其他项目", "description": ""}]
    exports = {10: [task(1, 7, 8), task(2, 9), task(3)], 11: [task(1, 10)]}
    ls = _FakeLS(projects, exports, [{"id": 7, "username": "a"}, {"id": 8, "first_name": "乙"}])
    tmp = tempfile.mkdtemp(prefix="t5_export_selftest_")
    try:
        run = export_all(ls, out=tmp, now=datetime.datetime(2026, 10, 28, 12, 0))
        assert sorted(os.listdir(tmp)) == sorted(["LS_users.json", "T5_double_11_20261028-1200.json",
                                                  "T5_export_20261028-1200.json", RECORD]), os.listdir(tmp)
        f0 = run["files"][0]
        assert (f0["tasks"], f0["annotated"], f0["two_or_more"], f0["record_ids"]) == (3, 2, 1, 3), f0
        assert hashlib.sha256(open(os.path.join(tmp, f0["file"]), "rb").read()).hexdigest() == f0["sha256"]
        assert json.load(io.open(os.path.join(tmp, f0["file"]), encoding="utf-8")) == exports[10]
        export_all(ls, out=tmp, now=datetime.datetime(2026, 10, 28, 13, 0))
        assert len(json.load(io.open(os.path.join(tmp, RECORD), encoding="utf-8"))) == 2, "导出记录应逐次追加"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("自检通过：只导出 T5 和带标记的双标项目、条数统计、sha256 与文件一致、记录逐次追加；未联网。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("LABEL_STUDIO_URL"))
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not a.url:
        raise SystemExit("需要 --url")
    token = os.environ.get("LABEL_STUDIO_API_KEY") or getpass.getpass("粘贴你的 Label Studio 访问令牌（不会显示）：").strip()
    export_all(dbl.dep.LabelStudio(a.url, token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
