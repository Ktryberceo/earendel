//! Port of `scripts/developer_settings.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("developer_settings.{function} is not ported"))
}
