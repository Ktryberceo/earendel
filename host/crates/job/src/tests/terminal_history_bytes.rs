use super::*;

fn row(job: &Job, reason: &str) -> Value {
    let rows: Vec<_> = job.history().into_iter().filter(|r| r["reason"] == reason).collect();
    assert_eq!(rows.len(), 1, "{reason}: {rows:?}");
    rows.into_iter().next().unwrap()
}

#[test]
fn timed_out_turn_resumes_and_delivers_the_unchanged_source_facts() {
    let ws = MemWs::with(&[("main.py", "print(2)\n")]);
    let cancel = Flag::default();
    let chat = Script::new(vec![
        json!({"raise_timeout":"local_model_timeout"}),
        turn(vec![call("finish", json!({"summary":"main.py prints 2."}))]),
    ]);
    let checks = Fixed { value: json!([]) };
    let mut h = host(&ws, &cancel, Some(&chat), None, None);
    h.overrides.insert("mandatory_checks".into(), &checks);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let done = block(job.run_tool_loop(&h)).unwrap();
    assert_eq!(done["ok"], true, "{done}");
    assert_eq!(
        row(&job, "turn_timeout").to_string(),
        include_str!("fixtures/history/turn_timeout.json").trim_end()
    );
    assert_eq!(
        done["acceptance"].to_string(),
        include_str!("fixtures/history/no_changes.json").trim_end()
    );
    assert_eq!(ws.files.lock().unwrap()["main.py"], "print(2)\n");
    assert!(chat.seen.lock().unwrap()[1]
        .to_string()
        .contains("Your previous turn took too long"));
}

#[test]
fn rewrite_refused_early_records_the_two_history_rows_before_a_successful_edit() {
    let content: String = (1..=400).map(|i| format!("const line{i} = {i};\n")).collect();
    let ws = MemWs::with(&[("app.js", &content)]);
    let cancel = Flag::default();
    let job = tool_job(contract("node"));
    let chat = NamesWrite {
        job: &job,
        ws: &ws,
        cancel: &cancel,
        path: "app.js",
        named: AtomicBool::new(false),
        then: Script::new(vec![
            turn(vec![call(
                "apply_edit",
                json!({"path":"app.js","old":"const line7 = 7;","new":"const line7 = 70;"}),
            )]),
            turn(vec![call("finish", json!({"summary":"Updated line 7."}))]),
        ]),
    };
    let checks = Fixed {
        value: json!([{"profile":"node_check","path":"app.js"}]),
    };
    let passing = Fixed {
        value: json!({"ok":true,"exit_code":0,"stdout":"","stderr":""}),
    };
    let mut h = host(&ws, &cancel, Some(&chat), None, None);
    h.overrides.insert("mandatory_checks".into(), &checks);
    h.overrides.insert("check".into(), &passing);
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let done = block(job.run_tool_loop(&h)).unwrap();
    assert_eq!(done["ok"], true, "{done}");
    let history = job.history();
    let start = history.iter().position(|r| r["reason"] == "rewrite_refused_early").unwrap();
    assert_eq!(
        json!(&history[start..start + 2]).to_string(),
        include_str!("fixtures/history/rewrite_refused_early.json").trim_end()
    );
    assert_eq!(
        ws.files.lock().unwrap()["app.js"],
        content.replace("const line7 = 7;", "const line7 = 70;")
    );
}

#[test]
fn thinking_budget_keeps_the_measured_duration_and_recovers_on_the_next_turn() {
    let ws = MemWs::with(&[("main.py", "print(2)\n")]);
    let cancel = Flag::default();
    let chat = Script::new(vec![
        json!({"raise":"thinking_budget"}),
        turn(vec![call("finish", json!({"summary":"main.py prints 2."}))]),
    ]);
    let checks = Fixed { value: json!([]) };
    let mut h = host(&ws, &cancel, Some(&chat), None, None);
    h.overrides.insert("mandatory_checks".into(), &checks);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let done = block(job.run_tool_loop(&h)).unwrap();
    assert_eq!(done["ok"], true, "{done}");
    let lost = row(&job, "thinking_budget");
    let elapsed = lost["elapsed_s"].as_f64().unwrap();
    assert!(elapsed.is_finite() && elapsed >= 0.0, "{lost}");
    // CLOCK_UPTIME_RAW is real. Only the duration varies in this ordered record.
    let expected = json!({"step":1,"phase":"turn","ok":false,"reason":"thinking_budget","elapsed_s":lost["elapsed_s"]});
    assert_eq!(lost.to_string(), expected.to_string());
    assert!(chat.seen.lock().unwrap()[1].to_string().contains("Your previous turn reasoned past its budget and was stopped before any tool call. Act now: make the single most useful tool call for the next step."));
    assert_eq!(done["acceptance"]["state"], "no_changes");
}
