"""ARTIFEX backend package."""

import os


# MarkItDown imports Magika 0.6.x, whose package initializer calls
# ``load_dotenv(find_dotenv())``. ARTIFEX loads ``.env`` explicitly through
# pydantic-settings, so prevent the dependency import from copying arbitrary
# project settings into the process environment first.
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "true")

from artifex.core.event_loop import ensure_selector_event_loop_policy  # noqa: E402

# Windows 上 psycopg async 需要 Selector 循环；在这里统一切换，tools/ 脚本与集成测试
# 不必各自处理（见 core/event_loop.py）。
ensure_selector_event_loop_policy()

__version__ = "0.1.0"
