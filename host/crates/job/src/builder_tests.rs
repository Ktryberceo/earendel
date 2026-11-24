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

/// Live test final17: a job on a project that already had main.py (load_books) and test_main.py
/// rewrote main.py as one line; test_main.py then failed on an ImportError and the delivery said
/// "verificato". The tests the project had, which passed before the job, are run again at finish:
/// failing, they go back to Arc and the job is not verified; restored, finish goes on.
#[test]
fn tests_the_project_already_had_must_still_pass_at_finish() {
    let root = std::env::temp_dir().join(format!("earendel-existing-{}-{}", std::process::id(), crate::journal::new_job_id()));
    std::fs::create_dir_all(&root).unwrap();
    let root = Temp(root.canonicalize().unwrap());
    let main = "def load_books(rows):\n    return [r for r in rows if r]\n";
    std::fs::write(root.0.join("main.py"), main).unwrap();
    std::fs::write(root.0.join("test_main.py"), "import unittest\nfrom main import load_books\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(load_books(['a', '']), ['a'])\n").unwrap();
    let finish = call("finish", json!({"summary": "Fatto."}));
    let model = Model {
        arc: Mutex::new(vec![
            turn(vec![call("write_file", json!({"path": "main.py", "content": "print(365)\n"})), finish.clone()]),
            turn(vec![call("write_file", json!({"path": "main.py", "content": format!("{main}\nprint(365)\n")})), finish]),
        ]),
        parts: Mutex::new(vec![]),
    };
    let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
    let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
    let cancel = Flag::default();
    let h = host(&ws, &cancel, &model);
    let contract = json!({"request": "Quanti giorni mancano a Natale?", "runtime": "python", "role": "development", "needs_launch": false, "limit_s": 3600});
    let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs::default(), JobsConfig::default(), contract, s("fixture-model"), Value::Null);
    crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(3);
    let _ = crate::bridge::block_on(job.run_tool_loop(&h));
    assert!(job.st().tl.opening.iter().any(|m| m.to_string().contains("<existing_tests>The project already has tests that pass now: test_main.py")), "Arc is told at the start");
    let rows: Vec<Value> = job.history().into_iter().filter(|r| r["phase"] == "existing_tests").collect();
    assert_eq!(rows.len(), 2, "{rows:?}");
    assert_eq!((rows[0]["ok"].clone(), rows[0]["files"].clone()), (json!(true), json!(["test_main.py"])), "measured before the job");
    assert_eq!(rows[1]["ok"], json!(false));
    assert!(rows[1]["output"].as_str().unwrap().contains("load_books"), "the reason reaches Arc: {}", rows[1]);
    // Restored in the second turn: no third existing-tests failure, the finish went on.
    assert!(job.history().iter().any(|r| r["phase"] == "check" && r["origin"] == "finish"), "{:?}", job.history());
}

#[test]
fn existing_tests_are_found_and_timed_from_their_first_run() {
    use crate::tool_loop::{existing_tests_limit, is_existing_test};
    for yes in ["test_main.py", "tests/test_soci.py", "lib/stats_test.py"] {
        assert!(is_existing_test(yes), "{yes}");
    }
    for no in ["main.py", "build/test_x.py", ".earendel/parts/a/test_x.py", "test_data.json", "tests/__pycache__/test_x.py"] {
        assert!(!is_existing_test(no), "{no}");
    }
    assert_eq!(existing_tests_limit(0.4), 20.0);
    assert_eq!(existing_tests_limit(10.0), 40.0);
    assert_eq!(existing_tests_limit(500.0), 300.0);
}


/// Live test final17: four parts failed their check on "NO TESTS RAN" or `import pytest`, causes a
/// builder cannot guess from "it failed". The part says to write unittest tests in the check's
/// folder, and a failure on either cause says what to do.
#[test]
fn a_part_check_with_no_tests_or_pytest_says_what_to_write() {
    use crate::developer_builder::{check_detail, Part};
    let part = Part::of(&json!({"files": ["soci.py", "tests/test_soci.py"], "check": {"profile": "python_test", "path": "tests"}})).unwrap();
    let opening = part.opening();
    assert!(opening.contains("unittest (pytest is not installed)") && opening.contains("test_*.py files in tests/"), "{opening}");
    let none = check_detail(&part, "----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN");
    assert!(none.contains("found no tests") && none.contains("tests/"), "{none}");
    let pytest = check_detail(&part, "ModuleNotFoundError: No module named 'pytest'");
    assert!(pytest.contains("pytest is not installed") && pytest.contains("unittest"), "{pytest}");
    assert!(check_detail(&part, "AssertionError: 2 != 3").contains("Fix your part's files"));
    let command = Part::of(&json!({"files": ["a.js"], "check": "node a.js"})).unwrap();
    assert!(!command.opening().contains("unittest"), "only for Python test checks");
}

