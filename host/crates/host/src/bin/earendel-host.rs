//! `earendel-host`: the task module on 127.0.0.1:47321, a drop-in for `python3 task_loop.py`
//! (`earendel-host check` for `python3 task_loop.py check`). See `earendel_host::task_loop::app`.
//! `earendel-host mcp` is the MCP stdio server (`python3 earendel_mcp.py`, see `earendel_host::mcp`).

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).map(String::as_str) == Some("mcp") {
        std::process::exit(earendel_host::mcp::main_with(&args[2..]));
    }
    std::process::exit(earendel_host::task_loop::app::main_with(&args, None));
}
