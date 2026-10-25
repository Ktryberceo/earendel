//! Port of `scripts/developer_python_diagnostics.py` (not started).

use serde_json::Value;

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = (params, state);
    Err(format!("developer_python_diagnostics.{function} is not ported"))
}
