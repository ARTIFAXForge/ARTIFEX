#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${PROJECT_ROOT}/.env.label-studio"
VENV_DIR="${PROJECT_ROOT}/.venv-label-studio"
RUNTIME_DIR="${PROJECT_ROOT}/runtime/label-studio"
PID_FILE="${RUNTIME_DIR}/run/label-studio.pid"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

HOST="${LABEL_STUDIO_HOST:-127.0.0.1}"
PORT="${LABEL_STUDIO_PORT:-8080}"
DATA_DIR="${LABEL_STUDIO_DATA_DIR:-runtime/label-studio/data}"
LOG_DIR="${LABEL_STUDIO_LOG_DIR:-runtime/label-studio/logs}"
[[ "${DATA_DIR}" = /* ]] || DATA_DIR="${PROJECT_ROOT}/${DATA_DIR}"
[[ "${LOG_DIR}" = /* ]] || LOG_DIR="${PROJECT_ROOT}/${LOG_DIR}"

if [[ ! -x "${VENV_DIR}/bin/label-studio" ]]; then
  echo "错误：Label Studio 独立环境不存在，请先运行安装脚本。" >&2
  exit 1
fi
mkdir -p "${DATA_DIR}" "${LOG_DIR}" "$(dirname "${PID_FILE}")"

if [[ -f "${PID_FILE}" ]]; then
  OLD_PID="$(tr -dc '0-9' < "${PID_FILE}")"
  if [[ -n "${OLD_PID}" ]] && kill -0 "${OLD_PID}" 2>/dev/null; then
    echo "错误：当前项目的 Label Studio 已运行，PID=${OLD_PID}。" >&2
    exit 1
  fi
  rm -f "${PID_FILE}"
fi
if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "错误：端口 ${PORT} 已被占用。" >&2
  exit 1
fi

export LABEL_STUDIO_BASE_DATA_DIR="${DATA_DIR}"
LOG_FILE="${LOG_DIR}/label-studio.log"
LEGACY_TOKEN_ARG=""
if [[ -n "${LABEL_STUDIO_USERNAME:-}" ]]; then
  export USERNAME="${LABEL_STUDIO_USERNAME}"
fi
if [[ -n "${LABEL_STUDIO_PASSWORD:-}" ]]; then
  export PASSWORD="${LABEL_STUDIO_PASSWORD}"
fi
if [[ -n "${LABEL_STUDIO_USER_TOKEN:-}" ]]; then
  export USER_TOKEN="${LABEL_STUDIO_USER_TOKEN}"
  LEGACY_TOKEN_ARG="--enable-legacy-api-token"
fi
"${VENV_DIR}/bin/label-studio" start \
  --no-browser \
  --internal-host "${HOST}" \
  --host "http://${HOST}:${PORT}" \
  --port "${PORT}" \
  --data-dir "${DATA_DIR}" \
  ${LEGACY_TOKEN_ARG} \
  > >(tee -a "${LOG_FILE}") 2>&1 &
CHILD_PID=$!
echo "${CHILD_PID}" > "${PID_FILE}"

cleanup() {
  rm -f "${PID_FILE}"
}
terminate() {
  kill -TERM "${CHILD_PID}" 2>/dev/null || true
}
trap terminate INT TERM
trap cleanup EXIT
wait "${CHILD_PID}"
