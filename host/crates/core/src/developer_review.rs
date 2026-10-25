//! Port of `scripts/developer_review.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("developer_review.{function} is not ported"))
}
