//! Bridge dispatch for ported modules other than developer_intent. Each module file defines
//! `pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String>`.
//! Adding a module = one `pub mod` line in lib.rs and one arm below; nothing else is shared.

use serde_json::Value;

pub fn bridge(module: &str, function: &str, p: &Value, state: &Value) -> Result<Value, String> {
    match module {
        "calculator" => crate::calculator::bridge(function, p, state),
        "file_contract" => crate::file_contract::bridge(function, p, state),
        "frontend_prototype" => crate::frontend_prototype::bridge(function, p, state),
        "reasoning" => crate::reasoning::bridge(function, p, state),
        "rea_intent" => crate::rea_intent::bridge(function, p, state),
        "rea_contract" => crate::rea_contract::bridge(function, p, state),
        "developer_context" => crate::developer_context::bridge(function, p, state),
        "developer_python_diagnostics" => crate::developer_python_diagnostics::bridge(function, p, state),
        "developer_review" => crate::developer_review::bridge(function, p, state),
        "developer_skill_learning" => crate::developer_skill_learning::bridge(function, p, state),
        "developer_skills" => crate::developer_skills::bridge(function, p, state),
        "developer_variants" => crate::developer_variants::bridge(function, p, state),
        "developer_memory" => crate::developer_memory::bridge(function, p, state),
        "skill_candidates" => crate::skill_candidates::bridge(function, p, state),
        "skill_usage" => crate::skill_usage::bridge(function, p, state),
        "unicode_probe" => crate::unicode_probe::bridge(function, p, state),
        _ => Err(format!("unknown module {module}")),
    }
}
