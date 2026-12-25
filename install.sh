#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
command -v python3 >/dev/null || { echo 'Python 3.10+ required / 请先安装 Python 3.10+' >&2; exit 1; }
exec python3 -I deploy/configure.py --install "$@"
