//! Port of `developer_review_v2` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("developer_review_v2.{function} is not ported"))
}
