# Earendel's Linux toolchain for Arc's project commands (scripts/developer_docker.py).
# Built once by scripts/setup-docker-toolchain.sh; jobs run it by image ID with --pull never
# and --network none. Debian 13 (trixie) slim, pinned by index digest (2026-10-26).
FROM debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 nodejs gcc libc6-dev make binutils file xxd bc procps \
 && rm -rf /var/lib/apt/lists/* \
 && dpkg-query -W -f='${Package} ${Version}\n' > /usr/share/earendel-packages.txt
LABEL org.formray.earendel.toolchain="1"
