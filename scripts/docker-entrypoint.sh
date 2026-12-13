#!/bin/sh
set -eu
# 参考 C0verSnow/TGMusic (https://github.com/C0verSnow/TGMusic/blob/main/scripts/docker-entrypoint.sh)
stamp=$(python -c '
import hashlib, platform
from pathlib import Path
data = Path("/app/requirements.txt").read_bytes() + Path("/app/requirements-worker.txt").read_bytes() + platform.machine().encode()
print(hashlib.sha256(data).hexdigest())
')
if [ ! -f /state/python-deps/.learnwords-stamp ] || [ "$(cat /state/python-deps/.learnwords-stamp)" != "$stamp" ]; then
  mkdir -p /state/python-deps
  req_file=/tmp/learnwords-docker-reqs.txt
  # 排除 genanki（其纯 Python 依赖 chevron 仅提供 sdist），保留浏览器和加密上传所需固定版本依赖。
  grep -vE '^\s*(#|-r\s|genanki)' /app/requirements-worker.txt > "$req_file"
  python -m pip install --only-binary=:all: --no-compile --no-cache-dir --disable-pip-version-check \
    --no-warn-script-location --quiet --upgrade --target /state/python-deps \
    -r /app/requirements.txt -r "$req_file"
  printf '%s' "$stamp" > /state/python-deps/.learnwords-stamp
fi
exec python /app/scripts/docker_session.py "$@"
