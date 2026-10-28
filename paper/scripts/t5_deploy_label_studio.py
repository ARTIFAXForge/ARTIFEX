# -*- coding: utf-8 -*-
"""T5 · 在 Label Studio 上新建「T5-盲标测试集」项目并导入 300 条任务。

设置按 data/annotation_samples/标注规程.md 第六节：
  标注配置 T5_blind_label_config.xml；不导入预测，也不向标注员显示预测；
  每任务标注数 2、重叠比例 20%（约 60 条双标）；任务随机顺序；不允许跳过；
  项目说明 = 规程第一到五节。
只新建项目，绝不修改已有项目：同名项目已存在就停下（--resume 只用于本脚本建好、但还没导入任务的空项目）。

令牌在运行时从隐藏输入框粘贴（不回显、不写盘、不打印），也可以放在环境变量 LABEL_STUDIO_API_KEY 里。
旧式 Access Token 和新式 Personal Access Token（JWT，会先换成短期 access token）都支持。
服务器地址用 --url 传入，不写进仓库。

用法（在 paper/ 下）：
  python scripts/t5_deploy_label_studio.py --self-test              离线自检：对本机模拟的接口跑完整流程
  python scripts/t5_deploy_label_studio.py --check-local            只检查本地文件、打印要建的项目，不联网
  python scripts/t5_deploy_label_studio.py --url <地址> --dry-run   再加上登录和同名项目检查，不创建
  python scripts/t5_deploy_label_studio.py --url <地址>             真建（会再问一次确认）
"""
from __future__ import annotations

import argparse
import datetime
import getpass
import html
import io
import json
import os
import re
import sys
import threading
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
KIT = os.path.join(paths.DATA, "annotation_samples")
CONFIG = os.path.join(KIT, "T5_blind_label_config.xml")
TASKS = os.path.join(KIT, "T5_test_set_300_blind.json")
GUIDE = os.path.join(KIT, "标注规程.md")
RECORD = os.path.join(paths.DATA, "annotation_results", "T5_deploy_record.json")   # 目录已在 .gitignore 里

TITLE = "T5-盲标测试集"
MARKER = "[paper/workspace · T5]"
EXPECTED_TASKS = 300
SETTINGS = {                                      # 规程第六节
    "show_skip_button": False,                    # 不允许跳过
    "sampling": "Uniform sampling",               # 任务随机顺序
    "maximum_annotations": 2,                     # 每任务标注数 2
    "overlap_cohort_percentage": 20,              # 其中 20% 的任务双标
    "show_collab_predictions": False,             # 盲标：不显示预测
    "show_instruction": True,                     # 开标前先看说明
}


# ——— 本地文件 ———

def guide_html(md: str) -> str:
    """规程第一到五节转成 HTML（只处理规程里用到的写法：标题、表格、列表、加粗、行内代码）。"""
    m = re.search(r"^## 一、.*?(?=^## 六、)", md, flags=re.S | re.M)
    if not m:
        raise SystemExit("标注规程.md 里找不到第一到五节")

    def inline(s: str) -> str:
        s = html.escape(s, quote=False)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", s)

    out, para, table, lists = [], [], [], []

    def flush_para():
        if para:
            out.append("<p>" + "<br>".join(inline(x) for x in para) + "</p>")
            para.clear()

    def flush_table():
        if table:
            rows = [r for r in table if not re.fullmatch(r"\|?[\s:|-]+\|?", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            body = "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{inline(c)}</{'th' if i == 0 else 'td'}>"
                                           for c in row) + "</tr>" for i, row in enumerate(cells))
            out.append(f'<table border="1" cellpadding="4" style="border-collapse:collapse">{body}</table>')
            table.clear()

    def close_lists(depth=0):
        while len(lists) > depth:
            out.append(f"</li></{lists.pop()}>")

    for line in m.group(0).splitlines():
        item = re.match(r"^(\s*)(\d+\.|-) (.*)$", line)
        if line.startswith("|"):
            flush_para(); close_lists(); table.append(line)
            continue
        flush_table()
        if line.startswith("#"):
            flush_para(); close_lists()
            level = min(len(line) - len(line.lstrip("#")) + 1, 6)
            out.append(f"<h{level}>{inline(line.lstrip('#').strip())}</h{level}>")
        elif item:
            flush_para()
            depth = 1 if len(item.group(1)) >= 2 else 0
            tag = "ol" if item.group(2)[0].isdigit() else "ul"
            if len(lists) > depth + 1:
                close_lists(depth + 1)
            if len(lists) == depth + 1:
                out.append("</li><li>")
            else:
                out.append(f"<{tag}><li>")
                lists.append(tag)
            out.append(inline(item.group(3)))
        elif not line.strip() or line.strip() == "---":
            flush_para(); close_lists()
        else:
            close_lists(); para.append(line)
    flush_para(); flush_table(); close_lists()
    return "\n".join(out)


