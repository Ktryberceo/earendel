#!/bin/bash
# The fast differentials (Python against the Rust port, small sizes) for scripts/check.sh.
# Usage: tests/rust_port/fast_differentials.sh <python 3.12 of the app> <earendel-core-bridge>
# Each must report 0 differences (D6: under the app's interpreter). developer_context_diff is
# left out: its ~10,000-level JSON nesting cases differ run to run in CPython itself (D12);
# developer_brief_diff (0 differences since the 93bab159 sync, but ~70 s: a fixed 28k-text
# corpus), developer_acceptance_diff and developer_review_v2_diff (50 s and 100 s even at small
# sizes: they build in a real Workspace) run with the full differentials, not here.
set -uo pipefail
cd "$(dirname "$0")/../.."
PY="$1"
export EARENDEL_CORE_BRIDGE="$2" PYTHONDONTWRITEBYTECODE=1 EARENDEL_AGENT_OFF=1
HOME="$(mktemp -d)"; export HOME
FAILED=0
for diff in "calculator_diff.py --cases 300" "csv_diff.py --count 300" "difflib_diff.py --count 300" \
            "shlex_diff.py --count 1000" "developer_memory_diff.py --count 300" \
            "developer_variants_diff.py --count 300" "developer_review_diff.py --cases 300" \
            "developer_python_diagnostics_diff.py --cases 300" "developer_skills_diff.py" \
            "frontend_prototype_diff.py --limit 200" "regex_diff.py --limit 1000" \
            "chat_context_diff.py" "developer_checker_diff.py --count 1000"; do
  read -r -a args <<< "$diff"
  if out="$("$PY" -B "tests/rust_port/${args[0]}" "${args[@]:1}" 2>&1)"; then
    echo "ok    ${args[0]}: $(echo "$out" | tail -1 | cut -c1-120)"
  else
    echo "FAIL  ${args[0]}"; echo "$out" | tail -5 | sed 's/^/      /'; FAILED=1
  fi
done
rm -rf "$HOME"
exit "$FAILED"
