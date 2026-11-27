#!/bin/bash
set -euo pipefail
exec bash "$(dirname "$0")/run-sticks.command" --camera "$@"
