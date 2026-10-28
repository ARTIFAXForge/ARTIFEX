# -*- coding: utf-8 -*-
"""T6 · 标注一致性：按人建项目，保证每条都不分给它第一轮的标注员

T6 抽了 200 条第一轮复核过的任务（data/annotation_samples/T6_iaa_200_index.jsonl），分两臂：
  A 臂 99 条：看得到模型预测，和第一轮一样是复核（沿用第一轮的两套原配置：金标、难例）
  B 臂 101 条：盲标（T6B_blind_label_config.xml，等级只有 5 级，才能和第一轮比）
两臂唯一的差别应当是「看不看得到预测」：说明文字相同，都按《标注规程》作答。

Label Studio 社区版不能把任务派给指定的人，所以给每个人建自己的项目，只放分给他的任务：
  T6A-金标-<名字>、T6A-难例-<名字>、T6B-盲标-<名字>（某人在某一类里没分到任务就不建）
分配规则（事先写定）：每条只分给不是它第一轮标注员的人；两臂分别平均负载；固定随机种子，可复现；
只按任务编号分，不看任何内容。

  --list-users                  列出 Label Studio 账号（ID 与名字），用来确定 --people
  --plan --people 7,8,9,10      生成分配计划，写到 data/annotation_results/T6_plan.json（不进库，含账号）
  --create                      按计划建项目、导入任务（不改任何已有项目）
  --self-test                   离线自检

标完后各人导出 JSON：A 臂的交给 t6_kappa.py --arm-a，B 臂的交给 --arm-b（都可以给多份）。

用法（在 paper/ 下；令牌同 T5 部署脚本：环境变量 LABEL_STUDIO_API_KEY，或运行时粘贴）：
  python scripts/t6_deploy_label_studio.py --url <地址> --list-users
  python scripts/t6_deploy_label_studio.py --url <地址> --plan --people 7,8,9,10
  python scripts/t6_deploy_label_studio.py --url <地址> --create
  python scripts/t6_deploy_label_studio.py --self-test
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
_spec.loader.exec_module(dep)                  # 复用：LabelStudio 客户端、标注规程转成的项目说明

S = os.path.join(paths.DATA, "annotation_samples")
INDEX = os.path.join(S, "T6_iaa_200_index.jsonl")
SOURCES = {  # 类别 → (任务文件, 配置, 是否显示预测, 标题前缀)
    "A_gold": ("T6_armA_gold_tasks_with_predictions.json", "T6_armA_gold_label_config.xml", True, "T6A-金标"),
    "A_hard": ("T6_armA_hard_tasks_with_predictions.json", "T6_armA_hard_label_config.xml", True, "T6A-难例"),
    "B": ("T6_armB_blind.json", "T6B_blind_label_config.xml", False, "T6B-盲标"),
}
PLAN = os.path.join(paths.DATA, "annotation_results", "T6_plan.json")
MARKER = "[paper/workspace · T6]"
SEED = 20261021


def kind_of(row: dict) -> str:
    if not row["arm"].startswith("A"):
        return "B"
    return "A_gold" if row["project"] == "JD-Gold-Review" else "A_hard"


def make_plan(index: list, people: list, seed: int = SEED) -> dict:
    """两臂分别分配：每条给一个不是它第一轮标注员的人，挑当前这一臂里分到最少的（平手时用固定种子随机挑）；
    最后把分得最多的人手里、可以转给分得最少的人的任务挪过去，直到两人相差不超过 1 条。"""
    rng = random.Random(seed)
    assign = {k: collections.defaultdict(list) for k in SOURCES}
    for arm in ("A", "B"):
        rows = sorted((r for r in index if r["arm"].startswith(arm)), key=lambda r: r["task_id"])
        load = collections.Counter({p: 0 for p in people})
        holder = {}
        for r in rows:
            cands = [p for p in people if p != r["first_annotator"]]
            if not cands:
                raise SystemExit(f"任务 {r['task_id']} 找不到第二个标注员（可选的人只有它第一轮的标注员）")
            low = min(load[p] for p in cands)
            holder[r["task_id"]] = rng.choice(sorted(p for p in cands if load[p] == low))
            load[holder[r["task_id"]]] += 1
        by_id = {r["task_id"]: r for r in rows}
        while True:
            hi = max(people, key=lambda p: (load[p], -p))
            lo = min(people, key=lambda p: (load[p], p))
            movable = sorted(t for t, p in holder.items() if p == hi and by_id[t]["first_annotator"] != lo)
            if load[hi] - load[lo] <= 1 or not movable:
                break
            holder[movable[0]] = lo
            load[hi] -= 1
            load[lo] += 1
        for t, p in sorted(holder.items()):
            assign[kind_of(by_id[t])][p].append(by_id[t]["record_id"])
    return {"seed": seed, "people": people,
            "assign": {k: {str(p): v for p, v in d.items()} for k, d in assign.items()},
            "first_annotator": {r["record_id"]: r["first_annotator"] for r in index}}


def load_sources() -> dict:
    out = {}
    for kind, (tasks_file, config_file, show, prefix) in SOURCES.items():
        tasks = json.load(io.open(os.path.join(S, tasks_file), encoding="utf-8"))
        by_rid = {t["data"]["record_id"]: t for t in tasks}
        if len(by_rid) != len(tasks):
            raise SystemExit(f"{tasks_file} 里 record_id 有重复")
        if show and any(not t.get("predictions") for t in tasks):
            raise SystemExit(f"{tasks_file}：A 臂任务应当带模型预测")
        if not show and any(set(t) - {"data"} for t in tasks):
            raise SystemExit(f"{tasks_file}：B 臂是盲标，任务里只能有 data")
        out[kind] = {"tasks": by_rid, "config": io.open(os.path.join(S, config_file), encoding="utf-8").read(),
                     "show": show, "prefix": prefix}
    return out


def build_projects(plan: dict, sources: dict, names: dict, instruction: str) -> list:
    todo = []
    for kind, per in plan["assign"].items():
        src = sources[kind]
        for uid, rids in sorted(per.items()):
            if not rids:
                continue
            name = names.get(int(uid)) or f"用户{uid}"
            tasks = []
            for rid in rids:
                t = src["tasks"][rid]
                tasks.append(t if src["show"] else {"data": t["data"]})
            todo.append({"uid": uid, "kind": kind, "tasks": tasks, "body": {
                "title": f"{src['prefix']}-{name}",
                "description": (f"论文 T6 {'A 臂（看得到模型预测，按复核方式作答）' if src['show'] else 'B 臂（盲标）'}："
                                f"只给用户 {uid} 标，他不是这些任务第一轮的标注员。按《标注规程》作答。{MARKER}"),
                "label_config": src["config"], "expert_instruction": instruction,
                "show_collab_predictions": src["show"], "maximum_annotations": 1, "overlap_cohort_percentage": 0,
                "show_instruction": True, "show_skip_button": False, "enable_empty_annotation": False,
            }})
    return todo


def create_projects(ls, todo: list, assume_yes=False) -> int:
    existing = {p.get("title") for p in ls.projects()}
    clash = [p["body"]["title"] for p in todo if p["body"]["title"] in existing]
    if clash:
        raise SystemExit(f"这些项目已存在，停下（不改已有项目）：{clash}")
    for p in todo:
        print(f"  {p['body']['title']}：{len(p['tasks'])} 条")
    if not assume_yes and input(f"建这 {len(todo)} 个项目？（输入 y 继续）：").strip().lower() != "y":
        raise SystemExit("已取消，没有做任何修改")
    for p in todo:
        proj = ls.create(p["body"])
        ls.import_tasks(proj["id"], p["tasks"])
        print(f"已建 {p['body']['title']}（项目 {proj['id']}，{len(p['tasks'])} 条）")
    print("请告诉每个人只进带自己名字的项目；标完后各自导出 JSON。")
    return 0


def user_names(ls) -> dict:
    users = ls.call("GET", "/api/users/?page_size=200")
    users = users.get("results", users) if isinstance(users, dict) else users
    return {u["id"]: (" ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or u.get("username")
                      or (u.get("email") or "").split("@")[0]) for u in users}


def self_test() -> int:
    index = [json.loads(l) for l in io.open(INDEX, encoding="utf-8") if l.strip()]
    plan = make_plan(index, [7, 8, 9, 10])
    first = plan["first_annotator"]
    flat = [(int(u), rid, k) for k, per in plan["assign"].items() for u, rids in per.items() for rid in rids]
    assert len(flat) == 200 and len({rid for _, rid, _ in flat}) == 200, "每条恰好分一次"
    assert all(first[rid] != u for u, rid, _ in flat), "有人分到自己第一轮标过的任务"
    for arm in ("A", "B"):
        loads = collections.Counter(u for u, _, k in flat if k.startswith(arm))
        assert max(loads.values()) - min(loads.values()) <= 1, (arm, loads)
    assert make_plan(index, [7, 8, 9, 10]) == plan, "固定种子应当可复现"
    sources = load_sources()
    assert {k: len(v["tasks"]) for k, v in sources.items()} == {"A_gold": 52, "A_hard": 47, "B": 101}
    todo = build_projects(plan, sources, {7: "甲", 8: "乙"}, "<p>说明</p>")
    assert all(("predictions" in t) == p["body"]["show_collab_predictions"] for p in todo for t in p["tasks"])
    assert {p["body"]["title"].split("-")[-1] for p in todo} >= {"甲", "乙", "用户9", "用户10"}

    class FakeLS:
        def __init__(self):
            self.made = []

        def projects(self):
            return [{"title": "T5-盲标测试集"}]

        def create(self, body):
            self.made.append(body["title"])
            return {"id": len(self.made)}

        def import_tasks(self, pid, tasks):
            assert tasks

    fake = FakeLS()
    create_projects(fake, todo, assume_yes=True)
    assert len(fake.made) == len(todo)
    try:
        make_plan(index, [7])
        raise AssertionError("只有一个人时，他第一轮标过的任务应当无人可分")
    except SystemExit:
        pass
    print(f"自检通过：200 条每条分一次、不分给第一轮的标注员、两臂负载均衡、固定种子可复现；"
          f"A 臂带预测、B 臂不带；建项目流程正常（{len(todo)} 个项目）。未联网。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("LABEL_STUDIO_URL"))
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--list-users", action="store_true")
    g.add_argument("--plan", action="store_true")
    g.add_argument("--create", action="store_true")
    g.add_argument("--self-test", action="store_true")
    p.add_argument("--people", help="--plan 用：参与 T6 的 Label Studio 用户 ID，逗号分隔")
    p.add_argument("--yes", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not a.url:
        raise SystemExit("需要 --url")
    token = os.environ.get("LABEL_STUDIO_API_KEY") or getpass.getpass("粘贴你的 Label Studio 访问令牌（不会显示）：").strip()
    ls = dep.LabelStudio(a.url, token)
    names = user_names(ls)
    if a.list_users:
        for uid, name in sorted(names.items()):
            print(f"  {uid}\t{name}")
        return 0
    if a.plan:
        if not a.people:
            raise SystemExit("--plan 需要 --people（先用 --list-users 看账号）")
        people = [int(x) for x in a.people.split(",")]
        index = [json.loads(l) for l in io.open(INDEX, encoding="utf-8") if l.strip()]
        plan = make_plan(index, people)
        os.makedirs(os.path.dirname(PLAN), exist_ok=True)
        json.dump(plan, io.open(PLAN, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        for kind, per in plan["assign"].items():
            print(f"{kind}：" + "，".join(f"{names.get(int(u), '用户' + u)} {len(r)} 条" for u, r in sorted(per.items())))
        print(f"计划已写入 {PLAN}")
        return 0
    if not os.path.exists(PLAN):
        raise SystemExit("还没有计划，先运行 --plan")
    plan = json.load(io.open(PLAN, encoding="utf-8"))
    instruction = dep.guide_html(io.open(dep.GUIDE, encoding="utf-8").read())
    return create_projects(ls, build_projects(plan, load_sources(), names, instruction), a.yes)


if __name__ == "__main__":
    raise SystemExit(main())