/// Live test final17: a routine's question on a project was answered right ("venerdì") without
/// touching files; finish was refused as not_matched (the checker ran main.py) and the model then
/// rewrote main.py to print the answer. A job that changed nothing is not held to a program's checks.
#[test]
fn a_finish_that_changed_nothing_is_not_held_to_the_checker() {
    let run = |arc: Vec<Value>| {
        let root = std::env::temp_dir().join(format!("earendel-unchanged-{}-{}", std::process::id(), crate::journal::new_job_id()));
        std::fs::create_dir_all(&root).unwrap();
        let root = Temp(root.canonicalize().unwrap());
        std::fs::write(root.0.join("main.py"), "print('statistiche')\n").unwrap();
        let model = Model { arc: Mutex::new(arc), parts: Mutex::new(vec![]) };
        let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
        let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
        let cancel = Flag::default();
        let h = host(&ws, &cancel, &model);
        let contract = json!({"request": "Che giorno sarà il 25 dicembre 2026? Rispondi senza toccare i file.", "runtime": "python", "role": "development", "needs_launch": false, "limit_s": 3600});
        let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs { contract_first: true, ..ClassAttrs::default() }, JobsConfig::default(), contract, s("fixture-model"), Value::Null);
        crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
        job.init_tool_loop(2);
        // The contract the checker would run: the program must print the answer.
        job.st().tl.acceptance_contract = json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "keys": "", "files": []}, "sees": "Il programma dice venerdì.", "shows": ["venerdì"]}]});
        job.st().tl.contract_asked = true;
        let _ = crate::bridge::block_on(job.run_tool_loop(&h));
        job.history()
    };
    let finish = call("finish", json!({"summary": "Sarà venerdì."}));
    let unchanged = run(vec![turn(vec![finish.clone()])]);
    assert!(unchanged.iter().any(|r| r["phase"] == "unchanged"), "{unchanged:?}");
    assert!(!unchanged.iter().any(|r| r["phase"] == "checker"), "no checker for a job that changed nothing: {unchanged:?}");
    // Never a success nor verified, and the delivery says no file changed.
    let headline = crate::developer_checker::headline("python_test", &Value::Null, &json!({"state": "no_changes", "reason": "no_changes"})).unwrap();
    assert!(headline.starts_with("Nessuna modifica: non ho cambiato nessun file") && headline.contains("non è stato fatto"), "{headline}");
    assert!(!crate::developer_checker::labelled_verified(&json!({"ok": true, "acceptance": {"state": "no_changes"}})));
    let changed = run(vec![turn(vec![call("write_file", json!({"path": "main.py", "content": "print('altro')\n"})), finish])]);
    assert!(changed.iter().any(|r| r["phase"] == "checker"), "a change is checked as before: {changed:?}");
}

/// The contract model's answers in order; an `Err` is a call that fails as the engine reports it.
struct Contracts {
    answers: Mutex<Vec<Result<Value, String>>>,
    seen: Mutex<Vec<String>>,
    steps: Mutex<Vec<String>>,
}

impl Callable for Contracts {
    fn identity(&self) -> u64 {
        self as *const Contracts as u64
    }
    fn call<'a>(&'a self, args: Vec<Value>, _kwargs: Map<String, Value>, _scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            self.seen.lock().unwrap().push(args.first().cloned().unwrap_or(Value::Null).to_string());
            self.steps.lock().unwrap().push(args.get(5).map(py::str_of).unwrap_or_default());
            let mut answers = self.answers.lock().unwrap();
            match if answers.is_empty() { Err("review_output_limit".to_string()) } else { answers.remove(0) } {
                Ok(value) => Ok(py::tuple(vec![value, json!({"eval_count": 1})])),
                Err(reason) => Err(crate::jobs_host::JobError::raise("OutputLimit", reason)),
            }
        })
    }
    fn call_sync(&self, _args: Vec<Value>, _kwargs: Map<String, Value>) -> JR<Value> {
        Ok(Value::Null)
    }
}

