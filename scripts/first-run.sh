#!/bin/bash
# Same installer as Earendel.app, pointed at this folder.
set -euo pipefail

cd "$(dirname "$0")/.."
EARENDEL_ROOT="$(pwd)"
export EARENDEL_ROOT
export EARENDEL_IN_TERMINAL=1
exec /bin/bash "${EARENDEL_ROOT}/scripts/mac-setup.sh"
