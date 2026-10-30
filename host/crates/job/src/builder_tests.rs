//! Builder subagents (developer_builder.rs) on the real sandbox workspace: each part's copy is a
//! real folder under `.earendel/parts/`, its check really runs Python in the sandbox, and the
//! merged files land in the project. The model is a script; no real model runs.

use crate::developer_job::{ClassAttrs, Host, Job, Kind, Transport};
use crate::developer_jobs::JobsConfig;
use crate::developer_review_v2::Fut;
use crate::job_runner::RustWs;
use crate::jobs_host::{Callable, Cancel, Scope, Workspace, JR};
use crate::jobs_py::{self as py, s};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

struct Temp(PathBuf);

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn python() -> String {
    ["/opt/homebrew/bin/python3", "/usr/bin/python3"].iter().find(|p| Path::new(p).exists()).expect("python3").to_string()
}

#[derive(Default)]
struct Flag(AtomicBool);

impl Cancel for Flag {
    fn is_set(&self) -> bool {
        self.0.load(Ordering::SeqCst)
    }
    fn set(&self) {
        self.0.store(true, Ordering::SeqCst)
    }
    fn as_value(&self) -> Value {
        Value::Null
    }
}

struct NoTransport;

impl Transport for NoTransport {
    fn thinking_supported<'a>(&'a self, _model: &'a Value) -> Fut<'a, JR<bool>> {
        Box::pin(async { Ok(false) })
    }
    fn engine_answers<'a>(&'a self, _limit: f64) -> Fut<'a, JR<bool>> {
        Box::pin(async { Ok(true) })
    }
}

fn call(name: &str, arguments: Value) -> Value {
    json!({"function": {"name": name, "arguments": arguments}})
}

fn turn(calls: Vec<Value>) -> Value {
    json!({"content": "", "tool_calls": calls, "done_reason": "stop"})
}

/// Arc's turns in order; each part's turns by the task in its opening, each call 0.2 s.
struct Model {
    arc: Mutex<Vec<Value>>,
    parts: Mutex<Vec<(String, Vec<Value>)>>,
}

impl Callable for Model {
    fn identity(&self) -> u64 {
        self as *const Model as u64
    }
    fn call<'a>(&'a self, args: Vec<Value>, _kwargs: Map<String, Value>, _scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let messages = args.get(1).cloned().unwrap_or(Value::Null).to_string();
            let reply = {
                let mut parts = self.parts.lock().unwrap();
                match parts.iter_mut().find(|(k, _)| messages.contains(&format!("<task>\\n{k}"))) {
                    Some((_, queue)) if !queue.is_empty() => Some(queue.remove(0)),
                    Some(_) => Some(turn(vec![call("report", json!({"result": "done"}))])),
                    None => None,
                }
            };
            let reply = match reply {
                Some(r) => {
                    tokio::time::sleep(std::time::Duration::from_millis(200)).await;
                    r
                }
                None => {
                    let mut arc = self.arc.lock().unwrap();
                    if arc.is_empty() { turn(vec![]) } else { arc.remove(0) }
                }
            };
            Ok(py::tuple(vec![reply, json!({"eval_count": 1})]))
        })
    }
    fn call_sync(&self, _args: Vec<Value>, _kwargs: Map<String, Value>) -> JR<Value> {
        Ok(Value::Null)
    }
}

fn host<'a>(ws: &'a dyn Workspace, cancel: &'a Flag, chat: &'a dyn Callable) -> Host<'a> {
    Host {
        workspace: ws,
        cancel,
        generator: None,
        reviewer: None,
        chat: Some(chat),
        notify: None,
        briefer: None,
        progress_observer: None,
        live_sink: None,
        acceptance_generate: None,
        contract_generate: None,
        judge_generate: None,
        vision: None,
        review_v2_generate: None,
        overrides: HashMap::new(),
        engine_probe: None,
        thinking_supported: None,
        chat_turn_module: None,
        chat_turn_default: None,
        transport: &NoTransport,
        web: None,
        today: None,
        connectors: None,
    }
}

