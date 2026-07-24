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
DATA_DIR="${LABEL_STUDIO_DATA_DIR:-runtime/label-studio/data}"
[[ "${DATA_DIR}" = /* ]] || DATA_DIR="${PROJECT_ROOT}/${DATA_DIR}"
BACKUP_DIR="${PROJECT_ROOT}/runtime/label-studio/backups"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET="${BACKUP_DIR}/${STAMP}"
mkdir -p "${TARGET}"

DB_FILE="${DATA_DIR}/label_studio.sqlite3"
if [[ -f "${DB_FILE}" ]]; then
  if ! command -v sqlite3 >/dev/null 2>&1; then
    echo "错误：在线 SQLite 备份需要 sqlite3 命令。" >&2
    exit 1
  fi
  sqlite3 "${DB_FILE}" ".backup '${TARGET}/label_studio.sqlite3'"
fi
if [[ -d "${DATA_DIR}/media" ]]; then
  tar -czf "${TARGET}/media.tar.gz" -C "${DATA_DIR}" media
fi
if [[ -f "${PROJECT_ROOT}/configs/label_studio.yaml" ]]; then
  cp "${PROJECT_ROOT}/configs/label_studio.yaml" "${TARGET}/"
fi
echo "Label Studio 备份完成：${TARGET}"
