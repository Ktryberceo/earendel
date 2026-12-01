use super::{NO_SHELL_INSTRUCTION, TOOL_INSTRUCTION};

/// Since 2026-11-25 the host does not judge a delivery: no reviewer compares the source with the
/// request. The no-shell instruction still promised one (revisione 2026-11-29), and so did an
/// external agent's task (developer_agents.rs AGENT_TASK).
#[test]
fn no_instruction_promises_a_reviewer() {
    for text in [TOOL_INSTRUCTION, NO_SHELL_INSTRUCTION, crate::developer_agents::AGENT_TASK] {
        assert!(!text.contains("reviewer") && !text.contains("verification fails"), "{text}");
        assert!(text.contains("person, who tries it"), "{text}");
    }
}
