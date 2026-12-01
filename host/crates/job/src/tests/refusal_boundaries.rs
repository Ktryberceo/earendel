#[test]
fn r1_boundaries_argument_diagnostics_name_the_next_valid_call() {
    let ws = MemWs::with(&[("a", "ok")]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let args = |input| {
        let error = job.tool_arguments("read_file", &input).unwrap_err();
        job.argument_refusal("read_file", &error).to_string()
    };
    for bad in [json!("["), json!([])] {
        assert_eq!(args(bad), r#"{"ok":false,"reason":"invalid_arguments","expected":{"required":["path"],"optional":["page","from_line","lines"]}}"#);
    }
    assert_eq!(args(json!({"typo":1})), r#"{"ok":false,"reason":"arguments_mismatch","detail":"read_file has no argument `typo`; it needs `path`. Send the call again with only these arguments: `path`, `page`, `from_line`, `lines`.","unknown":["typo"],"missing":["path"],"expected":{"required":["path"],"optional":["page","from_line","lines"]}}"#);
    assert_eq!(args(json!({"path":null})), r#"{"ok":false,"reason":"arguments_must_be_strings","detail":"The argument `path` must be one text value (not an object, a list or null). Send the same call with `path` as a string, or leave it out when it is optional.","expected":{"required":["path"],"optional":["page","from_line","lines"]}}"#);
    let corrected = job.tool_arguments("read_file", &json!({"path":"./a","from_line":1})).unwrap();
    assert_eq!(read(&job, &h, corrected)["ok"], true);
}

#[test]
fn r1_boundaries_placeholder_and_host_support_keep_the_real_files() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let mut contract = contract("rust");
    contract["needs_launch"] = json!(true);
    let job = tool_job(contract);
    block(job.init(&h, Value::Null)).unwrap();
    job.prepare_support(&h, false).unwrap();
    job.init_tool_loop(8);
    for _ in 0..2 {
        let refused = job.delete_file(&h, &s("earendel_macos.rs"), 1).unwrap();
        assert_eq!(refused.to_string(), r#"{"ok":false,"reason":"read_only_host_support","path":"earendel_macos.rs","detail":"This file is the host's and stays: leave it, it is not delivered as yours."}"#);
    }
    let write = |content| block(job.call_tool(&h, "write_file", &json!({"path":"notes.txt","content":content}), 1)).unwrap().0.unwrap();
    assert_eq!(write("[3072 bytes elided]").to_string(), r#"{"ok":false,"reason":"placeholder_content","path":"notes.txt","detail":"The text \"[N bytes elided]\" only marks an earlier call that was shortened in your history; it is not file content. Read the file with read_file and write the real, complete content."}"#);
    assert!(!ws.files.lock().unwrap().contains_key("notes.txt"));
    assert_eq!(write("real content")["ok"], true);
    assert_eq!(read(&job, &h, json!({"path":"notes.txt"}))["content"], "real content");
    assert!(ws.files.lock().unwrap().contains_key("earendel_macos.rs"));
}

#[test]
fn r1_boundaries_a_helper_without_a_project_root_leaves_the_job_available() {
    let ws = MemWs { root_unavailable: true, ..MemWs::with(&[("a", "readable")]) };
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    job.attrs.lock().unwrap().delegate = true;
    let args = json!({"kind":"build","task":"Write","files":["a"],"check":{"profile":"python_check"}});
    assert_eq!(block(crate::developer_subagent::delegate(&job, &h, &args, 1)).unwrap().to_string(), r#"{"ok":false,"reason":"builder_unavailable"}"#);
    let helper = crate::developer_subagent::Subagent::new(&job, &h, "Inspect".into(), "diagnose", 2, job.board().open("diagnose", "Inspect", "m"));
    let background = call("run_command", json!({"command":"printf ready","background":"true"}));
    assert_eq!(block(helper.execute(&background, true)).unwrap().to_string(), r#"{"ok":false,"reason":"background_not_for_subagent"}"#);
    let corrected = call("read_file", json!({"path":"a"}));
    assert_eq!(block(helper.execute(&corrected, true)).unwrap()["content"], "readable");
}
