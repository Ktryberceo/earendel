use super::*;

#[test]
fn each_tool_call_is_a_row_with_duration_command_and_a_short_output_tail() {
    let out = (0..20).map(|i| format!("riga {i}")).collect::<Vec<_>>().join("\n") + "\nerrore in /Users/persona/segreto/x.rs:3";
    let row = step_row("run_command", &json!({"command": "cargo test", "stdin": ""}), &json!({"ok": true, "stdout": out, "exit_code": 0}), 41.4);
    assert_eq!(row["name"], "✓ esegue: cargo test · 41 s");
    assert_eq!(row["arguments"], json!({"command": "cargo test"}));
    let output = row["output"].as_str().unwrap();
    assert_eq!(output.lines().next(), Some("riga 15"));
    assert!(output.lines().count() <= STEP_TAIL_LINES && !output.contains("/Users"));
    let row = step_row("run_check", &json!({"profile": "rust_test"}), &json!({"ok": false, "stderr": "x".repeat(2000)}), 75.0);
    assert_eq!(row["name"], "✗ controlla: rust_test (non riuscito) · 1:15");
    assert!(row["output"].as_str().unwrap().chars().count() <= STEP_TAIL_CHARS);
    let row = step_row("write_file", &json!({"path": "src/`main`.rs", "content": "fn main() {}"}), &json!({"ok": true}), 0.2);
    assert_eq!((row["name"].as_str().unwrap(), &row["arguments"], &row["output"]), ("✓ scrive src/'main'.rs · 0 s", &json!({"path": "src/`main`.rs"}), &json!("")));
}

/// Prova guidata 2026-11-27: the English app showed «aggiorna il piano», «esegue: cargo init»,
/// «controlla: cargo_test» in a job's rows. The rows follow the app's language.
#[test]
fn the_rows_follow_the_apps_language() {
    earendel_i18n::FORCED.with(|f| f.set(Some(true)));
    let rows = [
        step_text("run_command", &json!({"command": "cargo init"}), &json!({"ok": true})),
        step_text("run_check", &json!({"profile": "cargo_test"}), &json!({"ok": false})),
        step_text("list_files", &json!({}), &json!({"ok": true})),
        step_text("write_file", &json!({"path": "src/main.rs"}), &json!({"ok": true})),
        step_text("update_plan", &json!({"steps": [{"step": "Write the parser", "status": "doing"}]}), &json!({"ok": true})),
        crate::connector_tool::step_text(&json!({"connector": "GitHub", "tool": "issues"})),
        crate::connector_tool::step_text(&json!({"connector": "GitHub"})),
        crate::connector_tool::write_step_text(&json!({"connector": "GitHub", "tool": "comment"})),
    ];
    earendel_i18n::FORCED.with(|f| f.set(None));
    assert_eq!(rows[..5], ["✓ runs: `cargo init`", "✗ checks: cargo_test (failed)", "✓ lists the project files", "✓ writes `src/main.rs`",
                           "✓ updates the plan (now: Write the parser)"].map(String::from));
    assert_eq!(rows[5..], ["reads from GitHub: issues", "looks at what GitHub offers", "changes on GitHub: comment"].map(String::from));
}
