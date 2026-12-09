#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
home=${MV_LIPSYNC_HOME:-"$HOME/.local/share/mv-lipsync"}
for exe in uv ffmpeg ffprobe; do command -v "$exe" >/dev/null || { echo "Missing: $exe" >&2; exit 1; }; done
mkdir -p "$home/models"
if [ ! -x "$home/venv/bin/python" ]; then uv venv --python 3.11 "$home/venv"; fi
uv pip install --python "$home/venv/bin/python" -r "$here/requirements-lipsync.txt"
"$home/venv/bin/python" "$here/lip_sync.py" check --install
