#!/usr/bin/env bash
# Installs the whole wheelhouse offline into a fresh venv (network denied) and uses each package:
# numpy/pandas/matplotlib compute and save a chart, flask answers through its test client,
# requests talks to a localhost server, pytest runs a test, pillow reads the chart back, and pygame
# opens a window that is looked up on screen by pid.
#
# Usage: scripts/offline-packages/verify-python.sh <work-dir> <python3> <cp312|cp315>
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="${EARENDEL_SUPPORT_DIR:-$HOME/Library/Application Support/Earendel}"
WORK="${1:?work dir}"; PY="${2:?python3}"; TAG="${3:?cp312|cp315}"
OP="${EARENDEL_OFFLINE_PACKAGES_DIR:-$SUPPORT/offline-packages}"
WHEELS="$OP/python/$TAG"
PROFILE='(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))(allow network-outbound (remote unix-socket))'
GAME=pygame
[ "$TAG" = cp315 ] && GAME=pygame-ce

mkdir -p "$WORK"
[ -x "$WORK/window_check" ] || swiftc -O -o "$WORK/window_check" "$HERE/window_check.swift"
venv="$WORK/venv-$TAG"
rm -rf "$venv"
"$PY" -m venv "$venv"
start=$(date +%s)
sandbox-exec -p "$PROFILE" "$venv/bin/python" -m pip install --quiet --no-index --find-links "$WHEELS" \
  numpy pandas matplotlib pillow flask requests pytest "$GAME"
echo "install: $(( $(date +%s) - start )) s"

cd "$WORK"
cat >"$WORK/use_all.py" <<'EOF'
import http.server, threading, io
import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image
import flask, requests

df = pd.DataFrame({"x": np.arange(10), "y": np.arange(10) ** 2})
plt.plot(df.x, df.y); plt.savefig("chart.png")
w, h = Image.open("chart.png").size
app = flask.Flask("t")
app.get("/")(lambda: {"ok": True})
flask_ok = app.test_client().get("/").json["ok"]
srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
status = requests.get(f"http://127.0.0.1:{srv.server_port}/chart.png").status_code
srv.shutdown()
print(f"python-libs: sum_y={df.y.sum()} chart={w}x{h} flask_ok={flask_ok} requests_status={status}")
EOF
cat >"$WORK/test_t.py" <<'EOF'
def test_sum():
    assert sum([1, 2, 3]) == 6
EOF
cat >"$WORK/game.py" <<'EOF'
import pygame, time
pygame.init()
screen = pygame.display.set_mode((320, 240))
pygame.display.set_caption("smoke-pygame")
frames, start = 0, time.time()
while time.time() - start < 8:
    pygame.event.pump()
    screen.fill((32, 128, 32)); pygame.draw.circle(screen, (255, 255, 255), (160, 120), 10)
    pygame.display.flip(); frames += 1; time.sleep(1 / 60)
print(f"smoke-pygame: {pygame.version.ver} window {screen.get_size()} frames={frames}")
EOF
sandbox-exec -p "$PROFILE" "$venv/bin/python" use_all.py
sandbox-exec -p "$PROFILE" "$venv/bin/python" -m pytest -q test_t.py | tail -1
"$venv/bin/python" game.py > game.log 2>&1 &
pid=$!
sleep 5
window="$("$WORK/window_check" "$pid" || true)"
wait "$pid"
grep smoke-pygame game.log
echo "pygame window on screen: ${window:-NONE}"
[ -n "$window" ]
