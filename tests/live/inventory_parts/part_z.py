"""A two-row example part for the runner's own dry run."""
from inventory import Row


def _ready(ctx):
    return ("PASS", "dry run") if ctx.d.dry else (("PASS" if ctx.ready() else "FAIL"), "status bar «Arc pronto», host and chat up")


CHECKS = [Row("Z-001", "Earendel is ready", _ready),
          Row("Z-002", "founder-only example", lambda ctx: ("NOT_RUN", "requires the operator"))]
