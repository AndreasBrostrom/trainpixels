#!/bin/bash
PROGRAM=src/test.py
source "$(dirname "${BASH_SOURCE[0]}")/scripts/venv.sh"

python3 "$PROGRAM" "$@"
