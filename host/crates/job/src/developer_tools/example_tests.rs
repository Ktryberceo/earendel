use super::*;

#[test]
fn test_only_a_clean_run_of_the_program_itself_is_an_example() {
    let ok = json!({"ok": true, "exit_code": 0, "stdout": "\n500.00\nsecond line\n"});
    assert_eq!(example("run_command", &json!({"command": "build/app   120"}), &ok), Some(json!({"command": "build/app 120", "output": "500.00"})));
    assert_eq!(example("run_command", &json!({"command": "python3 bpm.py 60"}), &ok).unwrap()["command"], "python3 bpm.py 60");
    for (name, arguments, result) in [
        ("run_check", json!({"command": "build/app 120"}), ok.clone()),
        ("run_command", json!({"command": "build/app 120 | head"}), ok.clone()),
        ("run_command", json!({"command": "ls build"}), ok.clone()),
        ("run_command", json!({"command": "build/app 120", "stdin": "5"}), ok.clone()),
        ("run_command", json!({"command": "build/app 0"}), json!({"ok": false, "exit_code": 1, "stderr": "errore"})),
        ("run_command", json!({"command": "build/app"}), json!({"ok": true, "exit_code": 0, "stdout": "  \n"})),
    ] {
        assert_eq!(example(name, &arguments, &result), None, "{arguments}");
    }
}

#[test]
fn test_the_example_is_the_last_clean_recorded_run_of_the_program() {
    let row = |command: &str, ok: bool, code: i64, stdin: bool, out: &str| json!({"phase": "command", "program": "build/app", "ok": ok, "exit_code": code, "command": command, "with_stdin": stdin, "stdout_head": out});
    let history = json!([row("build/app 60", true, 0, false, "1000.00\n"), row("build/app 120", true, 0, false, "500.00\n"),
                         row("build/app 7", true, 0, true, "1\n"), row("build/app 3 | head", true, 0, false, "2\n"),
                         row("build/app 0", false, 1, false, ""), {"phase": "check", "ok": true}]);
    assert_eq!(example_from(&history), Some(json!({"command": "build/app 120", "output": "500.00"})));
    assert_eq!(example_from(&json!([])), None);
    assert_eq!(example_from(&json!([{"phase": "command", "program": "build/app", "ok": true, "exit_code": 0}])), None);
}

/// collaudo-unica, 2026-11-25: the job ran «build/app --top 3 sample.txt», deleted sample.txt and
/// the delivery still showed that command. A run on a file that is gone is not the example.
#[test]
fn the_example_never_names_a_file_the_project_no_longer_has() {
    let row = |command: &str, out: &str| json!({"phase": "command", "program": "build/app", "ok": true, "exit_code": 0, "command": command, "with_stdin": false, "stdout_head": out});
    let history = json!([row("build/app notes/long.txt", "12 lines\n"), row("python3 main.py add Dune", "ok\n"), row("build/app --top 3 sample.txt", "the 7\n")]);
    let gone = |path: &str| path != "sample.txt";
    assert_eq!(example_from_where(&history, &gone), Some(json!({"command": "python3 main.py add Dune", "output": "ok"})));
    assert_eq!(example_from_where(&history, &|path: &str| path == "main.py"), Some(json!({"command": "python3 main.py add Dune", "output": "ok"})));
    assert_eq!(example_from_where(&history, &|_: &str| false), None, "every run names a missing file");
    assert_eq!(example_from(&history), Some(json!({"command": "build/app --top 3 sample.txt", "output": "the 7"})));
    assert_eq!(file_arguments("build/app --top 3 sample.txt"), vec!["sample.txt"]);
    assert_eq!(file_arguments("python3 src/tool.py ./data/in.csv 3.5 -o out.json v2"), vec!["src/tool.py", "data/in.csv", "out.json"]);
    assert!(file_arguments("./build/app 120 --rate 0.07 hello").is_empty());
}
