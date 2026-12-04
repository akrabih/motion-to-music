#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
log_dir="$HOME/Library/Logs/motion-to-music"
mkdir -p "$log_dir"
exec > >(tee "$log_dir/camera-launch.log") 2>&1
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
exec "${MOTION_PYTHON:-python3}" tools/launch_camera.py "$@"
