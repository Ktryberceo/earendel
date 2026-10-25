//! Port of `scripts/developer_variants.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("developer_variants.{function} is not ported"))
}
