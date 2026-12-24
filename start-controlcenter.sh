#!/bin/bash
PROGRAM=src/main_controlcenter.py
source "$(dirname "${BASH_SOURCE[0]}")/scripts/venv.sh"

if [[ $EUID -ne 0 ]]; then
    echo "This script must be run as root"
    exit 1
fi

echo "Starting TrainPixels Controlcenter..."
echo "Press Ctrl+C to stop"
python3 "$PROGRAM" "$@"
