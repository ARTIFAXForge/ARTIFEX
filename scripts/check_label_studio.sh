#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${PROJECT_ROOT}/.env.label-studio"
if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi
BASE_URL="${LABEL_STUDIO_BASE_URL:-http://127.0.0.1:8080}"
curl --fail --silent --show-error --max-time 5 "${BASE_URL}/" >/dev/null
echo "Label Studio 可用：${BASE_URL}"
