#!/usr/bin/env bash
# Prepare the example projects whose lexicons are generated, not committed
# (DIS, POLYNESIAN, HMONGMIEN): run each project's pipeline.sh from its own
# directory, handing it the path to src/ -- the same as by hand:
#
#     cd projects/DIS && ./pipeline.sh /path/to/RE2/src
#
# Run from anywhere; fails on the first pipeline that errors or that leaves
# a project without its generated *.data.xml files.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="$REPO/src"

fail() { echo "::error::$*" >&2; exit 1; }

run_pipeline() {
    local project="$1" dir="$REPO/projects/$1"
    echo "=== $project: pipeline.sh $SRC ==="
    ( cd "$dir" && ./pipeline.sh "$SRC" ) || fail "$project pipeline.sh exited non-zero"
    # DIS's pipeline does not stop on errors, so check what it should have made.
    local n
    n=$(find "$dir" -maxdepth 1 -name "$project.*.data.xml" -size +0c | wc -l)
    [ "$n" -gt 0 ] || fail "$project pipeline.sh produced no $project.*.data.xml"
    echo "=== $project: $n lexicon file(s) ==="
}

run_pipeline DIS
run_pipeline POLYNESIAN
run_pipeline HMONGMIEN
