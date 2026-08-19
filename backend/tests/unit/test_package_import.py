import os
from pathlib import Path
import subprocess
import sys


def test_cleaning_import_does_not_implicitly_load_dotenv(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "ARTIFEX_DOTENV_IMPORT_SENTINEL=loaded-by-dependency\n"
        "ARTIFEX_LOG_LEVEL=DEBUG\n",
        encoding="utf-8",
    )
    backend_root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env.pop("ARTIFEX_DOTENV_IMPORT_SENTINEL", None)
    env.pop("ARTIFEX_LOG_LEVEL", None)
    env.pop("PYTHON_DOTENV_DISABLED", None)
    env["PYTHONPATH"] = str(backend_root / "src")

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import os; "
                "import artifex.cleaning; "
                "from artifex.core.settings import LoggingSettings; "
                "assert 'ARTIFEX_DOTENV_IMPORT_SENTINEL' not in os.environ; "
                "assert LoggingSettings().log_level == 'DEBUG'"
            ),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
