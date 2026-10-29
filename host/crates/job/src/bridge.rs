//! Bridge entry points for job modules (see earendel_core::bridge for the protocol). Each ported
//! job module adds one arm, calling its own `bridge(function, params, state)`.

use serde_json::Value;

/// `Some(result)` when `module` is a job module, `None` to fall through to earendel-core.
pub fn call(module: &str, function: &str, p: &Value, state: &Value) -> Option<Result<Value, String>> {
    match module {
        // `ollama` holds chat_turn, thinking_supported and the plan engine's HTTP call; the Python
        // module names they replace are listed in tests/rust_port/specs/ollama.py.
        "ollama" => Some(crate::ollama::bridge(function, p, state)),
        "developer_review_v2" => Some(crate::developer_review_v2::bridge(function, p, state)),
        "developer_brief" => Some(crate::developer_brief::bridge(function, p, state)),
        "developer_acceptance" => Some(crate::developer_acceptance::bridge(function, p, state)),
        "developer_checker" => Some(crate::developer_checker::bridge(function, p)),
        "developer_agents" => Some(crate::developer_agents::bridge::bridge(function, p, state)),
        "rea_job" => Some(crate::rea_job::bridge(function, p, state)),
        _ => None,
    }
}

/// Register the job classes the Python proxies construct (called once by the bridge binary).
pub fn register() {
    earendel_core::objects::register_builtin();
    crate::jobs_bridge::register();
    crate::developer_agents::bridge::register();
    crate::rea_job::register();
}

/// Run an async entry point to completion on a fresh current-thread runtime.
pub fn block_on<F: std::future::Future>(future: F) -> F::Output {
    tokio::runtime::Builder::new_current_thread().enable_all().build().expect("tokio runtime").block_on(future)
}
