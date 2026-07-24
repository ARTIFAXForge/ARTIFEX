#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${PROJECT_ROOT}/.venv-label-studio"
RUNTIME_DIR="${PROJECT_ROOT}/runtime/label-studio"
LABEL_STUDIO_VERSION="1.23.0"

if ! command -v uv >/dev/null 2>&1; then
  echo "错误：未找到 uv，请先安装 uv。" >&2
  exit 1
fi

mkdir -p \
  "${RUNTIME_DIR}/data" \
  "${RUNTIME_DIR}/logs" \
  "${RUNTIME_DIR}/backups" \
  "${RUNTIME_DIR}/run"

if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  uv venv --python 3.12 "${VENV_DIR}"
fi

uv pip install \
  --python "${VENV_DIR}/bin/python" \
  "label-studio==${LABEL_STUDIO_VERSION}"

ACTUAL_VERSION="$(
  "${VENV_DIR}/bin/python" -c \
    "from importlib.metadata import version; print(version('label-studio'))"
)"
echo "Label Studio 已安装：${ACTUAL_VERSION}"
echo "下一步：cp .env.label-studio.example .env.label-studio"
echo "然后运行：bash scripts/start_label_studio.sh"
