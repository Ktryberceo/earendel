#!/bin/bash
# Run a command with TINKER_API_KEY loaded from the gitignored .ops/tinker.env (formray-ops stage 1).
#   bash training/with_tinker_key.sh <command> [args...]
# The founder writes the file himself (docs/research/fine-tuning/tinker-plan.md, "Founder steps");
# the key is never printed, logged or passed on a command line.
set -euo pipefail
root="$(cd "$(git -C "$(dirname "$0")" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"
file="$root/.ops/tinker.env"
[ -f "$file" ] || { echo "missing $file (see tinker-plan.md, Founder steps)" >&2; exit 2; }
if git -C "$root" ls-files --error-unmatch "$file" >/dev/null 2>&1; then
  echo "$file is tracked by git: remove it from the index first" >&2; exit 2
fi
mode="$(stat -f %Lp "$file")"
[ "$mode" = "600" ] || { echo "$file must be readable only by you (chmod 600; now $mode)" >&2; exit 2; }
set -a; . "$file"; set +a
[ -n "${TINKER_API_KEY:-}" ] || { echo "TINKER_API_KEY is empty in $file" >&2; exit 2; }
exec "$@"
