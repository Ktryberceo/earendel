use super::*;

fn write(path: &str, content: &str) -> Value {
    call("write_file", json!({"path": path, "content": content}))
}

fn report_text(text: &str) -> Value {
    json!({"content": text, "tool_calls": [], "done_reason": "stop"})
}

fn build(job: &Job, h: &Host<'_>, task: &str, files: &[&str]) -> Value {
    let part = crate::developer_builder::Part {
        files: files.iter().map(|p| p.to_string()).collect(),
        check: json!({"profile": "python_check", "path": ""}),
    };
    block(crate::developer_builder::build(
        job,
        h,
        task.to_string(),
        part,
        1,
    ))
    .unwrap()
}

#[test]
fn failed_check_returns_the_replaced_file_and_retry_merges_the_fix() {
    let ws = builder_ws(&[("calc.py", "x = 0\n")]);
    let chat = Parts::new(
        vec![],
        vec![
            (
                "Draft",
                vec![
                    turn(vec![write("calc.py", "x = 1\n")]),
                    report_text("Draft."),
                ],
            ),
            (
                "Repair",
                vec![
                    turn(vec![write("calc.py", "x = 2\n")]),
                    report_text("Repaired."),
                ],
            ),
        ],
    );
    let cancel = Flag::default();
    let h = host(&ws, &cancel, Some(&chat), None, None);
    let job = builder_job(1);
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);

    *ws.pass_when.lock().unwrap() = Some("x = 2".into());
    let refused = build(&job, &h, "Draft", &["calc.py"]);
    assert_eq!(
        refused.to_string(),
        include_str!("fixtures/builder/part_check_failed.json").trim_end()
    );
    assert_eq!(ws.files.lock().unwrap()["calc.py"], "x = 1\n");

    let retry = build(&job, &h, "Repair", &["calc.py"]);
    assert_eq!(retry["ok"], true, "{retry}");
    assert_eq!(retry["merged"], json!(["calc.py"]));
    assert_eq!(ws.files.lock().unwrap()["calc.py"], "x = 2\n");
}

/// A concurrent writer changes the parent after the builder has taken its copy.
struct EditDuringBuild<'a> {
    project: &'a MemWs,
    chat: Parts,
    edited: AtomicBool,
}

impl Callable for EditDuringBuild<'_> {
    fn identity(&self) -> u64 {
        self.chat.identity()
    }

    fn call<'a>(
        &'a self,
        args: Vec<Value>,
        kwargs: Map<String, Value>,
        scope: Scope,
    ) -> Fut<'a, JR<Value>> {
        if !self.edited.swap(true, Ordering::SeqCst) {
            self.project
                .files
                .lock()
                .unwrap()
                .insert("shared.py".into(), "x = 2\n".into());
        }
        self.chat.call(args, kwargs, scope)
    }

    fn call_sync(&self, args: Vec<Value>, kwargs: Map<String, Value>) -> JR<Value> {
        self.chat.call_sync(args, kwargs)
    }
}

#[test]
fn merge_conflict_returns_both_versions_and_retry_preserves_other_files() {
    let ws = builder_ws(&[("shared.py", "x = 0\n")]);
    let chat = EditDuringBuild {
        project: &ws,
        chat: Parts::new(
            vec![],
            vec![
                (
                    "Draft",
                    vec![
                        turn(vec![
                            write("shared.py", "y = 1\n"),
                            write("kept.py", "z = 1\n"),
                        ]),
                        report_text("Draft."),
                    ],
                ),
                (
                    "Reconcile",
                    vec![
                        turn(vec![write("shared.py", "x = 2\ny = 1\n")]),
                        report_text("Reconciled."),
                    ],
                ),
            ],
        ),
        edited: AtomicBool::new(false),
    };
    let cancel = Flag::default();
    let h = host(&ws, &cancel, Some(&chat), None, None);
    let job = builder_job(1);
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);

    let refused = build(&job, &h, "Draft", &["shared.py", "kept.py"]);
    assert_eq!(
        refused.to_string(),
        include_str!("fixtures/builder/merge_conflict.json").trim_end()
    );
    assert_eq!(ws.files.lock().unwrap()["shared.py"], "x = 2\n");
    assert_eq!(ws.files.lock().unwrap()["kept.py"], "z = 1\n");

    let retry = build(&job, &h, "Reconcile", &["shared.py"]);
    assert_eq!(retry["ok"], true, "{retry}");
    assert_eq!(retry["merged"], json!(["shared.py"]));
    assert_eq!(ws.files.lock().unwrap()["shared.py"], "x = 2\ny = 1\n");
    assert_eq!(ws.files.lock().unwrap()["kept.py"], "z = 1\n");
}