def load_spec() -> tuple[dict, list]:
    config = io.open(CONFIG, encoding="utf-8").read()
    root = ET.fromstring(config)
    refs = {e.get("value")[1:] for e in root.iter() if (e.get("value") or "").startswith("$")}
    tasks = json.load(io.open(TASKS, encoding="utf-8"))
    problems = []
    if len(tasks) != EXPECTED_TASKS:
        problems.append(f"任务数 {len(tasks)}，应为 {EXPECTED_TASKS}")
    if any(set(t) - {"data"} for t in tasks):
        problems.append("任务里带了 data 以外的字段（盲标不能导入预测或标注）")
    missing = sorted({r for t in tasks for r in refs if r not in t.get("data", {})})
    if missing:
        problems.append(f"配置引用的字段在任务里缺失：{missing}")
    ids = [t["data"].get("record_id") for t in tasks]
    if len(set(ids)) != len(ids):
        problems.append("record_id 有重复")
    if problems:
        raise SystemExit("本地文件检查没通过：\n  - " + "\n  - ".join(problems))
    payload = {"title": TITLE,
               "description": f"论文 T5：300 条独立测试集盲标，按《标注规程》作答。{MARKER}",
               "label_config": config,
               "expert_instruction": guide_html(io.open(GUIDE, encoding="utf-8").read()),
               **SETTINGS}
    return payload, tasks


# ——— Label Studio 接口 ———

def normalize_token(raw: str) -> tuple[str, str]:
    """去掉粘贴时常带进来的空白、换行、控制字符、引号和 Bearer/Token 前缀，并判断令牌类型。"""
    t = "".join(ch for ch in raw if ch.isprintable() and not ch.isspace()).strip("'\"")
    t = re.sub(r"^(?:Bearer|Token)(?=eyJ|[0-9a-fA-F]{40}$)", "", t, flags=re.I)
    if re.fullmatch(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", t):
        return t, "pat"
    if re.fullmatch(r"[0-9a-fA-F]{40}", t):
        return t, "legacy"
    return t, "unknown"


class LabelStudio:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.trust_env = False                  # 不走环境变量里的代理，直连服务器
        self._token, kind = normalize_token(token)
        if kind == "unknown":                     # 只报长度，不显示内容
            raise SystemExit(f"读到的内容不像 Label Studio 令牌（{len(self._token)} 个字符），多半是没粘贴上："
                             "Windows 控制台的隐藏输入框里按 Ctrl+V 常常粘不进去，请改用鼠标右键粘贴；"
                             "或者先运行 $env:LABEL_STUDIO_API_KEY = Get-Clipboard 再运行本脚本。")
        self.pat = kind == "pat"
        print(f"令牌类型：{'Personal Access Token' if self.pat else '旧式 Access Token'}")
        if self.pat:
            self._refresh()
        else:
            self.s.headers["Authorization"] = f"Token {self._token}"

    def _refresh(self):
        r = self._send("POST", "/api/token/refresh", json={"refresh": self._token}, auth=False)
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code != 200 or "access" not in body:
            detail = body.get("detail") if isinstance(body, dict) else ""
            raise SystemExit(f"Personal Access Token 换取 access token 失败（HTTP {r.status_code}"
                             f"{'：' + detail if detail else ''}）：令牌可能已作废，或者没复制完整")
        self.s.headers["Authorization"] = f"Bearer {body['access']}"

    def _send(self, method, path, auth=True, **kw):
        kw.setdefault("timeout", 60)
        try:
            r = self.s.request(method, self.url + path, **kw)
            if r.status_code == 404:              # 不同版本的路由对结尾斜杠要求不同
                alt = path[:-1] if path.endswith("/") else path + "/"
                r = self.s.request(method, self.url + alt, **kw)
            if auth and r.status_code == 401 and self.pat:   # access token 只有几分钟，过期就换新的再试一次
                self._refresh()
                r = self.s.request(method, self.url + path, **kw)
        except requests.RequestException as e:
            raise SystemExit(f"{method} {path} 连接失败：{e.__class__.__name__}（检查地址和网络）")
        return r

    def call(self, method, path, ok=(200, 201), **kw):
        r = self._send(method, path, **kw)
        if r.status_code == 401:
            hint = "" if self.pat else "；如果组织关闭了旧式令牌，请在 Account & Settings 里生成 Personal Access Token 再试"
            raise SystemExit(f"令牌被拒绝（HTTP 401）{hint}")
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} 失败：HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else {}

    def whoami(self):
        return self.call("GET", "/api/current-user/whoami")

    def projects(self):
        out, path = [], "/api/projects/?page_size=100"
        while path:
            d = self.call("GET", path)
            if isinstance(d, list):
                return out + d
            out += d.get("results", [])
            nxt = d.get("next")
            path = nxt[len(self.url):] if nxt and nxt.startswith(self.url) else None
        return out

    def create(self, payload):
        return self.call("POST", "/api/projects/", json=payload)

    def get(self, pid):
        return self.call("GET", f"/api/projects/{pid}/")

    def import_tasks(self, pid, tasks):
        return self.call("POST", f"/api/projects/{pid}/import", json=tasks, timeout=300)

    def overlap_count(self, pid):
        """重叠为 2 的任务数；老版本的任务接口不返回 overlap 时给 None。"""
        n, page, total = 0, 1, None
        while True:
            d = self.call("GET", f"/api/tasks/?project={pid}&page_size=100&page={page}")
            tasks = d.get("tasks", d.get("results", [])) if isinstance(d, dict) else d
            if not tasks or "overlap" not in tasks[0]:
                return None if page == 1 else n
            n += sum(1 for t in tasks if (t.get("overlap") or 1) > 1)
            total = d.get("total") if isinstance(d, dict) else None
            if total is None or page * 100 >= total:
                return n
            page += 1


