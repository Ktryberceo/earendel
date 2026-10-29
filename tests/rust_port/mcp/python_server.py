"""The unchanged Python MCP server (`scripts/earendel_mcp.py`) with the differential's fake job.

    EARENDEL_MCP_RUNNER='["python3", "fake_job.py"]' python3 -B python_server.py

Only the runner is replaced (`Builds(runner=...)`, the seam the Python tests use); root, model and
everything else are the module's defaults. 127.0.0.1:11434 is refused at the socket level.
"""
import sys

from common import SCRIPTS, block_live_ollama, runner_from_env

block_live_ollama()
sys.path.insert(0, str(SCRIPTS))
import earendel_mcp  # noqa: E402

if __name__ == '__main__':
    earendel_mcp.Server(earendel_mcp.Builds(runner=runner_from_env())).serve()
