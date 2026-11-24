#!/usr/bin/env bash
# export.sh — 薄封装入口（实际逻辑在 export.py）
# 用法: bash export.sh [--backend cli|export] [--force] [--dry-run] [--workspace DIR]
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/export.py" "$@"