def verify(ls: LabelStudio, pid: int, payload: dict) -> list[str]:
    p = ls.get(pid)
    bad = [f"{k} = {p.get(k)!r}（应为 {v!r}）" for k, v in SETTINGS.items() if p.get(k) != v]
    if " ".join((p.get("label_config") or "").split()) != " ".join(payload["label_config"].split()):
        bad.append("标注配置与 T5_blind_label_config.xml 不一致")
    if not p.get("expert_instruction"):
        bad.append("项目说明为空")
    n = p.get("task_number")
    if n is not None and n != EXPECTED_TASKS:
        bad.append(f"任务数 {n}（应为 {EXPECTED_TASKS}）")
    return bad


# ——— 主流程 ———

def deploy(url, token, dry_run=False, resume=False, assume_yes=False, record=RECORD) -> int:
    payload, tasks = load_spec()
    ls = LabelStudio(url, token)
    me = ls.whoami()
    print(f"已登录：账号 ID {me.get('id')}")
    same = [p for p in ls.projects() if p.get("title") == TITLE]
    target = None
    if same:
        p = ls.get(same[0]["id"])                 # 列表接口未必带任务数，以详情为准
        ours_and_empty = MARKER in (p.get("description") or "") and p.get("task_number") == 0
        if not (resume and ours_and_empty and len(same) == 1):
            print(f"已经有同名项目「{TITLE}」（ID {p.get('id')}，任务 {p.get('task_number')} 条），不会改动它。")
            print("如果那是本脚本建好但导入失败的空项目，加 --resume 继续导入；否则先在界面里确认它的来历。")
            return 1
        target = p["id"]
        print(f"续跑：项目 ID {target} 是本脚本建的空项目，只导入任务。")
    elif resume:
        print("没有找到要续跑的项目。")
        return 1
    if dry_run:
        print(f"预演通过：登录正常，没有同名项目，本地文件无误。去掉 --dry-run 即可{'导入' if target else '创建'}。")
        return 0
    if not assume_yes:
        ans = input(f"确认在 {url} {'向项目 ' + str(target) + ' 导入' if target else '新建项目「' + TITLE + '」并导入'} "
                    f"{len(tasks)} 条任务？输入 yes 继续：").strip().lower()
        if ans != "yes":
            print("已取消，什么都没做。")
            return 1
    if target is None:
        target = ls.create(payload)["id"]
        print(f"已建项目「{TITLE}」，ID {target}")
    try:
        res = ls.import_tasks(target, tasks)
    except SystemExit as e:
        print(f"导入失败：{e}\n项目 ID {target} 已建好。重跑同一命令并加 --resume 继续导入；"
              "如果其实已经导入成功（只是回复没收到），--resume 会看到任务数不为 0 而停下，到界面里确认一下即可。")
        return 1
    print(f"已导入 {res.get('task_count')} 条任务")
    bad = verify(ls, target, payload)
    ov = ls.overlap_count(target)
    if ov is not None:
        print(f"双标任务：{ov} 条（规程设定约 {EXPECTED_TASKS * SETTINGS['overlap_cohort_percentage'] // 100} 条）")
    os.makedirs(os.path.dirname(record), exist_ok=True)
    json.dump({"project_id": target, "title": TITLE, "project_url": f"{ls.url}/projects/{target}/data",
               "deployed_at": datetime.datetime.now().isoformat(timespec="seconds"),
               "task_count": res.get("task_count"), "double_annotated_tasks": ov, "settings": SETTINGS},
              io.open(record, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    if bad:
        print("⚠️ 设置核对有出入（项目已建好，请在界面的 Settings 里手动改正）：\n  - " + "\n  - ".join(bad))
        return 1
    print(f"核对通过：设置、配置、说明、任务数都与规程一致。\n项目地址：{ls.url}/projects/{target}/data")
    return 0


# ——— 离线自检：本机模拟的 Label Studio 接口 ———

class _Fake(BaseHTTPRequestHandler):
    state: dict = {}

    def log_message(self, *a):
        pass

    def _reply(self, code, obj=None):
        body = json.dumps(obj if obj is not None else {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        st, h = self.state, self.headers.get("Authorization", "")
        if h == "Token 0123456789abcdef0123456789abcdef01234567":
            return True
        if h == f"Bearer {st['access']}":
            if st.get("expire_next"):             # 模拟 access token 过期一次
                st["expire_next"] = False
                return False
            return True
        return False

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")

    def do_POST(self):
        st, path = self.state, self.path.rstrip("/")
        if path == "/api/token/refresh":
            if self._body() == {"refresh": "eyJfake.pat.token"}:
                st["access"] = f"acc-{st.setdefault('n_refresh', 0) + 1}"
                st["n_refresh"] += 1
                return self._reply(200, {"access": st["access"]})
            return self._reply(401)
        if not self._authed():
            return self._reply(401)
        if path == "/api/projects":
            d = self._body()
            if not str(d.get("label_config", "")).startswith("<View"):
                return self._reply(400, {"label_config": "invalid"})
            pid = len(st["projects"]) + 1
            st["projects"][pid] = {**d, "id": pid, "task_number": 0}
            st["tasks"][pid] = []
            return self._reply(201, st["projects"][pid])
        m = re.fullmatch(r"/api/projects/(\d+)/import", path)
        if m:
            pid = int(m.group(1))
            if st.get("fail_import"):
                st["fail_import"] = False
                self._body()                      # 读完请求再回错误，模拟服务器端报错
                return self._reply(500, {"detail": "boom"})
            if st.get("drop_import"):
                st["drop_import"] = False
                self._body()                      # 模拟导入途中断线：不回复，直接断开
                self.close_connection = True
                return
            tasks, p = self._body(), st["projects"][pid]
            k = round(len(tasks) * p["overlap_cohort_percentage"] / 100)
            st["tasks"][pid] = [{"id": i, "data": t["data"], "overlap": p["maximum_annotations"] if i < k else 1}
                                for i, t in enumerate(tasks)]
            p["task_number"] = len(tasks)
            return self._reply(201, {"task_count": len(tasks), "annotation_count": 0, "prediction_count": 0})
        self._reply(404)

    def do_GET(self):
        st, path = self.state, self.path.split("?")[0].rstrip("/")
        if not self._authed():
            return self._reply(401)
        if path == "/api/current-user/whoami":
            return self._reply(200, {"id": 42, "email": "someone@example.com"})
        if path == "/api/projects":
            return self._reply(200, {"count": len(st["projects"]), "next": None, "results": list(st["projects"].values())})
        m = re.fullmatch(r"/api/projects/(\d+)", path)
        if m:
            return self._reply(200, st["projects"][int(m.group(1))])
        if path == "/api/tasks":
            q = dict(kv.split("=") for kv in self.path.split("?")[1].split("&"))
            ts, page = st["tasks"][int(q["project"])], int(q.get("page", 1))
            return self._reply(200, {"tasks": ts[(page - 1) * 100: page * 100], "total": len(ts)})
        self._reply(404)


LEGACY_SAMPLE = "0123456789abcdef0123456789abcdef01234567"


def self_test() -> int:
    import tempfile
    payload, _ = load_spec()
    assert "<table" in payload["expert_instruction"] and "<ol>" in payload["expert_instruction"]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    rec = os.path.join(tempfile.mkdtemp(prefix="t5_deploy_selftest_"), "record.json")
    try:
        for token in ("0123456789abcdef0123456789abcdef01234567", "eyJfake.pat.token"):
            _Fake.state = {"projects": {}, "tasks": {}, "access": None, "expire_next": token.startswith("eyJ")}
            assert deploy(url, token, dry_run=True, record=rec) == 0 and not _Fake.state["projects"], "预演不该建项目"
            assert deploy(url, token, assume_yes=True, record=rec) == 0, "正式部署失败"
            p = _Fake.state["projects"][1]
            assert p["task_number"] == EXPECTED_TASKS and all(p[k] == v for k, v in SETTINGS.items())
            assert sum(t["overlap"] == 2 for t in _Fake.state["tasks"][1]) == 60
            assert deploy(url, token, assume_yes=True, record=rec) == 1 and len(_Fake.state["projects"]) == 1, "同名项目必须拒绝"
            print(f"  [{'PAT' if token.startswith('eyJ') else '旧式令牌'}] 预演不建项目、正式部署与核对、同名拒绝 —— 通过")
        _Fake.state = {"projects": {}, "tasks": {}, "access": None, "fail_import": True}
        assert deploy(url, "0123456789abcdef0123456789abcdef01234567", assume_yes=True, record=rec) == 1 and _Fake.state["projects"][1]["task_number"] == 0
        assert deploy(url, "0123456789abcdef0123456789abcdef01234567", assume_yes=True, record=rec) == 1, "空项目不加 --resume 也必须拒绝"
        assert deploy(url, "0123456789abcdef0123456789abcdef01234567", resume=True, assume_yes=True, record=rec) == 0
        assert len(_Fake.state["projects"]) == 1 and _Fake.state["projects"][1]["task_number"] == EXPECTED_TASKS
        print("  [导入失败] 不重复建项目，--resume 续传 —— 通过")
        _Fake.state = {"projects": {}, "tasks": {}, "access": None, "drop_import": True}
        assert deploy(url, "0123456789abcdef0123456789abcdef01234567", assume_yes=True, record=rec) == 1 and _Fake.state["projects"][1]["task_number"] == 0
        assert deploy(url, "0123456789abcdef0123456789abcdef01234567", resume=True, assume_yes=True, record=rec) == 0
        assert _Fake.state["projects"][1]["task_number"] == EXPECTED_TASKS
        print("  [导入时断线] 给出续传提示而不是报错退出，--resume 续传 —— 通过")
        try:
            LabelStudio(url, "f" * 40).whoami()
            raise AssertionError("错误令牌没有被拒绝")
        except SystemExit as e:
            assert "401" in str(e)
        print("  [错误令牌] 明确报错 —— 通过")
        assert normalize_token("  Bearer eyJa.b-c.d_e \n")[1] == "pat" and normalize_token("'eyJa.b.c'")[0] == "eyJa.b.c"
        assert normalize_token(LEGACY_SAMPLE)[1] == "legacy" and normalize_token("\x16")[1] == "unknown"
        try:
            LabelStudio(url, "\x16")
            raise AssertionError("没粘上的令牌没有被识别出来")
        except SystemExit as e:
            assert "不像 Label Studio 令牌（0 个字符）" in str(e)
        print("  [粘贴异常] 去掉前缀、引号、空白；没粘上时给出粘贴方法而不显示内容 —— 通过")
    finally:
        srv.shutdown()
    print("自检通过：只新建不改动、设置核对、两种令牌、断点续传都正常（只用了本机模拟接口，临时文件在系统临时目录）。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("LABEL_STUDIO_URL"), help="Label Studio 地址，如 http://host:port")
    p.add_argument("--dry-run", action="store_true", help="登录并检查同名项目，不创建")
    p.add_argument("--resume", action="store_true", help="向本脚本建好但导入失败的空项目继续导入")
    p.add_argument("--yes", action="store_true", help="跳过最后的确认")
    p.add_argument("--check-local", action="store_true", help="只检查本地文件，不联网")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    payload, tasks = load_spec()
    print(f"本地文件检查通过：{len(tasks)} 条任务、配置 {os.path.basename(CONFIG)}、项目说明 {len(payload['expert_instruction'])} 字符")
    print("要建的项目：「%s」 · %s" % (TITLE, "，".join(f"{k}={v}" for k, v in SETTINGS.items())))
    if a.check_local:
        return 0
    if not a.url:
        raise SystemExit("请用 --url 指定 Label Studio 地址")
    token = os.environ.get("LABEL_STUDIO_API_KEY") or getpass.getpass("粘贴你的 Label Studio 访问令牌（不会显示）：").strip()
    if not token:
        raise SystemExit("没有令牌")
    return deploy(a.url, token, dry_run=a.dry_run, resume=a.resume, assume_yes=a.yes)


if __name__ == "__main__":
    raise SystemExit(main())
