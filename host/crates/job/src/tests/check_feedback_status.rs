use super::*;

#[test]
fn feedback_preserves_legacy_status_and_field_order() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    let check = json!({"profile":"python_check","path":"main.py"});
    let failed = r#"{"profile":"python_check","path":"main.py","ok":false,"exit_code":null,"timed_out":false}"#;
    let passed = r#"{"profile":"python_check","path":"main.py","ok":true,"exit_code":null,"timed_out":false,"output":"none","passed":"yes: this check passed. When the program also ran as the person will run it, call finish."}"#;
    for (result, expected) in [
        (json!({}), failed),
        (json!({"ok":null}), failed),
        (json!({"ok":false}), failed),
        (json!({"ok":true}), passed),
        (json!({"ok":0}), failed),
        (json!({"ok":-1}), passed),
        (json!({"ok":"0"}), passed),
        (json!({"ok":[]}), failed),
        (json!({"ok":[false]}), passed),
        (json!({"ok":{}}), failed),
        (json!({"ok":{"key":null}}), passed),
        (json!({"ok":{"\u{0}py":"tuple","items":[]}}), failed),
        (json!({"ok":{"\u{0}py":"tuple","items":[false]}}), passed),
        (json!({"ok":{"\u{0}py":"bytes","hex":""}}), failed),
        (json!({"ok":{"\u{0}py":"float","repr":"nan"}}), passed),
        (json!({"\u{0}py":"dict","items":[["ok",true]],"ok":true,"exit_code":3}), failed),
    ] {
        let reply = job.check_feedback(&h, &check, &result).unwrap();
        assert_eq!(reply.to_string(), expected, "{result}");
    }
}

#[test]
fn feedback_uses_the_same_legacy_status_in_rust_diagnostics() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("rust"));
    for (profile, result, expected) in [
        (
            "rust_build",
            json!({"ok":"0","stderr":"warning: unused value"}),
            r#"{"profile":"rust_build","path":"","ok":true,"exit_code":null,"timed_out":false,"stderr":"warning: unused value","built":"build/app, compiled with rustc --edition=2021 main.rs (debug: no -O)","warnings":1,"passed":"yes: this check passed. When the program also ran as the person will run it, call finish."}"#,
        ),
        (
            "rust_build",
            json!({"ok":null,"stderr":"error: bad value"}),
            r#"{"profile":"rust_build","path":"","ok":false,"exit_code":null,"timed_out":false,"error_lines":["error: bad value"],"compiler_errors":[{"code":null,"message":"bad value","locations":[],"details":[],"profiles":["rust_build"]}],"omitted_error_count":0,"stderr":"error: bad value"}"#,
        ),
        (
            "rust_test",
            json!({"ok":{"\u{0}py":"tuple","items":[]},"stdout":"running 2 tests"}),
            r#"{"profile":"rust_test","path":"","ok":false,"exit_code":null,"timed_out":false,"stdout":"running 2 tests","detail":"The test process ended before the test summary: a test or the code it calls exited the process (std::process::exit, abort, a panic outside a test)."}"#,
        ),
        (
            "rust_test",
            json!({"ok":true,"timed_out":true,"stdout":"running 2 tests"}),
            r#"{"profile":"rust_test","path":"","ok":true,"exit_code":null,"timed_out":true,"stdout":"running 2 tests"}"#,
        ),
    ] {
        let check = json!({"profile":profile,"path":""});
        let reply = job.check_feedback(&h, &check, &result).unwrap();
        assert_eq!(reply.to_string(), expected, "{result}");
    }
}
