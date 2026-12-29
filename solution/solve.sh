#!/usr/bin/env bash
# Reference solution: install the complete settlerail modules over the baseline.
set -euo pipefail
SOLUTION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${SETTLERAIL_APP_DIR:-/app}"
cp -f "$SOLUTION_DIR"/reference/settlerail/*.py "$APP_DIR/settlerail/"
python -m compileall -q "$APP_DIR/settlerail"
echo "reference solution applied to $APP_DIR/settlerail"
