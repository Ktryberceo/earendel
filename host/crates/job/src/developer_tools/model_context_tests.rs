use super::*;

/// test_developer_tools.ToolLoopTests.test_a_view_larger_than_the_measured_one_gets_time_to_be_read, natively.
#[test]
fn heavy_gets_its_measured_context_a_larger_view_and_time_to_read_it() {
    let mut cfg = ToolsConfig::default();
    cfg.actor_num_ctx = 65536;
    cfg.tool_context_bytes = TOOL_CONTEXT_BYTES;
    cfg.model_num_ctx = MODEL_NUM_CTX.iter().map(|(m, n)| (m.to_string(), *n)).collect();
    assert_eq!(cfg.num_ctx_for("qwen3.6:35b-coding"), 262144);
    assert_eq!((cfg.num_ctx_for("qwen3.8:27b"), cfg.num_ctx_for("qwen3.5:9b")), (262144, 32768));
    assert_eq!(cfg.num_ctx_for("another-model"), 65536);
    assert_eq!(cfg.view_bytes_for("qwen3.6:35b-coding"), 4 * TOOL_CONTEXT_BYTES);
    assert_eq!(cfg.view_bytes_for("qwen3.8:27b"), 4 * TOOL_CONTEXT_BYTES);
    assert_eq!(turn_limit_for(Some(40.0), TOOL_CONTEXT_BYTES, &cfg), turn_limit_for(Some(40.0), 0, &cfg));
    assert_eq!(turn_limit_for(Some(40.0), 4 * TOOL_CONTEXT_BYTES, &cfg), turn_limit_for(Some(40.0), 0, &cfg) + 984);
    assert_eq!(turn_limit_for(None, 4 * TOOL_CONTEXT_BYTES, &cfg), ACTOR_TURN_LIMIT_S + 984);
}
