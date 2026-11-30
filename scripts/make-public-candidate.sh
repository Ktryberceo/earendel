#!/bin/sh
# Run from the private repository. All release inputs and output stay local.
set -eu
if [ "$#" -ne 4 ]; then
    echo 'Usage: make-public-candidate.sh OUTPUT MAILMAP REPLACE_TEXT PATHS_TO_REMOVE' >&2
    exit 2
fi
exec python3 "$(dirname "$0")/public-candidate/build.py" "$@"
