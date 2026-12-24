# Sourced by the start scripts: go to the project root and activate the virtual environment,
# creating it if needed. If the first argument is -r the environment is rebuilt (and -r removed).

cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

# PROGRAM is the Python file the start script runs; it answers --help without the environment.
if [[ "$1" == "-h" || "$1" == "--help" ]]; then
    python3 "$PROGRAM" --help
    echo
    echo "$(basename "$0") also accepts, as first argument:"
    echo "  -r          rebuild the virtual environment before starting"
    exit
fi

if [[ "$1" == "-r" ]]; then
    rm -rf venv src/__pycache__
    shift
fi

if [[ -d venv ]]; then
    source venv/bin/activate
else
    echo "Creating virtual environment..."
    python3 -m venv venv
    source venv/bin/activate
    echo "Installing requirements..."
    pip install -r requirements.txt
    echo
fi
