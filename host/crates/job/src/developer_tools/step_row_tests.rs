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

#[test]
fn live_background_status_shows_the_process_outcome_and_diagnostic() {
    assert_eq!(redact_diagnostic_paths(r#"bad "C:\Temp Folder\private.csv" line 3"#), r#"bad "…" line 3"#);
    let args = json!({"id":"1"});
    let ended = json!({"ok":true,"running":false,"exit_code":2,"output":"line one","tail":"parser failed at \"/private/tmp/example folder/private.csv\""});
    let row = step_row("command_status", &args, &ended, 0.1);
    assert_eq!(row["ok"], false, "{row}");
    assert!(row["name"].as_str().unwrap().starts_with("✗"));
    assert!(row["name"].as_str().unwrap().contains('2'));
    assert!(row["output"].as_str().unwrap().contains("parser failed"));
    assert!(!row["output"].as_str().unwrap().contains("/private/tmp"));
    let stopped = step_row("command_status", &json!({"id":"5","stop":"true"}),
        &json!({"ok":true,"running":false,"exit_code":-9,"cancelled":true}), 0.1);
    assert_eq!(stopped["ok"], true, "the requested stop succeeded");
    assert!(stopped["name"].as_str().unwrap().contains("-9"), "{stopped}");
    assert!(!row["output"].as_str().unwrap().contains("private.csv"), "{row}");
    for report in [
        json!({"ok":true,"running":false,"exit_code":2,"cancelled":false}),
        json!({"ok":true,"running":false,"exit_code":null,"timed_out":true}),
        json!({"ok":false,"reason":"unknown_command_id"}),
    ] {
        let row = step_row("command_status", &json!({"id":"5","stop":"true"}), &report, 0.1);
        assert_eq!(row["ok"], false, "a stop request alone cannot turn a failure green: {row}");
    }
    for result in [
        json!({"ok":true,"running":true,"output":"compiling"}),
        json!({"ok":true,"running":false,"exit_code":0,"output":"done"}),
    ] {
        let row = step_row("command_status", &args, &result, 0.1);
        assert_eq!(row["ok"], true);
        assert_eq!(row["output"], result["output"]);
    }
}
