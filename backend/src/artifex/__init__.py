"""ARTIFEX backend package."""

import os


# MarkItDown imports Magika 0.6.x, whose package initializer calls
# ``load_dotenv(find_dotenv())``. ARTIFEX loads ``.env`` explicitly through
# pydantic-settings, so prevent the dependency import from copying arbitrary
# project settings into the process environment first.
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "true")

__version__ = "0.1.0"
