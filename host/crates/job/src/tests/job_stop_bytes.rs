use super::*;

/// Only elapsed seconds and the byte count of the actual messages depend on the execution.
/// The fixture pins their locations and the order and values of every other field.
fn assert_timed_result(result: &Value, fixture: &str, seen: &[Value]) {
    let mut expected: Value = serde_json::from_str(fixture).unwrap();
    let seconds = expected["phase_seconds"].as_object_mut().unwrap();
    for (phase, marker) in seconds {
        assert_eq!(marker, "measured_seconds");
        let value = &result["phase_seconds"][phase];
        assert!(value.as_f64().is_some_and(|s| s.is_finite() && s >= 0.0), "{phase}: {value}");
        *marker = value.clone();
    }
    let mut messages = seen.iter();
    for row in expected["history"].as_array_mut().unwrap() {
        if row["context_bytes"] == "bytes_sent" {
            let input = messages.next().expect("a recorded turn needs model input");
            row["context_bytes"] = json!(crate::developer_tools::size(input).unwrap());
        }
    }
    assert!(messages.next().is_none(), "model call missing from the history");
    assert_eq!(result.to_string(), expected.to_string());
}

#[test]
fn an_unverified_migration_cannot_be_exported_or_promoted() {
    let ws = MemWs::with(&[("migration.sql", "ALTER TABLE t ADD COLUMN n;\n")]);
    let binding = json!({"data_id":"d".repeat(32),"generation":1,"original_sha256":"0".repeat(64),"current":{"file":"v1.sqlite","sha256":"1".repeat(64),"user_version":1,"tables":[]}});
    *ws.data.lock().unwrap() = Some(binding.clone());
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let mut terms = contract("python");
    terms["needs_migration"] = true.into();
    let job = tool_job(terms);
    block(job.init(&h, binding.clone())).unwrap();
    job.init_tool_loop(8);
    let (reply, done) = block(job.deliver(&h, 1)).unwrap();
    assert!(reply.is_none());
    assert_eq!(
        done.unwrap().to_string(),
        include_str!("fixtures/job_stops/migration_not_verified.json").trim_end()
    );
    assert_eq!(block(job.commit_migration(&h)).unwrap_err().message(), "migration_not_verified");
    assert_eq!(*ws.exports.lock().unwrap(), 0);
    assert_eq!(ws.data.lock().unwrap().as_ref(), Some(&binding));
}

#[test]
fn finish_stops_after_three_empty_source_attempts() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    for turn in 1..=2 {
        let (reply, done) = block(job.finish(&h, &s("Ready."), turn)).unwrap();
        assert!(done.is_none());
        assert_eq!(reply.unwrap()["reason"], "source_creation_required");
    }
    let (reply, done) = block(job.finish(&h, &s("Ready."), 3)).unwrap();
    assert!(reply.is_none());
    assert_eq!(
        done.unwrap().to_string(),
        include_str!("fixtures/job_stops/correction_limit.json").trim_end()
    );
    assert_eq!(*ws.exports.lock().unwrap(), 0);
}

#[test]
fn a_new_job_with_the_persons_answer_passes_the_brief() {
    let brief = json!({"goal":"Read the file","requirements":["Read the file"],"interfaces":[],"constraints":[],
        "acceptance":[],"open_questions":[{"question":"Which file?","changes_result":true,"default":""}]});
    let briefer = Fixed {
        value: py::tuple(vec![brief, json!([])]),
    };
    let actor = Script::new(vec![turn(vec![call("list_files", json!({}))])]);
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let mut h = host(&ws, &cancel, Some(&actor), None, None);
    h.briefer = Some(&briefer);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(1);
    assert_timed_result(
        &block(job.make_brief(&h)).unwrap().unwrap(),
        include_str!("fixtures/job_stops/needs_clarification.json"),
        &[],
    );
    assert!(actor.seen.lock().unwrap().is_empty());

    let mut answered = contract("python");
    answered["clarified"] = true.into();
    answered["request"] = "Read notes.txt.".into();
    let job = tool_job(answered);
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(1);
    assert!(block(job.make_brief(&h)).unwrap().is_none());
    let done = block(job.run_tool_loop(&h)).unwrap();
    assert_timed_result(
        &done,
        include_str!("fixtures/job_stops/turn_limit.json"),
        &actor.seen.lock().unwrap(),
    );
    let seen = actor.seen.lock().unwrap();
    assert_eq!(seen.len(), 1);
    assert!(seen[0].to_string().contains("Read notes.txt."));
    assert_eq!(*ws.exports.lock().unwrap(), 0);
}

#[test]
fn three_turns_without_tools_return_the_last_words_and_stop() {
    let say = |text: &str| json!({"content":text,"tool_calls":[],"done_reason":"stop"});
    let actor = Script::new(vec![
        say("Counting."),
        say("Still counting."),
        say("Five rows."),
        say("Spare turn."),
    ]);
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, Some(&actor), None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let done = block(job.run_tool_loop(&h)).unwrap();
    assert_timed_result(
        &done,
        include_str!("fixtures/job_stops/no_tool_calls.json"),
        &actor.seen.lock().unwrap(),
    );
    let seen = actor.seen.lock().unwrap();
    assert_eq!(seen.len(), 3);
    assert!(seen[1].to_string().contains("No tool was called."));
    assert_eq!(*ws.exports.lock().unwrap(), 0);
}
