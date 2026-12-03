#!/usr/bin/env bash
#
# pipeline to generate the RE-format "data" and "correspondences" files for
# VANUATU from the Toolbox export and the .csv tables of correspondences.
#
# You do NOT need to run this to use the project: its output is checked in.
# Run it only to regenerate the files, and at your own risk: it overwrites
#   <lg>.data.xml               (17 lexicons)
#   *.correspondences.xml       (one for each *.correspondences.csv)
# and writes VANUATU.toolbox.mel.xml (for comparison). It does not touch
# VANUATU.hand.mel.xml.
#
# usage:  ./pipeline_manual.sh
#
# The SIL Toolbox module it needs is in toolbox/ (see toolbox/README.txt).
#
set -euo pipefail

TD="$(cd -- "$(dirname -- "$0")" && pwd)"
SRC="$TD/../../src"

echo "expecting files in $TD"
set -x
# RE's src/ for RE.py and read.py
PYTHONPATH="$SRC${PYTHONPATH:+:$PYTHONPATH}" python3 "$TD/make_from_toolbox.py"
