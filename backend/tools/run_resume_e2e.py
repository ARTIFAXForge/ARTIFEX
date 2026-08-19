"""一键运行自动生效模式的简历解析 E2E。

在 ``backend/`` 目录执行::

    uv run python tools/run_resume_e2e.py --input D:\\resumes\\candidate.pdf

简历抽取、目录外技能和 canonical Skill 均直接生效；脚本验证结果中不存在
``needs_review`` 技能，也不会访问已删除的审核队列接口。
"""

from __future__ import annotations

from _resume_parse_e2e import main as run_e2e


if __name__ == "__main__":
    raise SystemExit(run_e2e())
