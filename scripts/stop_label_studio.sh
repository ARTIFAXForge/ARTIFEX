#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="${PROJECT_ROOT}/runtime/label-studio/run/label-studio.pid"
VENV_DIR="${PROJECT_ROOT}/.venv-label-studio"

if [[ ! -f "${PID_FILE}" ]]; then
  echo "Label Studio 未由当前项目启动。"
  exit 0
fi
PID="$(tr -dc '0-9' < "${PID_FILE}")"
if [[ -z "${PID}" ]] || ! kill -0 "${PID}" 2>/dev/null; then
  rm -f "${PID_FILE}"
  echo "已清理陈旧 PID 文件。"
  exit 0
fi
COMMAND="$(ps -p "${PID}" -o command=)"
if [[ "${COMMAND}" != *"${VENV_DIR}/bin/label-studio"* ]]; then
  echo "错误：PID ${PID} 不是当前项目的 Label Studio，拒绝停止。" >&2
  exit 1
fi

kill -TERM "${PID}"
for _ in {1..20}; do
  if ! kill -0 "${PID}" 2>/dev/null; then
    rm -f "${PID_FILE}"
    echo "Label Studio 已正常停止。"
    exit 0
  fi
  sleep 0.5
done
kill -KILL "${PID}"
rm -f "${PID_FILE}"
echo "Label Studio 未及时退出，已仅对 PID ${PID} 强制停止。" >&2
