# -*- coding: utf-8 -*-
"""T5 · 双标改为「先单标，最后再抽」：保证没人重复标自己标过的任务

原来的设置是 Label Studio 一开始随机定 20% 的任务要两人标，边标边派。改成：
  1. --switch-to-single   现在：把 T5 项目改成每条只需 1 人标。已经两人标完的任务保留，计入一致性样本；
                          只标了一次、在等第二个人的任务直接变为完成。
  2. --plan               全部标完后：按固定随机种子补抽任务，凑够 60 条双标；每条分给一个没标过它的人，
                          每人分到的条数尽量平均。只按任务编号抽，不看标注内容（抽法事先写定，论文里如实交代）。
  3. --create             按计划为每个第二标注员建一个小项目「T5-双标-<名字>」，只放分给他的任务；
                          盲标、配置与 T5 相同、看不到第一次的答案。
  评测：python scripts/t17_eval_t5.py --export <T5 导出> --extra-export <各双标项目的导出> ...

计划文件写在 data/annotation_results/（已在 .gitignore，含账号信息）。

用法（在 paper/ 下，令牌同部署脚本：环境变量 LABEL_STUDIO_API_KEY，或运行时粘贴）：
  python scripts/t5_double_annotation.py --url <地址> --switch-to-single
  python scripts/t5_double_annotation.py --url <地址> --plan --export data/annotation_results/<T5 导出>.json
  python scripts/t5_double_annotation.py --url <地址> --create
  python scripts/t5_double_annotation.py --self-test
"""
from __future__ import annotations

import argparse
import collections
import getpass
import importlib.util
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("dep", os.path.join(paths.PAPER, "scripts", "t5_deploy_label_studio.py"))
dep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dep)                  # 复用：LabelStudio 客户端、T5 标题和标记、配置与说明

PLAN = os.path.join(paths.DATA, "annotation_results", "T5_double_plan.json")
TARGET, SEED = 60, 20261014
DOUBLE_TITLE = "T5-双标-{name}"


def who(a):
    c = a.get("completed_by")
    return c.get("id") if isinstance(c, dict) else c


def t5_project(ls):
    found = [p for p in ls.projects() if p.get("title") == dep.TITLE and dep.MARKER in (p.get("description") or "")]
    if len(found) != 1:
        raise SystemExit(f"找到 {len(found)} 个「{dep.TITLE}」项目（应为 1 个）")
    return found[0]


def confirm(msg, assume_yes=False):
    if assume_yes:
        return
    if input(f"{msg}（输入 y 继续）：").strip().lower() != "y":
        raise SystemExit("已取消，没有做任何修改")


# ——— 1. 改成单标 ———
def switch_to_single(ls, assume_yes=False):
    p = t5_project(ls)
    pid = p["id"]
    print(f"项目 {pid}：现在 maximum_annotations={p.get('maximum_annotations')}，"
          f"overlap_cohort_percentage={p.get('overlap_cohort_percentage')}")
    if p.get("maximum_annotations") == 1:
        print("已经是单标，不用改。")
        return 0
    confirm("改成每条只需 1 人标？已经两人标完的任务不受影响")
    ls.call("PATCH", f"/api/projects/{pid}/", json={"maximum_annotations": 1, "overlap_cohort_percentage": 0})
    q = ls.get(pid)
    ok = q.get("maximum_annotations") == 1
    print("已改为单标。" if ok else f"改动没生效：maximum_annotations={q.get('maximum_annotations')}")
    return 0 if ok else 1


# ——— 2. 抽样与分配 ———
def make_plan(tasks: list, people: list, target=TARGET, seed=SEED) -> dict:
    """tasks：T5 导出；people：可以做第二次标注的用户 ID。返回 {"already": [...], "assign": {用户: [任务 ID...]}}"""
    first, already = {}, []
    for t in tasks:
        anns = sorted([a for a in t.get("annotations") or [] if not a.get("was_cancelled")],
                      key=lambda a: a.get("created_at") or "")
        ids = {who(a) for a in anns}
        if len(ids) >= 2:
            already.append(t["id"])
        elif len(ids) == 1:
            first[t["id"]] = who(anns[0])
    need = max(0, target - len(already))
    rng = random.Random(seed)
    pool = sorted(first)                                  # 只按任务编号抽，不看标注内容
    picked = sorted(rng.sample(pool, min(need, len(pool))))
    load = collections.Counter({p: 0 for p in people})
    assign = collections.defaultdict(list)
    for tid in picked:
        cands = [p for p in people if p != first[tid]]
        if not cands:
            raise SystemExit(f"任务 {tid} 找不到第二个标注员（可选的人只有标过它的那位）")
        low = min(load[p] for p in cands)
        pick = rng.choice(sorted([p for p in cands if load[p] == low], key=str))
        assign[pick].append(tid)
        load[pick] += 1
    return {"seed": seed, "target": target, "already_double": already,
            "assign": {str(k): v for k, v in assign.items()}, "first_annotator": {str(k): v for k, v in first.items()}}


