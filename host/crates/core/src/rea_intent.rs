//! Port of `scripts/rea_intent.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("rea_intent.{function} is not ported"))
}
