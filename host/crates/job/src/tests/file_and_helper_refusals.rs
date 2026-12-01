// Compare serialized replies so reordering fields in a refusal is visible.
fn file_helper_call(job: &Job, h: &Host<'_>, name: &str, arguments: Value) -> Value {
    block(job.call_tool(h, name, &arguments, 1)).unwrap().0.unwrap()
}

#[test]
fn r1_file_helper_source_refusals_leave_the_next_edit_available() {
    let ws = MemWs::with(&[("z.txt", "last"), ("a.txt", "first")]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    for (name, args, expected) in [
        ("read_file", json!({"path":"missing.txt"}), r#"{"ok":false,"reason":"file_missing","files":["a.txt","z.txt"]}"#),
        ("apply_edit", json!({"path":"missing.txt","old":"first","new":"one"}), r#"{"ok":false,"reason":"edit_file_missing","files":["a.txt","z.txt"]}"#),
        ("write_file", json!({"path":"a.txt","content":"first"}), r#"{"ok":false,"reason":"no_change","path":"a.txt","detail":"The file already has exactly this content."}"#),
        ("apply_edit", json!({"path":"a.txt","old":"first","new":"first"}), r#"{"ok":false,"reason":"no_change","path":"a.txt","detail":"old and new are identical: the edit would change nothing."}"#),
    ] {
        assert_eq!(file_helper_call(&job, &h, name, args).to_string(), expected);
    }
    assert_eq!(read(&job, &h, json!({"path":"a.txt"}))["content"], "first");
    let corrected = file_helper_call(&job, &h, "apply_edit", json!({"path":"a.txt","old":"first","new":"one"}));
    assert_eq!(corrected["ok"], true, "{corrected}");
    assert_eq!(read(&job, &h, json!({"path":"a.txt"}))["content"], "one");
}

#[test]
fn r1_file_helper_notebook_refusals_preserve_the_cells_until_correction() {
    let original = r#"{"nbformat":4,"nbformat_minor":4,"cells":[]}"#;
    let ws = MemWs::with(&[("notes.ipynb", original)]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    let wrong_type = file_helper_call(&job, &h, "notebook_edit", json!({"path":"plain.txt","cell":"0","mode":"insert"}));
    assert_eq!(wrong_type.to_string(), r#"{"ok":false,"reason":"not_a_notebook","detail":"notebook_edit changes .ipynb files; use apply_edit for other files."}"#);
    for (cell, mode, kind, expected) in [
        ("bad", "insert", "code", r#"{"ok":false,"reason":"invalid_cell","detail":"cell is a number from 1 to 0."}"#),
        ("0", "insert", "text", r#"{"ok":false,"reason":"invalid_cell_type","detail":"cell_type is code or markdown."}"#),
        ("1", "insert", "code", r#"{"ok":false,"reason":"cell_out_of_range","detail":"Insert after a cell from 0 to 0."}"#),
        ("1", "replace", "code", r#"{"ok":false,"reason":"cell_out_of_range","detail":"The notebook has 0 cells, numbered from 1."}"#),
        ("0", "insert", "code", r#"{"ok":false,"reason":"source_required","detail":"Give the cell's complete source."}"#),
        ("0", "append", "code", r#"{"ok":false,"reason":"invalid_mode","detail":"mode is replace, insert or delete."}"#),
    ] {
        let args = json!({"path":"notes.ipynb","cell":cell,"mode":mode,"cell_type":kind});
        assert_eq!(file_helper_call(&job, &h, "notebook_edit", args).to_string(), expected);
    }
    assert_eq!(read(&job, &h, json!({"path":"notes.ipynb"}))["content"], original);
    let args = json!({"path":"notes.ipynb","cell":"0","mode":"insert","source":"print(1)"});
    assert_eq!(file_helper_call(&job, &h, "notebook_edit", args)["ok"], true);
    let stored = read(&job, &h, json!({"path":"notes.ipynb"}));
    let notebook: Value = serde_json::from_str(stored["content"].as_str().unwrap()).unwrap();
    assert_eq!(notebook["cells"][0]["source"], json!(["print(1)"]));
}

#[test]
fn r1_file_helper_attachment_refusals_keep_path_before_reason() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    attach(&job, &h, vec![("ref.pdf", document("datasheet.pdf")), ("raw.widget", vec![0, 1, 2, 3])]);
    assert_eq!(read(&job, &h, json!({"path":"build/in/raw.widget"})).to_string(),
        r#"{"ok":false,"path":"build/in/raw.widget","reason":"binary_file","detail":"read_file returns text; this attached file is binary."}"#);
    assert_eq!(read(&job, &h, json!({"path":"build/in/ref.pdf","page":"two"})).to_string(),
        r#"{"ok":false,"path":"build/in/ref.pdf","reason":"invalid_page","detail":"page is a page number, such as \"2\"."}"#);
    let corrected = read(&job, &h, json!({"path":"build/in/ref.pdf","page":"1"}));
    assert!(corrected["content"].as_str().unwrap().contains("Supply voltage 2.7 3.3 5.5 V"));
}

#[test]
fn r1_file_helper_plan_refusals_preserve_the_last_accepted_plan() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    let update = |steps| file_helper_call(&job, &h, "update_plan", json!({"steps":steps}));
    let boundary = vec![json!({"step":"inspect","status":"done"}); 30];
    assert_eq!(update(json!(boundary))["plan"], json!(boundary));
    let history = job.history();
    for (steps, detail) in [
        (json!([]), "steps must be a list of 1 to 30 steps"),
        (json!(vec![json!({"step":"inspect"}); 31]), "steps must be a list of 1 to 30 steps"),
        (json!([{"step":false}]), "each step needs a step text"),
        (json!([{"step":"inspect","status":"later"}]), "status must be todo, doing or done"),
    ] {
        let expected = format!(r#"{{"ok":false,"reason":"invalid_plan","detail":"{detail}"}}"#);
        assert_eq!(update(steps).to_string(), expected);
    }
    assert_eq!(job.history(), history);
    assert_eq!(update(json!([{"step":"review","status":"doing"}])).to_string(),
        r#"{"ok":true,"plan":[{"step":"review","status":"doing"}]}"#);
}

#[test]
fn r1_file_helper_delegate_validates_before_spending_the_six_calls() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    let delegate = |args: Value| block(crate::developer_subagent::delegate(&job, &h, &args, 1)).unwrap().to_string();
    assert_eq!(delegate(json!({"task":"inspect"})), r#"{"ok":false,"reason":"delegate_disabled"}"#);
    job.attrs.lock().unwrap().delegate = true;
    for (args, expected) in [
        (json!({"kind":"wrong","task":"inspect"}), r#"{"ok":false,"reason":"unknown_kind","kinds":["explore","diagnose","experiment","build"]}"#),
        (json!({"kind":"build","task":"   "}), r#"{"ok":false,"reason":"empty_task"}"#),
        (json!({"kind":"build","task":"è".repeat(2001)}), r#"{"ok":false,"reason":"task_too_long","limit":2000}"#),
    ] {
        assert_eq!(delegate(args), expected);
    }
    let args = json!({"kind":"build","task":"è".repeat(2000)});
    for _ in 0..6 {
        assert_eq!(delegate(args.clone()), r#"{"ok":false,"reason":"part_files_required","detail":"A build part lists the files it may create or change, e.g. [\"parser.py\", \"tests/test_parser.py\"]."}"#);
    }
    assert_eq!(delegate(args), r#"{"ok":false,"reason":"delegation_limit","limit":6}"#);
}

#[test]
fn r1_file_helper_builder_scope_is_checked_before_writing() {
    use crate::{developer_builder::Part, developer_subagent::Subagent};
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    let paths = (0..20).map(|i| format!("p{i}.py")).collect::<Vec<_>>();
    let part = Part::of(&json!({"files":paths,"check":{"profile":"python_test"}})).unwrap();
    let builder = Subagent::new(&job, &h, "Write".into(), "build", 1, job.board().open("build", "Write", "m")).with_part(part);
    let write = |path| call("write_file", json!({"path":path,"content":"print(1)"}));
    let expected = format!(r#"{{"ok":false,"reason":"outside_part","path":"extra.py","files":{}}}"#, json!(paths));
    assert_eq!(block(builder.execute(&write("extra.py"), true)).unwrap().to_string(), expected);
    assert_eq!(block(builder.execute(&write("p19.py"), false)).unwrap().to_string(),
        r#"{"ok":false,"reason":"not_executed","detail":"Not run: a turn runs at most 4 calls that change or run something and 16 reads. Send it again next turn if you still need it."}"#);
    assert!(ws.files.lock().unwrap().is_empty());
    assert_eq!(block(builder.execute(&write("p19.py"), true)).unwrap()["ok"], true);
    assert_eq!(read(&job, &h, json!({"path":"p19.py"}))["content"], "print(1)");
}

#[test]
fn r1_file_helper_unknown_skill_exposes_the_available_names_for_recovery() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(80);
    let index = earendel_core::developer_skills::index(&cfg().scripts_dir.join("developer-skills")).unwrap();
    let read_skill = |name| file_helper_call(&job, &h, "read_skill", json!({"name":name}));
    for level in ["open", "strict"] {
        *ws.level.lock().unwrap() = level.into();
        let names = index.iter().map(|(name, _)| name.as_str())
            .filter(|name| level == "strict" || !matches!(*name, "offline-packages" | "sandbox-rules"))
            .collect::<Vec<_>>();
        let expected = format!(r#"{{"ok":false,"reason":"unknown_skill","skills":{}}}"#, json!(names));
        assert_eq!(read_skill("does-not-exist").to_string(), expected);
        if level == "open" {
            assert_eq!(read_skill("sandbox-rules").to_string(), expected);
        }
        let name = if level == "open" { "python-cli" } else { "sandbox-rules" };
        let corrected = read_skill(name);
        assert_eq!(corrected["ok"], true);
        assert_eq!(corrected["name"], name);
        assert!(!corrected["content"].as_str().unwrap().is_empty());
    }
}
