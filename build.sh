#!/bin/bash
# Rebuild the virtual environment
if [[ "$1" == "-h" || "$1" == "--help" ]]; then
    echo "Usage: build.sh"
    echo "Delete the virtual environment (venv/) and install requirements.txt in a new one. No arguments."
    exit
fi
set -- -r
source "$(dirname "${BASH_SOURCE[0]}")/scripts/venv.sh"
