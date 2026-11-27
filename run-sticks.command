#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/Library/Logs/motion-to-music"
if [[ "${1:-}" == "--camera" ]]; then
  launch_log=camera-launch.log
else
  launch_log=sticks-launch.log
fi
exec > >(tee "$HOME/Library/Logs/motion-to-music/$launch_log") 2>&1
TASK_PYTHON="${MOTION_PYTHON:-.venv/bin/python}"
if [[ "${1:-}" != "--camera" ]]; then
  if [[ ! -x "$TASK_PYTHON" ]]; then
    python3 -m venv .venv
    TASK_PYTHON=.venv/bin/python
  fi
  if ! "$TASK_PYTHON" -c 'import bleak, numpy, pygame, sounddevice' 2>/dev/null; then
    "$TASK_PYTHON" -m pip install -r requirements-sticks.txt
  fi
  if [[ "${1:-}" == "--direct" ]]; then
    shift
    exec "$TASK_PYTHON" -m motion_music.sticks "$@"
  fi
fi
# Magenta is the default performance engine. The direct synth is explicit.
TASK_JAM_PYTHON="$PWD/.four-watch-venv/bin/python"
if [[ ! -x "$TASK_JAM_PYTHON" ]]; then
  if [[ ! -x "$TASK_PYTHON" ]]; then
    TASK_PYTHON=python3
  fi
  "$TASK_PYTHON" -m venv .four-watch-venv
fi
if ! "$TASK_JAM_PYTHON" -c 'import bleak, pygame, cmake' 2>/dev/null; then
  "$TASK_JAM_PYTHON" -m pip install bleak==0.22.3 pygame==2.6.1 cmake==3.31.6
fi
export PATH="$PWD/.four-watch-venv/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
exec "$TASK_JAM_PYTHON" tools/launch_sticks.py "$@"
