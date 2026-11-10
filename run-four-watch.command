#!/bin/bash
# One entry point; creates its own environment and preserves the original setup.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/Library/Logs/motion-to-music"
exec > >(tee "$HOME/Library/Logs/motion-to-music/four-watch-launch.log") 2>&1
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Run this launcher on your Apple Silicon Mac with MRT2 installed." >&2
  exit 1
fi
# Reuse the project's known Python interpreter to create an isolated environment.
TASK_PYTHON="${MOTION_PYTHON:-python3}"
if [[ -x .venv/bin/python && -z "${MOTION_PYTHON:-}" ]]; then TASK_PYTHON=.venv/bin/python; fi
"$TASK_PYTHON" -c 'import sys; assert (3,9) <= sys.version_info[:2] < (3,14), "Use Python 3.9–3.13 (MOTION_PYTHON=/path/to/python3)."'
if [[ ! -x .four-watch-venv/bin/python ]]; then "$TASK_PYTHON" -m venv .four-watch-venv; fi
TASK_PYTHON="$PWD/.four-watch-venv/bin/python"
if ! "$TASK_PYTHON" -c 'from importlib.metadata import version; assert version("bleak")=="0.22.3" and version("pygame")=="2.6.1" and version("cmake")=="3.31.6"' 2>/dev/null; then
  "$TASK_PYTHON" -m pip install --disable-pip-version-check -r requirements-four-watch.txt cmake==3.31.6
fi
# Make venv scripts (including cmake) and conventional Homebrew locations visible.
export PATH="$PWD/.four-watch-venv/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
"$TASK_PYTHON" -m unittest discover -s tests -p 'test_four_watch*.py'
# Include dependency installation and tests in the same troubleshooting log.
"$TASK_PYTHON" tools/launch_four_watch.py "$@"
