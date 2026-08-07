"""一键运行免审核模式的简历解析 E2E。

在 ``backend/`` 目录执行::

    uv run python tools/run_resume_skip_review_e2e.py --input D:\\resumes\\candidate.pdf

目录外技能会直接作为 ``unresolved`` 返回，不进入审核队列，也不会写入正式
``resume_skills``。脚本不会清理任何数据，每次运行会写入独立报告目录。
"""

from __future__ import annotations

from collections.abc import Sequence

from _resume_parse_e2e import main as run_mode


def main(argv: Sequence[str] | None = None) -> int:
    return run_mode("skip", argv)


if __name__ == "__main__":
    raise SystemExit(main())
