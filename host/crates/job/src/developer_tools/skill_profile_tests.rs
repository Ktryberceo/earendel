use super::TOOL_PROFILES;

#[test]
fn published_run_check_schemas_keep_the_profile_names_in_order() {
    for tools in [super::tools(), super::no_shell_tools(), super::open_tools()] {
        let check = tools.as_array().unwrap().iter().find(|t| t["function"]["name"] == "run_check").unwrap();
        assert_eq!(check["function"]["parameters"]["properties"]["profile"]["enum"], serde_json::json!(TOOL_PROFILES));
    }
}

/// Revisione 2026-11-29: the sandbox-rules skill listed launch_cli and launch_gui, which run_check
/// refuses (they are the host's own checks), and left out shell_check and shell_test.
#[test]
fn the_sandbox_skill_table_names_exactly_the_profiles_run_check_takes() {
    let skill = std::fs::read_to_string(std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../scripts/developer-skills/sandbox-rules.md")).unwrap();
    let table = &skill[skill.find("## run_check profiles").expect("table")..];
    let table = &table[..table.find("\n\n").expect("table end")];
    let mut named: Vec<&str> = Vec::new();
    for row in table.lines().filter(|l| l.starts_with("| `")) {
        let first = row.split('|').nth(1).unwrap_or("");
        named.extend(first.split('`').skip(1).step_by(2));
    }
    for profile in &named {
        assert!(TOOL_PROFILES.contains(profile), "the skill names {profile}, which run_check refuses");
    }
    for profile in TOOL_PROFILES {
        assert!(named.contains(&profile), "the skill does not describe {profile}");
    }
}
