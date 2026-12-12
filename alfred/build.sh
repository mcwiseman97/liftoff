#!/bin/bash
# Builds dist/Liftoff.alfredworkflow (double-click it to install or update Liftoff in Alfred).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f alfred/icon.png ] || swift alfred/icon.swift alfred/icon.png
rm -rf build/workflow && mkdir -p build/workflow dist
/usr/bin/python3 alfred/make_workflow.py build/workflow
version=$(/usr/bin/python3 -c 'import sys; sys.path.insert(0, "engine"); import liftoff; print(liftoff.VERSION)')
rm -f "dist/Liftoff.alfredworkflow"
(cd build/workflow && zip -qry -X "../../dist/Liftoff.alfredworkflow" . -x '*.DS_Store' -x '*__pycache__*')
echo "Built dist/Liftoff.alfredworkflow ($version)"