fn part(task: &str, module: &str, function: &str, body: &str, expected: &str) -> (Value, (String, Vec<Value>)) {
    let test = format!("tests/test_{module}.py");
    let source = format!("def {function}(text):\n{body}\n");
    let tests = format!(
        "import unittest\nfrom {module} import {function}\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual({function}('a b. c d e.'), {expected})\n\nif __name__ == '__main__':\n    unittest.main()\n"
    );
    let delegate = call("delegate", json!({"task": task, "kind": "build", "files": [format!("{module}.py"), test.clone()],
                                          "check": {"profile": "python_test", "path": "tests"}}));
    let script = vec![
        turn(vec![call("write_file", json!({"path": format!("{module}.py"), "content": source})),
                  call("write_file", json!({"path": test, "content": tests}))]),
        turn(vec![call("report", json!({"result": format!("{module}.{function} with its test")}))]),
    ];
    (delegate, (task.to_string(), script))
}

/// Two parts at once on the real sandbox: each in its own folder, its check run by Python, both
/// merged; the part folders are gone afterwards and the project's own file is untouched.
#[test]
fn two_parts_build_in_real_copies_run_their_checks_and_merge() {
    let root = std::env::temp_dir().join(format!("earendel-builder-{}-{}", std::process::id(), crate::journal::new_job_id()));
    std::fs::create_dir_all(&root).unwrap();
    let root = Temp(root.canonicalize().unwrap());
    std::fs::write(root.0.join("main.py"), "print('main')\n").unwrap();
    let (a, part_a) = part("Part words: count the words.", "words", "count_words", "    return len(text.split())", "5");
    let (b, part_b) = part("Part sentences: count the sentences.", "sentences", "count_sentences", "    return text.count('.')", "2");
    let model = Model { arc: Mutex::new(vec![turn(vec![a, b])]), parts: Mutex::new(vec![part_a, part_b]) };
    let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
    let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
    let cancel = Flag::default();
    let h = host(&ws, &cancel, &model);
    let contract = json!({"request": "Statistiche di un testo.", "runtime": "python", "role": "development", "needs_launch": false, "limit_s": 3600});
    let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs { delegate: true, ..ClassAttrs::default() },
                       JobsConfig::default(), contract, s("fixture-model"), Value::Null);
    job.st().tl.parallel = 2;
    crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(2);
    let _ = crate::bridge::block_on(job.run_tool_loop(&h));
    let rows: Vec<Value> = job.history().into_iter().filter(|r| r["phase"] == "delegate").collect();
    assert_eq!(rows.len(), 2, "{rows:?}");
    for row in &rows {
        assert_eq!((row["ok"].clone(), row["check_ok"].clone()), (json!(true), json!(true)), "{row}");
    }
    let (a0, a1) = (rows[0]["started_at"].as_f64().unwrap(), rows[0]["ended_at"].as_f64().unwrap());
    let (b0, b1) = (rows[1]["started_at"].as_f64().unwrap(), rows[1]["ended_at"].as_f64().unwrap());
    assert!(a0 < b1 && b0 < a1, "the two parts worked at the same time: {rows:?}");
    for file in ["words.py", "tests/test_words.py", "sentences.py", "tests/test_sentences.py"] {
        assert!(root.0.join(file).is_file(), "{file} merged");
    }
    assert_eq!(std::fs::read_to_string(root.0.join("main.py")).unwrap(), "print('main')\n");
    let parts = root.0.join(crate::developer_builder::PARTS_DIR);
    let left: Vec<_> = std::fs::read_dir(&parts).map(|d| d.flatten().map(|e| e.path()).collect()).unwrap_or_default();
    assert!(left.is_empty(), "part folders removed: {left:?}");
    let listed: Vec<String> = py::list(&ws.list_files().unwrap()).iter().map(|r| py::str_of(&r["path"])).collect();
    assert!(listed.iter().all(|p| !p.starts_with(".earendel")), "{listed:?}");
}
