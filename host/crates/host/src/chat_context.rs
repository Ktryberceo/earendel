//! Port of `scripts/chat_context.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("chat_context.{function} is not ported"))
}
