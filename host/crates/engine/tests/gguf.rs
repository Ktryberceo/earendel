//! KV cache size from the GGUF attention shape, at f16 and at a quantized type.

use earendel_engine::gguf::{kv_bytes, kv_bytes_per_token};
use serde_json::{json, Map, Value};

fn meta(v: Value) -> Map<String, Value> {
    v.as_object().unwrap().clone()
}

#[test]
fn kv_bytes_scale_with_context_and_type() {
    // A hybrid model: 40 layers, one in four with full attention, 2 KV heads of 256.
    let m = meta(json!({"general.architecture": "qwen35moe", "qwen35moe.block_count": 40, "qwen35moe.full_attention_interval": 4,
        "qwen35moe.attention.head_count_kv": 2, "qwen35moe.attention.key_length": 256, "qwen35moe.attention.value_length": 256}));
    assert_eq!(kv_bytes_per_token(&m), Some(10 * 2 * 512 * 2));
    assert_eq!(kv_bytes(&m, 262144, "f16"), Some(5 << 30));
    // q8_0: blocks of 32 values in 34 bytes.
    assert_eq!(kv_bytes(&m, 262144, "q8_0"), Some((5u64 << 30) / 64 * 34));
    assert_eq!(kv_bytes(&m, 262144, "q4_0"), Some((5u64 << 30) / 64 * 18));
    assert_eq!(kv_bytes(&m, 262144, "nope"), None);
}
