#!/usr/bin/env bash
# Start REwww (http://localhost:3001) with the Python that is active,
# e.g. after `conda activate main`. It needs RE's packages (requirements.txt).
cd "$(dirname "$0")/../REwww" || exit 1
exec python3 app.py "$@"