/// Live test final27 (progetto-2b3e8820e107, 2026-11-02): «un programma Python da riga di comando
/// che legge un file di testo e mostra le dieci parole più usate». The contract, asked before any
/// code, ran into the 8000-token cap (`review_output_limit`); nobody asked again, so a word counter
/// that a person's checks found right was delivered «Con riserve» as `no_contract`. A contract that
/// failed is asked once more when the checker would run, with the programs Arc delivered, and the
/// checker runs it.
#[test]
fn a_contract_that_failed_before_the_code_is_asked_again_and_run_at_finish() {
    let root = std::env::temp_dir().join(format!("earendel-late-contract-{}-{}", std::process::id(), crate::journal::new_job_id()));
    std::fs::create_dir_all(&root).unwrap();
    let root = Temp(root.canonicalize().unwrap());
    let program = "import collections, re, sys\n\ndef main():\n    if len(sys.argv) != 2:\n        print('Uso: python3 main.py <file>', file=sys.stderr)\n        return 2\n    try:\n        text = open(sys.argv[1], encoding='utf-8').read()\n    except OSError as error:\n        print(f'Errore: {error.strerror}: {sys.argv[1]}', file=sys.stderr)\n        return 1\n    words = re.findall(r'[^\\W\\d_]+', text.lower())\n    for word, count in collections.Counter(words).most_common(10):\n        print(f'{word}: {count}')\n    return 0\n\nif __name__ == '__main__':\n    sys.exit(main())\n";
    let contract = json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
        {"given": {"args": ["testo.txt"], "stdin": "", "keys": "", "steps": [], "files": [{"name": "testo.txt", "text": "Parole parole PAROLE file\n"}]},
         "sees": "Mostra parole con 3 e file con 1.", "shows": ["parole"]},
        {"given": {"args": ["altro.txt"], "stdin": "", "keys": "", "steps": [], "files": [{"name": "altro.txt", "text": "file File mondo\n"}]},
         "sees": "Mostra file con 2 e mondo con 1.", "shows": ["file"]}]});
    let contracts = Contracts { answers: Mutex::new(vec![Err("review_output_limit".into()), Ok(contract)]), seen: Mutex::new(vec![]), steps: Mutex::new(vec![]) };
    let finish = call("finish", json!({"summary": "Conta le parole."}));
    let model = Model { arc: Mutex::new(vec![turn(vec![call("write_file", json!({"path": "main.py", "content": program})), finish])]), parts: Mutex::new(vec![]) };
    let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
    let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
    let cancel = Flag::default();
    let mut h = host(&ws, &cancel, &model);
    h.contract_generate = Some(&contracts);
    let request = json!({"request": "Crea un nuovo progetto: un programma Python da riga di comando che legge un file di testo e mostra le dieci parole più usate con quante volte compaiono, senza distinguere maiuscole e minuscole. Aggiungi i test.",
                         "runtime": "python", "role": "development", "needs_launch": false, "limit_s": 3600});
    let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs { contract_first: true, ..ClassAttrs::default() }, JobsConfig::default(), request, s("fixture-model"), Value::Null);
    crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(2);
    let _ = crate::bridge::block_on(job.run_tool_loop(&h));
    let history = job.history();
    let checker = history.iter().find(|r| r["phase"] == "checker").unwrap_or_else(|| panic!("no checker: {history:?}"));
    assert_ne!(checker["reason"], "no_contract", "{history:?}");
    assert_eq!(checker["state"], "observed_pass", "{checker:?}");
    let seen = contracts.seen.lock().unwrap();
    assert_eq!(seen.len(), 2, "asked once before the code and once more at finish");
    assert!(seen[1].contains("<planned_files>main.py</planned_files>"), "the second ask names the delivered program: {}", seen[1]);
    // job-time 2026-11-02: the contract has its own output cap, not the acceptance spec's.
    assert_eq!(*contracts.steps.lock().unwrap(), vec!["contract".to_string(), "contract".to_string()]);
}