# ——— 3. 建双标项目 ———
def create_projects(ls, plan: dict, names: dict, assume_yes=False):
    payload, all_tasks = dep.load_spec()
    by_rid = {t["data"]["record_id"]: t for t in all_tasks}
    t5_tasks = {t["id"]: t for t in ls.call("GET", f"/api/projects/{t5_project(ls)['id']}/export?exportType=JSON&download_all_tasks=true", timeout=120)}
    existing = {p.get("title") for p in ls.projects()}
    todo = []
    for uid, tids in plan["assign"].items():
        name = names.get(int(uid)) if uid.isdigit() else names.get(uid)
        title = DOUBLE_TITLE.format(name=name or f"用户{uid}")
        if title in existing:
            raise SystemExit(f"「{title}」已存在，停下（不改已有项目）")
        tasks = [{"data": by_rid[t5_tasks[tid]["data"]["record_id"]]["data"]} for tid in tids]
        todo.append((uid, title, tasks))
    for uid, title, tasks in todo:
        print(f"  {title}：{len(tasks)} 条（只给用户 {uid} 标）")
    confirm(f"建这 {len(todo)} 个项目？")
    for uid, title, tasks in todo:
        body = {**payload, "title": title, "maximum_annotations": 1, "overlap_cohort_percentage": 0,
                "description": f"论文 T5 双标：只给用户 {uid} 标，他没有标过这些任务。{dep.MARKER}"}
        p = ls.create(body)
        ls.import_tasks(p["id"], tasks)
        print(f"已建 {title}（项目 {p['id']}，{len(tasks)} 条）")
    print("请分别告诉每个人只进自己的那个项目标注；标完后各自导出 JSON，交给 T17 的 --extra-export。")
    return 0


def user_names(ls) -> dict:
    try:
        users = ls.call("GET", "/api/users/?page_size=200")
        users = users.get("results", users) if isinstance(users, dict) else users
        return {u["id"]: (" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username")
                          or (u.get("email") or "").split("@")[0]) for u in users}
    except SystemExit:
        return {}


def self_test() -> int:
    def task(tid, *uids):
        return {"id": tid, "data": {"record_id": f"r{tid}"},
                "annotations": [{"completed_by": u, "created_at": f"2026-10-1{i}T00:00:00Z"} for i, u in enumerate(uids)]}
    tasks = [task(1, 1, 2), task(2, 3, 4)] + [task(10 + i, (1, 1, 1, 2, 3, 4)[i % 6]) for i in range(100)] + [task(999)]
    plan = make_plan(tasks, [1, 2, 3, 4], target=30)
    assigned = [t for v in plan["assign"].values() for t in v]
    assert len(plan["already_double"]) == 2 and len(assigned) == 28 and len(set(assigned)) == 28
    first = {int(k): v for k, v in plan["first_annotator"].items()}
    assert all(first[t] != int(u) for u, ts_ in plan["assign"].items() for t in ts_), "有人分到自己标过的任务"
    loads = [len(v) for v in plan["assign"].values()]
    assert max(loads) - min(loads) <= 1, loads
    assert make_plan(tasks, [1, 2, 3, 4], target=30) == plan                    # 固定种子，结果可复现
    assert 999 not in assigned                                                   # 没人标过的任务不抽
    try:
        make_plan([task(1, 1)], [1], target=1)
        raise AssertionError("只有一个人时应当停下")
    except SystemExit:
        pass
    print("自检通过：已双标的计入、补抽到目标数、不分给本人、负载均衡、固定种子可复现；未联网。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("LABEL_STUDIO_URL"))
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--switch-to-single", action="store_true")
    g.add_argument("--plan", action="store_true")
    g.add_argument("--create", action="store_true")
    g.add_argument("--self-test", action="store_true")
    p.add_argument("--export", help="--plan 用：T5 项目的 JSON 导出（全部标完之后）")
    p.add_argument("--people", help="--plan 用：参与第二次标注的用户 ID，逗号分隔；默认是标过 T5 的所有人")
    p.add_argument("--yes", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not a.url:
        raise SystemExit("需要 --url")
    token = os.environ.get("LABEL_STUDIO_API_KEY") or getpass.getpass("粘贴你的 Label Studio 访问令牌（不会显示）：").strip()
    ls = dep.LabelStudio(a.url, token)
    if a.switch_to_single:
        return switch_to_single(ls, a.yes)
    names = user_names(ls)
    if a.plan:
        if not a.export:
            raise SystemExit("--plan 需要 --export")
        tasks = json.load(io.open(a.export, encoding="utf-8"))
        people = ([int(x) for x in a.people.split(",")] if a.people
                  else sorted({who(x) for t in tasks for x in t.get("annotations") or []}, key=str))
        plan = make_plan(tasks, people)
        json.dump(plan, io.open(PLAN, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"已经两人标完的 {len(plan['already_double'])} 条计入；补抽 {sum(len(v) for v in plan['assign'].values())} 条：")
        for uid, tids in plan["assign"].items():
            print(f"  {names.get(int(uid), '用户 ' + uid)}：{len(tids)} 条")
        print(f"计划已写入 {PLAN}")
        return 0
    if not os.path.exists(PLAN):
        raise SystemExit("还没有计划，先运行 --plan")
    return create_projects(ls, json.load(io.open(PLAN, encoding="utf-8")), names, a.yes)


if __name__ == "__main__":
    raise SystemExit(main())
