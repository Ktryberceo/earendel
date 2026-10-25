//! `earendel-host`: the task module on 127.0.0.1:47321, a drop-in for `python3 task_loop.py`
//! (`earendel-host check` for `python3 task_loop.py check`). See `earendel_host::task_loop::app`.

fn main() {
    let args: Vec<String> = std::env::args().collect();
    std::process::exit(earendel_host::task_loop::app::main_with(&args, None));
}
