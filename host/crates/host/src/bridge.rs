//! Bridge entry points for host modules (protocol: earendel_core::bridge).

use serde_json::Value;

/// `Some(result)` when `module` is a host module, `None` to fall through.
pub fn call(module: &str, function: &str, p: &Value, state: &Value) -> Option<Result<Value, String>> {
    Some(match module {
        "chat_agent" => crate::chat_agent::bridge(function, p, state),
        "chat_commands" => crate::chat_commands::bridge(function, p, state),
        "chat_context" => crate::chat_context::bridge(function, p, state),
        "developer_preview" => crate::developer_preview::bridge(function, p, state),
        "developer_projects" => crate::developer_projects::bridge(function, p, state),
        "developer_runtime" => crate::developer_runtime::bridge(function, p, state),
        "developer_sessions" => crate::developer_sessions::bridge::bridge(function, p, state),
        "developer_settings" => crate::developer_settings::bridge(function, p, state),
        "heavy_model" => crate::heavy_model::bridge(function, p, state),
        "literal_input" => crate::literal_input::bridge(function, p, state),
        "model_roles" => crate::model_roles::bridge(function, p, state),
        "rea_adapter" => crate::rea_adapter::bridge(function, p, state),
        "resident_model" => crate::resident_model::bridge(function, p, state),
        "runtime_diagnostics" => crate::runtime_diagnostics::bridge(function, p, state),
        _ => return None,
    })
}

/// Register host classes the Python proxies construct.
pub fn register() {
    crate::developer_runtime::register();
    crate::developer_sessions::bridge::register();
    crate::rea_adapter::register();
}
