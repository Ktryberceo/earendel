//! Port of `ollama` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("ollama.{function} is not ported"))
}
