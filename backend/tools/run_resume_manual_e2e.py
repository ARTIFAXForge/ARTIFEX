"""一键运行人工审核模式的简历解析 E2E。

在 ``backend/`` 目录执行::

    uv run python tools/run_resume_manual_e2e.py --input D:\\resumes\\candidate.pdf

目录外技能会进入 ``resume_skill_review_candidates`` 待审核队列；脚本不会自动
批准、驳回或清理任何数据。每次运行会写入独立报告目录。
"""

from __future__ import annotations

from collections.abc import Sequence

from _resume_parse_e2e import main as run_mode


def main(argv: Sequence[str] | None = None) -> int:
    return run_mode("manual", argv)


if __name__ == "__main__":
    raise SystemExit(main())