#[test]
fn a_static_html_contract_targets_the_page_even_in_a_python_workspace() {
    let root = std::env::temp_dir().join(crate::journal::new_job_id());
    std::fs::create_dir_all(&root).unwrap();
    let root = Temp(root.canonicalize().unwrap());
    let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
    let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
    let cancel = Flag::default();
    let model = Model { arc: Mutex::new(vec![]), parts: Mutex::new(vec![]) };
    let cli = json!({"kind":"cli","command":["python3","main.py"],"output":"","checks":[
        {"given":{},"sees":"compare il titolo","shows":[]}]});
    let none = json!({"kind":"none","command":[],"output":"","checks":[]});
    let contracts = Contracts { answers: Mutex::new(vec![Ok(cli), Ok(none)]), seen: Mutex::new(vec![]), steps: Mutex::new(vec![]) };
    let mut h = host(&ws, &cancel, &model);
    h.contract_generate = Some(&contracts);
    let request = json!({"request":"Crea una singola pagina HTML con un titolo.","runtime":"python","role":"development","needs_launch":false,"limit_s":3600});
    let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs { contract_first: true, ..ClassAttrs::default() }, JobsConfig::default(), request, s("fixture-model"), Value::Null);
    crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(2);
    assert_eq!(job.contract_get("static_format"), "html");
    crate::bridge::block_on(job.make_contract(&h)).unwrap();
    assert!(job.st().tl.acceptance_contract.is_null(), "a CLI contract cannot observe an HTML page");
    std::fs::write(root.0.join("titolo.html"), "<title>Titolo</title>").unwrap();
    for turn in [1, 2] {
        crate::bridge::block_on(job.run_checker(&h, turn)).unwrap();
    }
    let seen = contracts.seen.lock().unwrap();
    assert_eq!(seen.len(), 2);
    assert!(seen.iter().all(|messages| messages.contains("<delivery_target>html</delivery_target>")));
    assert!(seen[1].contains("titolo.html"));
    let verdict = job.st().tl.checker_verdict.clone();
    assert_eq!(verdict["reason"], "no_contract");
    assert!(crate::developer_checker::never_ran(&verdict));

    let valid = json!({"kind":"web","command":[],"output":"","checks":[
        {"given":{"args":[],"stdin":"","keys":"","files":[],"steps":[{"action":"click","target":"Mostra","text":""}]},"sees":"compare il titolo","shows":[]}]});
    contracts.answers.lock().unwrap().push(Ok(valid.clone()));
    let request = json!({"request":"Crea una pagina HTML in cui un clic su Mostra fa comparire il titolo.","runtime":"python","role":"development","needs_launch":false,"limit_s":3600});
    let job = Job::new(Kind { tool_loop: true, review_v2: false }, ClassAttrs { contract_first: true, ..ClassAttrs::default() }, JobsConfig::default(), request, s("fixture-model"), Value::Null);
    crate::bridge::block_on(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(2);
    drop(seen);
    crate::bridge::block_on(job.make_contract(&h)).unwrap();
    assert_eq!(job.st().tl.acceptance_contract, valid);
}

/// A background command on the real sandbox through the job's workspace: its output arrives while
/// it runs, the workspace's lock stays free for files and one command beside it, a check waits its
/// turn, stop ends it.
#[test]
fn a_background_shell_line_leaves_the_workspace_free_and_stops_on_request() {
    use crate::jobs_host::Workspace as _;
    let root = std::env::temp_dir().join(format!("earendel-background-{}-{}", std::process::id(), crate::journal::new_job_id()));
    std::fs::create_dir_all(&root).unwrap();
    let root = Temp(root.canonicalize().unwrap());
    std::fs::write(root.0.join("main.py"), "print('main')\n").unwrap();
    let config = earendel_sandbox::HostConfig { python: python(), support_dir: None };
    let ws = RustWs::open(&root.0, &config, None, earendel_sandbox::exec::Event::new()).unwrap();
    let run = ws.start_shell("echo begin; sleep 30; echo never", 60.0, None).unwrap().expect("background");
    let started = std::time::Instant::now();
    while !run.output_since(0).0.contains("begin") && started.elapsed() < std::time::Duration::from_secs(20) {
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    assert_eq!(run.output_since(0).0, "begin\n");
    assert_eq!(ws.read_file(&s("main.py")).unwrap(), s("print('main')\n"));
    let beside = crate::bridge::block_on(ws.run_shell(s("echo now"), Value::Null, json!(10), Value::Null)).unwrap();
    assert_eq!(beside["stdout"], json!("now\n"), "one command runs beside it: {beside}");
    let busy = crate::bridge::block_on(ws.run(s("python_check"), s("main.py"), Value::Null, json!(10))).unwrap();
    assert_eq!(busy["reason"], json!("workspace_busy"), "a check waits its turn: {busy}");
    run.stop();
    let asked = std::time::Instant::now();
    while run.finished().is_none() && asked.elapsed() < std::time::Duration::from_secs(10) {
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    let result = run.finished().expect("ended");
    assert_eq!((result["ok"].clone(), result["cancelled"].clone()), (json!(false), json!(true)), "{result}");
    let after = crate::bridge::block_on(ws.run_shell(s("echo again"), Value::Null, json!(10), Value::Null)).unwrap();
    assert_eq!(after["stdout"], json!("again\n"), "{after}");
}
