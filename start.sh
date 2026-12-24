#!/bin/bash
PROGRAM=src/main.py
source "$(dirname "${BASH_SOURCE[0]}")/scripts/venv.sh"

echo "Starting TrainPixels..."
echo "Press Ctrl+C to stop"
python3 "$PROGRAM" "$@"
