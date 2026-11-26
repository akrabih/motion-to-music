#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/Library/Logs/motion-to-music"
exec > >(tee "$HOME/Library/Logs/motion-to-music/sticks-launch.log") 2>&1
TASK_PYTHON="${MOTION_PYTHON:-.venv/bin/python}"
if [[ ! -x "$TASK_PYTHON" ]]; then
  python3 -m venv .venv
  TASK_PYTHON=.venv/bin/python
fi
if ! "$TASK_PYTHON" -c 'import bleak, numpy, pygame, sounddevice' 2>/dev/null; then
  "$TASK_PYTHON" -m pip install -r requirements-sticks.txt
fi
TILT_MAGENTA=false
if [[ "${1:-}" == "--tilt" ]]; then
  if ! "$TASK_PYTHON" -c 'import yaml' 2>/dev/null; then
    "$TASK_PYTHON" -m pip install -r requirements-sticks.txt
  fi
  shift
  if [[ "${1:-}" != "--magenta" ]]; then
    exec "$TASK_PYTHON" -m motion_music.sticks.tilt "$@"
  fi
  shift
  TILT_MAGENTA=true
fi
if [[ "${1:-}" == "--direct" ]]; then
  shift
  exec "$TASK_PYTHON" -m motion_music.sticks "$@"
fi
# Magenta is the default performance engine. The direct synth is explicit.
TASK_JAM_PYTHON="$PWD/.four-watch-venv/bin/python"
if [[ ! -x "$TASK_JAM_PYTHON" ]]; then
  "$TASK_PYTHON" -m venv .four-watch-venv
fi
if ! "$TASK_JAM_PYTHON" -c 'import bleak, pygame, cmake' 2>/dev/null; then
  "$TASK_JAM_PYTHON" -m pip install bleak==0.22.3 pygame==2.6.1 cmake==3.31.6
fi
export PATH="$PWD/.four-watch-venv/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ "$TILT_MAGENTA" == true ]]; then
  exec "$TASK_JAM_PYTHON" tools/launch_sticks.py --tilt-python "$TASK_PYTHON" "$@"
fi
exec "$TASK_JAM_PYTHON" tools/launch_sticks.py "$@"
