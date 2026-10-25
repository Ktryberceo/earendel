//! Port of `scripts/frontend_prototype.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("frontend_prototype.{function} is not ported"))
}
