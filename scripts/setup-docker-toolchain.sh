#!/bin/bash
# One-time setup of the Docker backend (scripts/developer_docker.py): build the toolchain image
# from packaging/docker/toolchain.Dockerfile (network is used only here), record its image ID in
# developer-settings.json ("docker.image"), print the installed package versions. It never
# enables the backend: set "docker": {"enabled": true} yourself, or pass --docker to bench/run.py.
# It touches no other image, container or volume.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TAG="earendel-toolchain:1"
DOCKER="$(command -v docker || echo /usr/local/bin/docker)"
"$DOCKER" build --pull=false -t "$TAG" -f "$ROOT/packaging/docker/toolchain.Dockerfile" "$ROOT/packaging/docker"
ID="$("$DOCKER" image inspect --format '{{.Id}}' "$TAG")"
SETTINGS="${EARENDEL_SUPPORT_DIR:-$HOME/Library/Application Support/Earendel}/developer-settings.json"
mkdir -p "$(dirname "$SETTINGS")"
python3 - "$SETTINGS" "$ID" <<'PY'
import json, sys
path, image = sys.argv[1], sys.argv[2]
try:
    value = json.load(open(path))
    value = value if isinstance(value, dict) else {}
except (OSError, ValueError):
    value = {}
docker = value.get('docker') if isinstance(value.get('docker'), dict) else {}
value['docker'] = {**docker, 'image': image}
json.dump(value, open(path, 'w'), indent=2)
PY
echo "image $TAG = $ID recorded in $SETTINGS"
"$DOCKER" run --rm --network none --pull never "$ID" cat /usr/share/earendel-packages.txt \
  | grep -E '^(python3|nodejs|gcc|make|libc6|binutils) '
