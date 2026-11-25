//! Port of `developer_checker`: the acceptance contract and the independent checker (0.3.1;
//! design: docs/acceptance-checks.md).
//!
//! 2026-10-28 native chat: a program was delivered as "Progetto verificato" while its output never
//! changed with its input. The word came from "no review concern", not from anything a person would
//! have seen. Here the contract (2-4 checks "given this input, a person sees this", written from the
//! request alone before any code) is run on the delivered artifact by a checker that sees neither the
//! code nor Arc's tests, with universal sanity checks (output exists, follows its input, survives a
//! small change). The delivery's first words come from that verdict ([`headline`]), never from the model.
//!
//! Semantics follow the Python module line by line; `tests/rust_port/developer_checker_diff.py` holds
//! the two hosts identical on the pure functions.

use earendel_i18n::{tr, trf};
use std::sync::OnceLock;

use pycompat::text;
use serde_json::{json, Map, Value};

use crate::developer_review_v2::Fut;
use crate::jobs_host::{JobError, Workspace, JR};
use crate::jobs_py::{self as py, dict, get, s};

pub const KINDS: [&str; 7] = ["cli", "file", "image", "window", "web", "http", "none"];
/// Requests of one http check, the methods it may send, and how long a server has to answer.
pub const MAX_REQUESTS: usize = 6;
pub const HTTP_METHODS: [&str; 5] = ["GET", "POST", "PUT", "DELETE", "PATCH"];
pub const SERVER_START_S: u64 = 15;
pub const MAX_CHECKS: usize = 4;
/// Steps of one web check (the host's browser takes at most 10) and their actions.
pub const MAX_STEPS: usize = 10;
pub const STEP_ACTIONS: [&str; 6] = ["click", "type", "press", "hold", "drag", "wait"];
/// The actions that use the page; a check made only of waits watches it.
pub const INTERACTIONS: [&str; 5] = ["click", "type", "press", "hold", "drag"];
/// How a step's named value must move between the page before it and after it.
pub const CHANGES: [&str; 5] = ["none", "increases", "decreases", "changes", "unchanged"];
/// A held key or a wait lasts at most this long (seconds); the host's browser takes the same.
pub const MAX_STEP_SECONDS: f64 = 5.0;
pub const MAX_SHOWS: usize = 6;
pub const CONTRACT_LIMIT_S: i64 = 600;
pub const JUDGE_LIMIT_S: i64 = 300;
pub const VISION_LIMIT_S: i64 = 120;
pub const VISION_MODEL: &str = "qwen3-vl:8b";
pub const RUN_LIMIT_S: i64 = 30;
pub const OBSERVE_SECONDS: i64 = 4;
pub const MAX_OBSERVED_CHARS: usize = 4000;
pub const MAX_FILE_CHARS: usize = 16 * 1024;
pub const MAX_IMAGE_BYTES: usize = 8 * 1024 * 1024;
pub const CHECK_DIR: &str = "build/checker-in";
pub const IMAGE_SUFFIXES: [&str; 8] = [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"];
/// Finish refusals the checker may cost one job (no single host gate may spend the turn budget).
pub const CHECKER_BLOCKS_PER_JOB: i64 = 2;

pub const CONTRACT_INSTRUCTION: &str = include_str!("../texts/checker_contract_instruction.txt");
pub const JUDGE_INSTRUCTION: &str = include_str!("../texts/checker_judge_instruction.txt");
pub const VISION_PROMPT: &str = "Describe what this image shows in one or two sentences (saw). Then say whether it shows this (matches): {sees}";

fn embedded(cell: &'static OnceLock<Value>, raw: &'static str) -> &'static Value {
    cell.get_or_init(|| serde_json::from_str(raw).expect("embedded schema"))
}
pub fn contract_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    embedded(&CELL, include_str!("../texts/checker_contract_schema.json"))
}
/// A static HTML deliverable can only be observed through the browser.
pub fn web_contract_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| {
        let mut schema = contract_schema().clone();
        schema["properties"]["kind"]["enum"] = json!(["web"]);
        schema["properties"]["command"]["maxItems"] = json!(0);
        schema["properties"]["checks"]["minItems"] = json!(1);
        schema
    })
}

pub fn judge_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    embedded(&CELL, include_str!("../texts/checker_judge_schema.json"))
}
pub fn vision_schema() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    embedded(&CELL, include_str!("../texts/checker_vision_schema.json"))
}

/// The delivery's reasons, written by the host (Italian, like every chat text), in priority order.
pub const REASONS: [(&str, &str); 19] = [
    ("no_contract", "non ho potuto preparare le prove per usarlo come lo useresti tu, quindi nessuno l’ha visto funzionare"),
    ("not_runnable", "non c’è niente da eseguire che io possa provare come lo useresti"),
    ("missing_command", "il comando con cui lo useresti non c’è nel progetto"),
    ("not_executed", "non sono riuscito a eseguire il programma come lo useresti"),
    ("derived_mismatch", "un valore che la prova aveva ricavato dalla richiesta non compare nel risultato: non so se sbaglia la prova o il programma"),
    ("no_expected_values", "le prove sono andate a buon fine ma nessuna aveva un valore atteso da confrontare, quindi nessuno ha verificato che i risultati siano giusti"),
    ("check_failed", "una prova dell’host non è passata e il lavoro è stato consegnato così com’è, senza rifarlo"),
    ("target_not_found", "un controllo che la prova doveva usare non c’è nella pagina: la prova, scritta prima della pagina, non si è potuta fare"),
    ("not_exercised", "la pagina è stata aperta e guardata, ma nessuno l’ha usata: nessun clic, tasto o trascinamento"),
    ("stale", "il codice è cambiato dopo l’ultima prova, quindi la versione consegnata non è stata provata"),
    ("program_failed", "il programma si è fermato o non ha risposto in una delle prove"),
    ("no_output", "in una delle prove il programma non ha mostrato niente"),
    ("input_ignored", "con dati diversi il programma ha dato esattamente lo stesso risultato, quindi sembra ignorare i dati che riceve"),
    ("not_coherent", "con un piccolo cambiamento ai dati il programma si è fermato o non ha mostrato niente"),
    ("traceback", "con un file che non esiste il programma ha mostrato un errore interno invece di un messaggio chiaro"),
    ("not_repeatable", "rilanciato sugli stessi file, il programma li ha cambiati una seconda volta"),
    ("missing_text", "in una delle prove il risultato non contiene quello che la richiesta fa aspettare"),
    ("not_matched", "in una delle prove il risultato non corrisponde a quello che la richiesta fa aspettare"),
    ("not_judged", "non ho potuto confrontare il risultato di ogni prova con quello che ti aspetti"),
];
pub const BLOCKING: [&str; 9] =
    ["missing_command", "program_failed", "no_output", "input_ignored", "not_coherent", "traceback", "not_repeatable", "missing_text", "not_matched"];

fn reason_text(code: &str) -> Option<&'static str> {
    REASONS.iter().find(|(k, _)| *k == code).map(|(_, v)| tr(v))
}
fn reason_order(code: &str) -> usize {
    REASONS.iter().position(|(k, _)| *k == code).unwrap_or(99)
}
pub fn blocking(code: &str) -> bool {
    BLOCKING.contains(&code)
}

/// A blocking verdict the model can act on: a defect observed in what it delivered. A command the
/// delivery does not have is the contract's, not the work's (tempi-lavori: «python3 main.py» for a
/// request that asked for a .md file), so it is delivered «non verificato» instead.
pub fn actionable(code: &str) -> bool {
    blocking(code) && code != "missing_command"
}

/// `contract_messages(request, runtime, files)`; files: (name, first lines) of the attachments.
pub fn contract_messages(request: &str, runtime: &str, files: &[(String, String)]) -> Value {
    let mut attached = String::new();
    if !files.is_empty() {
        let rows: Vec<String> = files.iter().map(|(name, lines)| format!("{name}:\n{lines}")).collect();
        attached = format!("\n<attached_files>\n{}\n</attached_files>", rows.join("\n"));
    }
    json!([
        {"role": "system", "content": CONTRACT_INSTRUCTION},
        {"role": "user", "content": format!("<request>\n{request}\n</request>\n<runtime>{runtime}</runtime>{attached}")},
    ])
}

/// [`contract_messages`] with the job's `<today>` line (`developer_tools::today_line`, the same one
/// every job turn gets), so inputs that depend on the date mean what the request means (live test
/// final5: «Manca 1 giorno» tested on 2025-12-26, a date already past). None leaves them as they are.
pub fn contract_messages_on(request: &str, runtime: &str, files: &[(String, String)], today: Option<&str>) -> Value {
    let mut messages = contract_messages(request, runtime, files);
    if let Some(today) = today.filter(|t| !t.is_empty()) {
        let content = format!("{}\n{today}", py::str_of(&messages[1]["content"]));
        messages[1]["content"] = s(&content);
    }
    messages
}

/// Name the delivered page (when known) and keep the build runtime out of the acceptance target.
pub fn for_web_delivery(mut messages: Value, page: Option<&str>) -> Value {
    let instruction = py::str_of(&messages[0]["content"]);
    messages[0]["content"] = s(&format!("{instruction}\nFor an HTML delivery target, use kind web and command []. Check the visible page and the interactions requested by the user in the browser. The runtime is only the workspace used to build it."));
    let mut content = format!("{}\n<delivery_target>html</delivery_target>", py::str_of(&messages[1]["content"]));
    if let Some(page) = page {
        let page = page.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
        content.push_str(&format!("\n<delivered_page>{page}</delivered_page>"));
    }
    messages[1]["content"] = s(&content);
    messages
}

/// The messages with the program files the brief plans (`<planned_files>`), when there are any.
pub fn with_planned(mut messages: Value, planned: &[String]) -> Value {
    if planned.is_empty() {
        return messages;
    }
    let content = format!("{}\n<planned_files>{}</planned_files>", py::str_of(&messages[1]["content"]), planned.join(", "));
    messages[1]["content"] = s(&content);
    messages
}

/// The programs the brief plans (one per part) that no check of `contract` runs: neither its file nor
/// its name is in a check's command or arguments. final25 B&B: two checks, both on prenotazioni.py;
/// colazioni.py and tassa.py never ran, and breakfasts counted by nights went unseen.
pub fn uncovered_parts(contract: &Value, planned: &[String]) -> Vec<String> {
    if contract.is_null() || planned.len() < 2 {
        return Vec::new();
    }
    let command = strs(get(contract, "command"));
    let words: Vec<Vec<String>> = py::list(get(contract, "checks")).iter().map(|c| {
        let mut w = command.clone();
        w.extend(strs(get(get(c, "given"), "args")));
        w.into_iter().map(|a| a.rsplit('/').next().unwrap_or(&a).to_lowercase()).collect()
    }).collect();
    planned
        .iter()
        .filter(|file| {
            let name = file.to_lowercase();
            let stem = name.rsplit_once('.').map(|(s, _)| s.to_string()).unwrap_or_else(|| name.clone());
            let flag = format!("--{stem}");
            !words.iter().any(|w| w.iter().any(|a| *a == name || *a == stem || *a == flag))
        })
        .cloned()
        .collect()
}

/// The programs a person would run among the project's files: top-level sources that are not tests,
/// as the brief's [`crate::developer_brief::planned_programs`] names them before any code.
pub fn delivered_programs(sources: &[String]) -> Vec<String> {
    let parts: Vec<Value> = sources.iter().map(|f| json!({"files": [f]})).collect();
    crate::developer_brief::planned_programs(&json!({"parts": parts}))
}

/// A command whose script the project does not have, written before the code existed (live build 6:
/// `python3 <file>.py 17`, the instruction's own placeholder, and `node script.js` for a main.js),
/// runs the program actually delivered: the only one with that suffix, else `main.<suffix>`. A
/// script the project has, or one with no delivered match, is kept as written.
pub fn resolve_command(command: &Value, sources: &[String]) -> Value {
    const SCRIPTS: [&str; 5] = [".py", ".js", ".mjs", ".cjs", ".ts"];
    let programs = delivered_programs(sources);
    let resolved: Vec<Value> = py::list(command)
        .iter()
        .map(|part| {
            let Some(text) = part.as_str() else { return (*part).clone() };
            let Some(suffix) = SCRIPTS.iter().find(|x| text.to_lowercase().ends_with(*x)) else { return (*part).clone() };
            if sources.iter().any(|s| s == text) {
                return (*part).clone();
            }
            let same: Vec<&String> = programs.iter().filter(|p| p.to_lowercase().ends_with(suffix)).collect();
            let main = format!("main{suffix}");
            match same.as_slice() {
                [only] => s(only),
                _ if sources.contains(&main) => s(&main),
                _ => (*part).clone(),
            }
        })
        .collect();
    // The command stops at the program: the script, `{program}`, or `--` (cargo run --, npm start --).
    // Arguments come only from the checks (collaudo-app, build 18: «cargo run -- test_string» with the
    // check's «ciao» ran «test_string ciao» and a correct count was judged wrong).
    let end = resolved.iter().position(|part| {
        part.as_str().is_some_and(|p| p == "--" || p == "{program}" || SCRIPTS.iter().any(|x| p.to_lowercase().ends_with(x)))
    });
    let resolved = match end {
        Some(i) => resolved[..=i].to_vec(),
        None => resolved,
    };
    Value::Array(resolved)
}

/// The contract messages asking again, with the planned programs no check ran.
pub fn with_missing(mut messages: Value, missing: &[String]) -> Value {
    let content = format!(
        "{}\n<missing_checks>No check runs {}. Write at least one check for each part of the request, so every program is run as the person would run it.</missing_checks>",
        py::str_of(&messages[1]["content"]),
        missing.join(", ")
    );
    messages[1]["content"] = s(&content);
    messages
}

/// The contract that runs more of the planned programs: the second one only when it is valid and
/// leaves fewer of them unrun.
pub fn better_contract(first: Value, second: Value, planned: &[String]) -> Value {
    if !second.is_null() && (first.is_null() || uncovered_parts(&second, planned).len() < uncovered_parts(&first, planned).len()) {
        second
    } else {
        first
    }
}

/// The reasons for which nobody saw the program work: no contract, no run, no such command.
pub const NEVER_RAN: [&str; 3] = ["no_contract", "not_executed", "missing_command"];

/// Whether the checker never managed to run the delivered program the way the person would.
pub fn never_ran(acceptance: &Value) -> bool {
    if get(acceptance, "state").as_str() == Some("observed_pass") {
        return false;
    }
    let code = get(acceptance, "reason").as_str().filter(|c| !c.is_empty()).unwrap_or("no_contract");
    NEVER_RAN.contains(&code)
}

/// Arc's account without the sentences that call the program verified or working, for a delivery
/// nobody saw run (live test 2026-10-30, b2: a validator that refused valid codes, summed up by Arc
/// as all tests passing). What it built and which tests pass stays.
pub fn without_verified_claims(summary: &str) -> String {
    const CLAIMS: [&str; 8] = ["verificat", "verified", "funziona correttamente", "funzionano correttamente", "tutto funziona",
                                "funzionante", "works correctly", "pronto all"];
    let mut kept = String::new();
    let mut sentence = String::new();
    for c in summary.chars() {
        sentence.push(c);
        if matches!(c, '.' | '!' | '\n') {
            let lowered = sentence.to_lowercase();
            if !CLAIMS.iter().any(|w| lowered.contains(w)) {
                kept.push_str(&sentence);
            }
            sentence.clear();
        }
    }
    let lowered = sentence.to_lowercase();
    if !CLAIMS.iter().any(|w| lowered.contains(w)) {
        kept.push_str(&sentence);
    }
    kept.trim().to_string()
}

/// The contract with only the `shows` texts the request itself states (spacing, quotes and case
/// aside), and how many were dropped. A text the contract model worked out on its own was wrong
/// often enough to cost whole jobs (live test final5, request 10: «file_utf8.txt,2,2» for a file
/// of three words); without it the check is judged on its sentence, `sees`.
pub fn stated_shows(contract: &Value, request: &str) -> (Value, usize) {
    if contract.is_null() {
        return (Value::Null, 0);
    }
    let said = crate::developer_acceptance::squashed(request).to_lowercase();
    let mut out = contract.clone();
    let mut dropped = 0;
    if let Some(checks) = out.get_mut("checks").and_then(Value::as_array_mut) {
        for check in checks {
            let shows: Vec<Value> = py::list(get(check, "shows")).to_vec();
            let stated = |t: &&Value| said.contains(&crate::developer_acceptance::squashed(&py::str_of(t)).to_lowercase());
            let kept: Vec<Value> = shows.iter().filter(stated).cloned().collect();
            let derived: Vec<Value> = shows.iter().filter(|t| !stated(t)).cloned().collect();
            dropped += shows.len() - kept.len();
            check["shows"] = Value::Array(kept);
            // Not in the request's words: the contract model's own reading, compared but never blocking.
            if !derived.is_empty() {
                check["derived"] = Value::Array(derived);
            }
        }
    }
    (out, dropped)
}

/// A file name, or one folder and a file in it (`foto/mare.jpg`: a program that works on a folder,
/// rc1 trial row 37).
fn safe_name(name: &str) -> bool {
    pycompat::pyre!(r"[\w][\w.-]{0,79}(/[\w][\w.-]{0,79})?").is_fullmatch(name)
}

/// The output of an interpreter that stopped on an uncaught error (Python, Node).
pub fn shows_traceback(output: &str) -> bool {
    output.contains("Traceback (most recent call last)")
        || pycompat::pyre!(r"(?m)^\s+at .+:\d+:\d+\)?$").is_search(output)
}

/// `validate_contract(value)`: the contract, cleaned, or Null when it cannot be checked.
pub fn validate_contract(value: &Value) -> Value {
    let kind = get(value, "kind").as_str().unwrap_or("");
    if !py::is_dict(value) || !KINDS.contains(&kind) {
        return Value::Null;
    }
    let command: Vec<Value> = py::list(get(value, "command")).iter().filter(|p| p.as_str().is_some_and(|t| !t.is_empty())).cloned().collect();
    let mut checks = Vec::new();
    for check in py::list(get(value, "checks")) {
        let Some(sees) = get(check, "sees").as_str().filter(|t| !text::strip(t).is_empty() && py::is_dict(check)) else { continue };
        let given = if py::is_dict(get(check, "given")) { get(check, "given").clone() } else { json!({}) };
        let files: Vec<&Value> = py::list(get(&given, "files")).iter().filter(|f| py::is_dict(f)).collect();
        if files.iter().any(|f| {
            let name = get(f, "name").as_str();
            name.is_none_or(|n| !safe_name(n) || n.contains("..")) || !get(f, "text").is_string()
        }) {
            continue;
        }
        let keys = get(&given, "keys").as_str().unwrap_or("").to_string();
        if !keys.is_empty()
            && !pycompat::pyre!(r"[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?(,[A-Za-z0-9]{1,8}@\d{1,2}(\.\d)?){0,9}").is_fullmatch(&keys)
        {
            continue;
        }
        let args: Vec<Value> = py::list(get(&given, "args")).iter().map(|a| s(&py::str_of(a))).collect();
        // A check on Arc's test file can only end in «file not found»: it tests the contract, not the
        // program (live job 2026-11-03: «aggiungi un test» became a check running the converter on
        // test_csv_to_json.py, refused as not_matched).
        if args.iter().any(|a| names_missing_test(&py::str_of(a), &files)) {
            continue;
        }
        let stdin = get(&given, "stdin").as_str().unwrap_or("").to_string();
        let files: Vec<Value> = files.iter().map(|f| json!({"name": get(f, "name"), "text": get(f, "text")})).collect();
        let steps = if kind == "web" {
            let Some(steps) = web_steps(get(&given, "steps")) else { continue };
            Some(steps)
        } else {
            None
        };
        let requests = if kind == "http" {
            let Some(requests) = http_requests(get(&given, "requests")) else { continue };
            Some(requests)
        } else {
            None
        };
        let shows: Vec<Value> = py::list(get(check, "shows"))
            .iter()
            .filter_map(|t| t.as_str().map(text::strip).filter(|t| !t.is_empty()).map(s))
            .take(MAX_SHOWS)
            .collect();
        let mut given = json!({"args": args, "stdin": stdin, "files": files, "keys": keys});
        if let Some(steps) = steps {
            given["steps"] = Value::Array(steps);
        }
        if let Some(requests) = requests {
            given["requests"] = Value::Array(requests);
        }
        checks.push(json!({"given": given, "sees": text::strip(sees), "shows": shows}));
    }
    if kind != "none" && ((command.is_empty() && kind != "window" && kind != "web") || checks.is_empty()) {
        return Value::Null;
    }
    let mut output = get(value, "output").as_str().unwrap_or("").to_string();
    if !output.is_empty() && (!safe_name(output.rsplit('/').next().unwrap_or("")) || output.contains("..") || output.starts_with('/')) {
        output.clear();
    }
    checks.truncate(MAX_CHECKS);
    json!({"kind": kind, "command": command, "output": output, "checks": checks})
}

const SOURCE_SUFFIXES: [&str; 12] = [".py", ".js", ".ts", ".rs", ".c", ".cpp", ".h", ".go", ".java", ".swift", ".rb", ".sh"];

/// A test source (`test_x.py`, `x_test.go`, `x.test.js`, `x.spec.ts`, `tests/...`) the check does not
/// give: Arc's tests run in the test check, never as the program's input.
fn names_missing_test(arg: &str, files: &[&Value]) -> bool {
    let lower = arg.to_lowercase();
    let Some(suffix) = SOURCE_SUFFIXES.iter().find(|x| lower.ends_with(*x)) else { return false };
    let name = lower.rsplit('/').next().unwrap_or(&lower);
    let stem = &name[..name.len() - suffix.len()];
    let test = stem.starts_with("test_") || stem.ends_with("_test") || stem.ends_with(".test") || stem.ends_with(".spec")
        || lower.starts_with("tests/") || lower.starts_with("test/");
    test && !files.iter().any(|f| get(f, "name").as_str() == Some(arg))
}

/// The steps of a web check as the host's browser takes them, or None when one cannot be run
/// (an unknown action, a click or typing without a target, too many).
fn web_steps(value: &Value) -> Option<Vec<Value>> {
    let list = py::list(value);
    if list.is_empty() || list.len() > MAX_STEPS {
        return None;
    }
    list.iter()
        .map(|step| {
            let action = get(step, "action").as_str().filter(|a| STEP_ACTIONS.contains(a))?;
            let target = text::strip(get(step, "target").as_str()?).to_string();
            let typed = get(step, "text").as_str().unwrap_or("").to_string();
            // A click or drag without a name acts on the page's own drawing (its canvas or SVG).
            if (action == "type" && target.is_empty()) || text::len(&target) > 120 || text::len(&typed) > 400 {
                return None;
            }
            let mut out = json!({"action": action, "target": target, "text": typed});
            if action == "hold" || action == "wait" {
                // 0 (the schema's value for other actions) or none: one second; never past the
                // host browser's limit.
                let seconds = match get(step, "seconds") {
                    Value::Null => 1.0,
                    value => value.as_f64().filter(|s| s.is_finite() && *s >= 0.0)?,
                };
                let seconds = if seconds == 0.0 { 1.0 } else { seconds.min(MAX_STEP_SECONDS) };
                out["seconds"] = json!(seconds);
            }
            let watch = text::strip(get(step, "watch").as_str().unwrap_or("")).to_string();
            let change = get(step, "change").as_str().filter(|c| CHANGES.contains(c)).unwrap_or("none");
            if change != "none" && !watch.is_empty() && text::len(&watch) <= 40 {
                out["watch"] = s(&watch);
                out["change"] = s(change);
            }
            Some(out)
        })
        .collect()
}

/// The requests of an http check (method, a path from `/`, a body), or None when one cannot be sent.
fn http_requests(value: &Value) -> Option<Vec<Value>> {
    let list = py::list(value);
    if list.is_empty() || list.len() > MAX_REQUESTS {
        return None;
    }
    list.iter()
        .map(|r| {
            let method = get(r, "method").as_str().map(str::to_uppercase).filter(|m| HTTP_METHODS.contains(&m.as_str()))?;
            let path = get(r, "path").as_str().filter(|p| p.starts_with('/') && p.len() <= 300 && !p.chars().any(|c| c.is_whitespace() || c.is_control()))?;
            let body = get(r, "body").as_str().unwrap_or("");
            (body.len() <= 4000).then(|| json!({"method": method, "path": path, "body": body}))
        })
        .collect()
}

/// One HTTP/1.1 request to 127.0.0.1:`port`: (status, body), or why it failed. Bodies sent chunked
/// are joined.
fn http_call(port: u16, method: &str, path: &str, body: &str) -> Result<(u16, String), String> {
    use std::io::{Read, Write};
    let addr = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = std::net::TcpStream::connect_timeout(&addr, std::time::Duration::from_secs(5)).map_err(|e| e.to_string())?;
    let _ = stream.set_read_timeout(Some(std::time::Duration::from_secs(10)));
    let request = format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: */*\r\n{}Content-Length: {}\r\n\r\n{body}",
                          if body.is_empty() { "" } else { "Content-Type: application/json\r\n" }, body.len());
    stream.write_all(request.as_bytes()).map_err(|e| e.to_string())?;
    let mut raw = Vec::new();
    let _ = stream.take(1 << 20).read_to_end(&mut raw);
    let text = String::from_utf8_lossy(&raw).to_string();
    let (head, rest) = text.split_once("\r\n\r\n").ok_or("no HTTP answer")?;
    let status = head.split_whitespace().nth(1).and_then(|s| s.parse().ok()).ok_or("no HTTP status")?;
    let body = if head.to_lowercase().contains("transfer-encoding: chunked") {
        let mut out = String::new();
        let mut left = rest;
        while let Some((size, after)) = left.split_once("\r\n") {
            let n = usize::from_str_radix(size.trim(), 16).unwrap_or(0);
            if n == 0 || after.len() < n {
                break;
            }
            out.push_str(&after[..n]);
            left = after[n..].trim_start_matches("\r\n");
        }
        out
    } else {
        rest.to_string()
    };
    Ok((status, body))
}

/// "clic su «Aggiungi»", "scrivo «Mario» in «Nome»", "premo Enter".
fn step_text(step: &Value) -> String {
    let (target, typed) = (py::str_of(get(step, "target")), py::str_of(get(step, "text")));
    let seconds = get(step, "seconds").as_f64().unwrap_or(1.0);
    match get(step, "action").as_str() {
        Some("click") if target.is_empty() => tr("clic sulla scena").to_string(),
        Some("click") => trf!("clic su «{}»", target),
        Some("type") => trf!("scrivo «{}» in «{}»", text::head(&typed, 40), target),
        Some("hold") => trf!("tengo premuto {} per {} s", if typed.is_empty() { "ArrowUp" } else { &typed }, seconds),
        Some("drag") if target.is_empty() => trf!("trascino sulla scena di {} pixel", if typed.is_empty() { "200,0" } else { &typed }),
        Some("drag") => trf!("trascino «{}» di {} pixel", target, if typed.is_empty() { "200,0" } else { &typed }),
        Some("wait") => trf!("aspetto {} s", seconds),
        _ => trf!("premo {}", if typed.is_empty() { "Enter" } else { &typed }),
    }
}

fn strs(v: &Value) -> Vec<String> {
    py::list(v).iter().map(py::str_of).collect()
}

/// `contract_text(contract)`: the lines the chat shows after "Ecco cosa preparo".
pub fn contract_text(contract: &Value) -> String {
    let checks = py::list(get(contract, "checks"));
    if checks.is_empty() {
        return String::new();
    }
    let mut lines = vec![tr("Lo considero riuscito se:").to_string()];
    for (index, check) in checks.iter().enumerate() {
        let given = get(check, "given");
        let args = strs(get(given, "args"));
        let mut parts = if args.is_empty() { Vec::new() } else { vec![args.join(" ")] };
        for f in py::list(get(given, "files")) {
            let name = py::str_of(get(f, "name"));
            if !args.contains(&name) {
                parts.push(name);
            }
        }
        let stdin = get(given, "stdin").as_str().unwrap_or("");
        if !stdin.is_empty() {
            let stripped = text::strip(stdin);
            let first = if stripped.is_empty() { "" } else { text::strip(stripped.split('\n').next().unwrap_or("")) };
            let more = text::len(first) > 40 || stripped.contains('\n');
            parts.push(trf!("dati «{}{}»", text::head(first, 40), if more { "…" } else { "" }));
        }
        let keys = get(given, "keys").as_str().unwrap_or("");
        if !keys.is_empty() {
            parts.push(trf!("tasti {}", keys));
        }
        let steps: Vec<String> = py::list(get(given, "steps")).iter().map(step_text).collect();
        if !steps.is_empty() {
            parts.push(steps.join(", "));
        }
        let requests: Vec<String> = py::list(get(given, "requests")).iter()
            .map(|r| format!("{} {}", py::str_of(get(r, "method")), py::str_of(get(r, "path")))).collect();
        if !requests.is_empty() {
            parts.push(requests.join(", "));
        }
        let lead = if parts.is_empty() { format!("{}. ", index + 1) } else { trf!("{}. con {}: ", index + 1, parts.join(", ")) };
        lines.push(lead + get(check, "sees").as_str().unwrap_or(""));
    }
    lines.push(tr("Se ho capito male, dimmelo qui.").into());
    lines.join("\n")
}

// Observation ------------------------------------------------------------------

/// Lines without trailing whitespace, no leading or trailing blank lines.
pub fn normalize(value: &str) -> String {
    let t = value.replace("\r\n", "\n");
    let lines: Vec<&str> = t.split('\n').map(text::rstrip).collect();
    text::strip_chars(&lines.join("\n"), "\n").to_string()
}

fn squash(t: &str) -> String {
    text::casefold(&text::split_ws(t).join(" "))
}

/// Letters and digits only, case-folded, one space between runs: what a quote says, not how it is punctuated.
fn words_only(t: &str) -> String {
    let spaced: String = t.chars().map(|c| if c.is_alphanumeric() { c } else { ' ' }).collect();
    text::casefold(&text::split_ws(&spaced).join(" "))
}

/// `shows_found(fragment, observed)`: whitespace- and case-insensitive; a number must stand alone.
pub fn shows_found(fragment: &str, observed: &str) -> bool {
    let (needle, hay) = (squash(fragment), squash(observed));
    if needle.is_empty() {
        return true;
    }
    if pycompat::pyre!(r"[-+]?[0-9]+([.,][0-9]+)?").is_fullmatch(&needle) {
        let pattern = format!(r"(?<![\w.,]){}(?![\w]|[.,][0-9])", pycompat::re::escape(&needle));
        return pycompat::re::Re::compile(&pattern, 0).is_search(&hay);
    }
    hay.contains(&needle)
}

/// A value the contract derived: as [`shows_found`], and a number also by value, decimals at the coarser
/// of the two precisions (212 is 212.00; 37.78 is 37.7778), since its arithmetic and the program's formatting differ.
fn derived_found(fragment: &str, observed: &str) -> bool {
    if shows_found(fragment, observed) {
        return true;
    }
    let number = |t: &str| -> Option<(f64, usize)> {
        let t = t.replace(',', ".");
        Some((t.parse::<f64>().ok()?, t.split_once('.').map_or(0, |(_, d)| d.len())))
    };
    let Some((want, want_digits)) = number(squash(fragment).trim()).filter(|_| pycompat::pyre!(r"[-+]?[0-9]+([.,][0-9]+)?").is_fullmatch(squash(fragment).trim())) else {
        return false;
    };
    let round = |x: f64, d: usize| (x * 10f64.powi(d as i32)).round();
    pycompat::pyre!(r"[-+]?[0-9]+(?:[.,][0-9]+)?").findall(&squash(observed)).iter().filter_map(|m| number(m.one())).any(|(seen, seen_digits)| {
        // An integer on either side is compared exactly (212 is not 211.5); decimals at the coarser precision.
        let d = want_digits.min(seen_digits);
        if d == 0 { want == seen } else { round(want, d) == round(seen, d) }
    })
}

/// Identity of a run's input (equality only; never compared across hosts).
pub fn input_key(given: &Value) -> String {
    let mut parts = json!([get(given, "args"), get(given, "stdin"), get(given, "files"), get(given, "keys"),
                           get(given, "attachment"), get(given, "attachment_text")]);
    if py::truthy(get(given, "steps")) {
        parts.as_array_mut().unwrap().push(get(given, "steps").clone());
    }
    py::sha256_hex(py::canonical(&parts).unwrap_or_default().as_bytes())
}

pub fn has_input(given: &Value) -> bool {
    ["args", "stdin", "files", "keys", "attachment", "steps"].iter().any(|k| py::truthy(get(given, k)))
}

/// `str(int(digits) + 1)` for ASCII digits of any length.
fn increment(digits: &str) -> String {
    let trimmed = digits.trim_start_matches('0');
    let mut out: Vec<u8> = if trimmed.is_empty() { b"0".to_vec() } else { trimmed.as_bytes().to_vec() };
    let mut i = out.len();
    loop {
        if i == 0 {
            out.insert(0, b'1');
            break;
        }
        i -= 1;
        if out[i] == b'9' {
            out[i] = b'0';
        } else {
            out[i] += 1;
            break;
        }
    }
    String::from_utf8(out).unwrap_or_default()
}

/// `perturbations(given, attachments)`: (how, changed given), at most two.
pub fn perturbations(given: &Value, attachments: &[(String, String)]) -> Vec<(String, Value)> {
    let stdin = get(given, "stdin").as_str().unwrap_or("");
    let files = py::list(get(given, "files"));
    let attachment = get(given, "attachment").as_str().unwrap_or("");
    let (target, source): (&str, String) = if !text::strip(stdin).is_empty() {
        ("stdin", stdin.to_string())
    } else if !files.is_empty() {
        ("file", py::str_of(get(&files[0], "text")))
    } else if let Some((_, t)) = attachments.iter().find(|(n, _)| !attachment.is_empty() && n == attachment) {
        ("attachment", t.clone())
    } else {
        return Vec::new();
    };
    if text::strip(&source).is_empty() {
        return Vec::new();
    }
    let lines: Vec<&str> = source.split('\n').collect();
    let mut made: Vec<(&str, String)> = Vec::new();
    for index in (0..lines.len()).rev() {
        if let Some(m) = pycompat::pyre!(r"[0-9]+").search(lines[index]) {
            let line = lines[index];
            let changed = format!("{}{}{}", &line[..m.start()], increment(m.as_str()), &line[m.end()..]);
            let mut copy: Vec<String> = lines.iter().map(|l| l.to_string()).collect();
            copy[index] = changed;
            made.push(("number", copy.join("\n")));
            break;
        }
    }
    let filled: Vec<usize> = lines.iter().enumerate().filter(|(_, l)| !text::strip(l).is_empty()).map(|(i, _)| i).collect();
    if filled.len() >= 2 {
        let last = *filled.last().unwrap();
        let kept: Vec<&str> = lines.iter().enumerate().filter(|(i, _)| *i != last).map(|(_, l)| *l).collect();
        made.push(("line", kept.join("\n")));
    }
    let mut out = Vec::new();
    for (how, changed) in made {
        if changed == source {
            continue;
        }
        let mut new = given.clone();
        match target {
            "stdin" => py::set(&mut new, "stdin", s(&changed)),
            "file" => {
                if let Some(Value::Array(fs)) = new.get_mut("files") {
                    py::set(&mut fs[0], "text", s(&changed));
                }
            }
            _ => py::set(&mut new, "attachment_text", s(&changed)),
        }
        out.push((how.to_string(), new));
    }
    out
}

fn observed_of(row: &Value) -> String {
    py::str_or_empty(get(row, "observed"))
}
fn ran(row: &Value) -> bool {
    py::truthy(get(row, "ran"))
}
fn index_of(row: &Value) -> usize {
    py::int(get(row, "index")).unwrap_or(0) as usize
}
fn sorted_squashed(v: &Value) -> Vec<String> {
    let mut out: Vec<String> = py::list(v).iter().map(|t| squash(&py::str_of(t))).collect();
    out.sort();
    out
}

/// `sanity(contract, observations)`: universal checks, independent of the domain.
pub fn sanity(contract: &Value, observations: &[Value]) -> Vec<(String, String)> {
    let mut found: Vec<(String, String)> = Vec::new();
    // Probes (rc1 trial rows 35 and 37): a file that does not exist, and a second run on the files
    // the first run changed. They are judged only on these two questions.
    for row in observations.iter().filter(|r| ran(r) && get(r, "origin").as_str() == Some("probe")) {
        match get(row, "how").as_str() {
            Some("missing_file") if shows_traceback(&py::str_or_empty(get(row, "text"))) => {
                found.push(("traceback".into(), tr("con un file che non esiste: errore interno del programma").into()));
            }
            Some("twice") if py::truthy(get(row, "changed_again")) => {
                found.push(("not_repeatable".into(), trf!("dopo il secondo avvio: {}", py::str_or_empty(get(row, "names")))));
            }
            _ => {}
        }
    }
    let observations: Vec<Value> = observations.iter().filter(|r| get(r, "origin").as_str() != Some("probe")).cloned().collect();
    let observations = observations.as_slice();
    for row in observations.iter().filter(|r| ran(r)) {
        let check = get(row, "origin").as_str() == Some("check");
        let what = if check { tr("una prova") } else { tr("un piccolo cambiamento ai dati") };
        if let Some(problem) = get(row, "page_problem").as_str() {
            found.push(("program_failed".into(), trf!("prova {}: {}", index_of(row) + 1, problem)));
        } else if py::truthy(get(row, "timed_out")) {
            found.push(((if check { "program_failed" } else { "not_coherent" }).into(),
                        trf!("{}: il programma non ha finito entro {} secondi", what, RUN_LIMIT_S)));
        } else if text::strip(&observed_of(row)).is_empty() {
            found.push(((if check { "no_output" } else { "not_coherent" }).into(), trf!("{}: nessun risultato", what)));
        } else if check && shows_traceback(&observed_of(row)) {
            // A crash, not a program that ignores its data (final25 B&B: both checks stopped on the same
            // ModuleNotFoundError and the delivery was refused as input_ignored).
            let last = observed_of(row).lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("").trim().to_string();
            found.push(("program_failed".into(), trf!("prova {}: il programma si è fermato con un errore: {}", index_of(row) + 1, text::head(&last, 200))));
        }
    }
    let usable: Vec<&Value> = observations
        .iter()
        .filter(|r| ran(r) && !py::truthy(get(r, "timed_out")) && !text::strip(&observed_of(r)).is_empty() && has_input(get(r, "given")))
        .collect();
    let checks = py::list(get(contract, "checks"));
    for (i, first) in usable.iter().enumerate() {
        for second in &usable[i + 1..] {
            if get(first, "origin").as_str() != Some("check") || get(second, "origin").as_str() != Some("check")
                || get(first, "key") == get(second, "key")
            {
                continue;
            }
            let (a, b) = (&checks[index_of(first)], &checks[index_of(second)]);
            let differ = squash(&py::str_of(get(a, "sees"))) != squash(&py::str_of(get(b, "sees")))
                || sorted_squashed(get(a, "shows")) != sorted_squashed(get(b, "shows"));
            if differ && observed_of(first) == observed_of(second) {
                found.push(("input_ignored".into(), trf!("le prove {} e {} hanno dati diversi e risultati attesi diversi, ma lo stesso risultato",
                                                            index_of(first) + 1, index_of(second) + 1)));
            }
        }
    }
    let keys: std::collections::BTreeSet<String> = usable.iter().map(|r| py::str_of(get(r, "key"))).collect();
    if usable.len() >= 3 {
        let mut by_output: std::collections::BTreeMap<String, std::collections::BTreeSet<String>> = Default::default();
        for row in &usable {
            by_output.entry(observed_of(row)).or_default().insert(py::str_of(get(row, "key")));
        }
        if by_output.values().any(|k| k.len() >= 3 && k.len() == keys.len()) && !found.iter().any(|(r, _)| r == "input_ignored") {
            found.push(("input_ignored".into(), trf!("{} dati diversi, sempre lo stesso risultato", keys.len())));
        }
    }
    found
}

fn text_of_row(row: &Value) -> String {
    if py::has(row, "text") { py::str_of(get(row, "text")) } else { observed_of(row) }
}

/// `verdict(contract, observations, judged, source_state)`.
pub fn verdict(contract: &Value, observations: &[Value], judged: &Map<String, Value>, source_state: &Value) -> Value {
    let checks = py::list(get(contract, "checks"));
    let mut out = dict(vec![
        ("source_state", source_state.clone()),
        ("checks", json!(checks.len())),
        ("ran", json!(observations.iter().filter(|r| ran(r)).count())),
    ]);
    let reserved = |mut out: Value, reason: &str, detail: String| {
        py::set(&mut out, "state", s("reserved"));
        py::set(&mut out, "reason", s(reason));
        py::set(&mut out, "detail", s(&detail));
        out
    };
    if contract.is_null() {
        return reserved(out, "no_contract", String::new());
    }
    if get(contract, "kind").as_str() == Some("none") {
        return reserved(out, "not_runnable", String::new());
    }
    let rows: Vec<&Value> = observations.iter().filter(|r| get(r, "origin").as_str() == Some("check")).collect();
    let missing: Vec<&&Value> = rows.iter().filter(|r| py::truthy(get(r, "missing"))).collect();
    if let Some(first) = missing.first() {
        let mut out = reserved(out, "missing_command", py::str_or_empty(get(first, "why")));
        let listed: Vec<Value> = missing.iter().take(6)
            .map(|r| json!(["missing_command", format!("prova {}: {}", index_of(r) + 1, py::str_or_empty(get(r, "command")))]))
            .collect();
        py::set(&mut out, "problems", Value::Array(listed));
        return out;
    }
    if rows.is_empty() || rows.iter().any(|r| !ran(r)) {
        let detail = rows.iter().find(|r| !ran(r)).map(|r| py::str_or_empty(get(r, "why"))).unwrap_or_default();
        return reserved(out, "not_executed", detail);
    }
    if let Some(row) = rows.iter().find(|r| py::truthy(get(r, "target_missing"))) {
        return reserved(out, "target_not_found", py::str_or_empty(get(row, "target_missing")));
    }
    let mut problems = sanity(contract, observations);
    // Problems only a model judge saw (its opinion, not an observation of the host).
    let mut judged_only: Vec<String> = Vec::new();
    if get(contract, "kind").as_str() == Some("web") {
        for row in &rows {
            problems.extend(wrong_changes(&checks[index_of(row)], row));
        }
    }
    for row in &rows {
        let check = &checks[index_of(row)];
        if py::truthy(get(row, "timed_out")) || text::strip(&observed_of(row)).is_empty() {
            continue;
        }
        let shows = strs(get(check, "shows"));
        let seen = text_of_row(row);
        if let Some(missing) = shows.iter().find(|f| !shows_found(f, &seen)) {
            problems.push(("missing_text".into(), trf!("prova {}: manca «{}»", index_of(row) + 1, missing)));
        } else if shows.is_empty() {
            match judged.get(&index_of(row).to_string()) {
                None => problems.push(("not_judged".into(), trf!("prova {}", index_of(row) + 1))),
                Some(answer) if py::truthy(get(answer, "unquoted")) => problems.push(("not_judged".into(), trf!("prova {}", index_of(row) + 1))),
                Some(answer) if !py::truthy(get(answer, "matches")) => {
                    let detail = format!("prova {}: {}", index_of(row) + 1, text::head(&py::str_or_empty(get(answer, "saw")), 200));
                    judged_only.push(detail.clone());
                    problems.push(("not_matched".into(), detail));
                }
                Some(_) => {}
            }
        }
    }
    if !problems.is_empty() {
        problems.sort_by_key(|(reason, _)| reason_order(reason));
        let (reason, detail) = problems[0].clone();
        let listed: Vec<Value> = problems.iter().take(6).map(|(r, d)| json!([r, d])).collect();
        let only_judged = problems.iter().filter(|(r, _)| blocking(r)).all(|(_, d)| judged_only.contains(d));
        let mut out = reserved(out, &reason, detail);
        py::set(&mut out, "problems", Value::Array(listed));
        if only_judged && !judged_only.is_empty() {
            py::set(&mut out, "judged", json!(true));
        }
        return out;
    }
    // A pass is a comparison: at least one check names an expected value (texts in `shows`, a watched
    // value's change). One that rests only on the judge's reading of `sees` compared nothing it could
    // know (m1 CSV, 2026-11-24: wrong totals would have gone out «verificato»).
    let compares = checks.iter().any(|c| {
        !py::list(get(c, "shows")).is_empty()
            || py::list(get(get(c, "given"), "steps")).iter().any(|step| get(step, "change").as_str().is_some_and(|ch| ch != "none"))
    });
    // With nothing the request states, values the contract derived (its own reading, possibly wrong
    // arithmetic) decide: all agreeing with the program is a comparison; one missing leaves the
    // delivery «non verificato» naming it, never sent back. With stated values they are not used.
    if !compares {
        let mut agreed = false;
        for row in &rows {
            let derived = strs(get(checks.get(index_of(row)).unwrap_or(&Value::Null), "derived"));
            if derived.is_empty() || py::truthy(get(row, "timed_out")) {
                continue;
            }
            let seen = text_of_row(row);
            match derived.iter().find(|d| !derived_found(d, &seen)) {
                Some(missing) => return reserved(out, "derived_mismatch", trf!("prova {}: atteso «{}» (calcolato dalla richiesta), non trovato", index_of(row) + 1, missing)),
                None => agreed = true,
            }
        }
        if !agreed {
            return reserved(out, "no_expected_values", String::new());
        }
    }
    // A page only opened and watched was not used as the person would (founder's rule, 2026-11-24:
    // a browser check that performed no interaction is not a verification).
    if get(contract, "kind").as_str() == Some("web") && !checks.iter().any(|c| {
        py::list(get(get(c, "given"), "steps")).iter().any(|step| get(step, "action").as_str().is_some_and(|a| INTERACTIONS.contains(&a)))
    }) {
        return reserved(out, "not_exercised", String::new());
    }
    py::set(&mut out, "state", s("observed_pass"));
    py::set(&mut out, "reason", Value::Null);
    py::set(&mut out, "detail", s(""));
    out
}

/// `judge_messages(contract, observations, indexes)`.
pub fn judge_messages(contract: &Value, observations: &[Value], indexes: &[usize]) -> JR<Value> {
    let checks = py::list(get(contract, "checks"));
    let mut items = Vec::new();
    for &i in indexes {
        let Some(row) = observations.iter().rev().find(|r| get(r, "origin").as_str() == Some("check") && index_of(r) == i) else { continue };
        items.push(dict(vec![
            ("index", json!(i)),
            ("user_gives", get(&checks[i], "given").clone()),
            ("user_expects", get(&checks[i], "sees").clone()),
            ("observed_output", s(text::head(&text_of_row(row), MAX_OBSERVED_CHARS))),
        ]));
    }
    let opts = pycompat::json::Dumps { ensure_ascii: false, indent: Some(1), ..Default::default() };
    let body = py::dumps(&json!({"checks": items}), &opts)?;
    Ok(json!([{"role": "system", "content": JUDGE_INSTRUCTION}, {"role": "user", "content": body}]))
}

/// `judged_answers(value, observations)`: a match counts only with a quote found in the output.
pub fn judged_answers(value: &Value, observations: &[Value]) -> Map<String, Value> {
    let mut out = Map::new();
    for item in py::list(get(value, "checks")) {
        let Some(index) = py::int(get(item, "index")).filter(|i| *i >= 0).map(|i| i as usize) else { continue };
        let Some(row) = observations.iter().rev().find(|r| get(r, "origin").as_str() == Some("check") && index_of(r) == index) else { continue };
        if out.contains_key(&index.to_string()) {
            continue;
        }
        let quote = py::str_or_empty(get(item, "quote"));
        let squashed = squash(&quote);
        let seen = text_of_row(row);
        let found = if text::len(text::strip(&quote)) == 1 {
            // The whole output, or what the page itself showed at the end or after one step.
            let mut alone = vec![seen.clone(), py::str_or_empty(get(row, "observed"))];
            alone.extend(py::list(get(row, "web_steps")).iter().map(|step| py::str_or_empty(get(step, "page_text"))));
            alone.iter().any(|output| {
                let output = text::strip(output);
                text::len(output) == 1 && text::casefold(output) == squashed
            })
        } else {
            // A longer quote may copy punctuation imperfectly (live job 2026-11-03).
            let words = words_only(&quote);
            (text::len(&squashed) >= 2 && squash(&seen).contains(&squashed))
                || (text::len(&words) >= 2 && format!(" {} ", words_only(&seen)).contains(&format!(" {words} ")))
        };
        let matches = py::truthy(get(item, "matches"));
        let mut answer = json!({"matches": matches && found, "saw": quote});
        if matches && !found {
            // A match the judge cannot quote says nothing about the program: not compared, not wrong.
            py::set(&mut answer, "unquoted", json!(true));
        }
        out.insert(index.to_string(), answer);
    }
    out
}

// Running ----------------------------------------------------------------------

/// `judge(messages, schema)`: a model that never saw the code.
pub trait Judge {
    fn judge<'a>(&'a self, messages: Value, schema: &'static Value) -> Fut<'a, JR<Value>>;
}
/// `vision(prompt, image)` -> {'matches', 'saw'}.
pub trait Vision {
    fn see<'a>(&'a self, prompt: String, image: Vec<u8>) -> Fut<'a, JR<Value>>;
}

fn caught(error: &JobError) -> bool {
    error.is("ValueError") || error.is("OSError") || error.is("TimeoutError")
}

fn frames_text(frames: &Value) -> String {
    for frame in py::list(frames).iter().rev() {
        let texts: Vec<String> = py::list(get(frame, "items")).iter().filter(|i| py::has(i, "text")).map(|i| py::str_of(get(i, "text"))).collect();
        if !texts.is_empty() {
            return texts.join("\n");
        }
    }
    String::new()
}

/// The contract's command with its script resolved against the delivered sources. The contract is
/// written from the request before any code, so it guesses the script's name: rc1 trial 2026-10-29,
/// `python3 rename_photos.py` for a delivered `main.py`, and every check ended on "can't open file"
/// (seven jobs since 28/10). A script the project does not have becomes `main` with the same suffix,
/// else the only top-level source with that suffix; otherwise the command stays as written.
pub fn delivered_command(contract: &Value, sources: &[String]) -> Value {
    let command = strs(get(contract, "command"));
    let interpreted = command.len() >= 2 && crate::developer_acceptance::INTERPRETERS.contains(&command[0].as_str());
    if !interpreted || sources.iter().any(|f| *f == command[1]) {
        return contract.clone();
    }
    let script = &command[1];
    let Some(suffix) = crate::developer_acceptance::SOURCE_SUFFIXES.iter().find(|x| script.to_lowercase().ends_with(*x)) else {
        return contract.clone();
    };
    let top: Vec<&String> = sources.iter().filter(|f| !f.contains('/') && f.to_lowercase().ends_with(suffix)).collect();
    let main = format!("main{suffix}");
    let chosen = if top.iter().any(|f| **f == main) {
        main
    } else if let [only] = top.as_slice() {
        (*only).clone()
    } else {
        return contract.clone();
    };
    let mut fixed = contract.clone();
    let mut words: Vec<Value> = command.iter().map(|w| s(w)).collect();
    words[1] = s(&chosen);
    py::set(&mut fixed, "command", Value::Array(words));
    fixed
}

/// Each check names its own script, and a module with no entry point runs through the program that
/// dispatches it. Live test final22, gym (progetto-d52d554bb406): the contract, written before any
/// code, had `python3 iscritti.py` and checks whose first argument named another module
/// (`presenze.py presenze.json`); Arc delivered `main.py iscritti|presenze|corsi|incasso` over modules
/// with no entry point, so every run imported a module, printed nothing and the delivery was refused
/// twice as no_output. With an interpreter and its script the command keeps the interpreter alone
/// and each check starts with its script: its own first argument when that is one of the project's
/// sources, else the command's. A Python script with no `__main__` then runs as `main.py <name>` when
/// main.py has one and names it. Unchanged when the project's files are unknown.
pub fn scripts_per_check(contract: &Value, sources: &[String], read: &dyn Fn(&str) -> Option<String>) -> Value {
    let command = strs(get(contract, "command"));
    let interpreted = command.first().is_some_and(|c| crate::developer_acceptance::INTERPRETERS.contains(&c.as_str()));
    if !interpreted || command.len() > 2 || sources.is_empty() {
        return contract.clone();
    }
    let script = command.get(1).cloned();
    let base = |w: &str| w.rsplit('/').next().unwrap_or(w).to_string();
    let is_source = |w: &str| {
        let lower = w.to_lowercase();
        sources.iter().any(|f| f == w) && crate::developer_acceptance::SOURCE_SUFFIXES.iter().any(|x| lower.ends_with(x))
    };
    let mut checks = py::list(get(contract, "checks")).to_vec();
    for check in checks.iter_mut() {
        let mut given = get(check, "given").clone();
        let mut args = strs(get(&given, "args"));
        let named = args.first().is_some_and(|a| is_source(a) || script.as_deref().is_some_and(|sc| base(a) == base(sc)));
        if let (false, Some(sc)) = (named, &script) {
            args.insert(0, sc.clone());
        }
        let args = through_main(args, sources, read);
        py::set(&mut given, "args", Value::Array(args.iter().map(|a| s(a)).collect()));
        py::set(check, "given", given);
    }
    let mut fixed = contract.clone();
    py::set(&mut fixed, "command", json!([command[0]]));
    py::set(&mut fixed, "checks", Value::Array(checks));
    fixed
}

/// `x.py ARGS` through the project's main.py when x.py has no `__main__` and main.py has one: as
/// `main.py x ARGS` when main.py names x as a word (an argparse subcommand, a dispatch table key), as
/// `main.py ARGS --x` when it has an option `--x` (final25 B&B: `--prenotazioni`), else as `main.py ARGS`.
fn through_main(args: Vec<String>, sources: &[String], read: &dyn Fn(&str) -> Option<String>) -> Vec<String> {
    const MAIN: &str = "main.py";
    let entry = |code: &str| code.contains("__name__") && code.contains("__main__");
    let Some(first) = args.first() else { return args };
    let Some(stem) = first.strip_suffix(".py") else { return args };
    if first == MAIN || first.contains('/') || stem.is_empty() || !sources.iter().any(|f| f == MAIN) {
        return args;
    }
    let (Some(code), Some(main)) = (read(first), read(MAIN)) else { return args };
    if entry(&code) || !entry(&main) {
        return args;
    }
    let stem = stem.to_string();
    let quoted = |word: &str| main.contains(&format!("\"{word}\"")) || main.contains(&format!("'{word}'"));
    let rest = args.into_iter().skip(1);
    if quoted(&stem) {
        return [MAIN.to_string(), stem].into_iter().chain(rest).collect();
    }
    let flag = format!("--{stem}");
    let mut out: Vec<String> = std::iter::once(MAIN.to_string()).chain(rest).collect();
    if quoted(&flag) {
        out.push(flag);
    }
    out
}

/// The script a check runs: the command's own (`python3 main.py`), or, for the interpreter alone,
/// the first argument (`python3` + `temp_converter.py 100 F`). None for a compiled program.
pub fn script_of(contract: &Value, given: &Value) -> Option<String> {
    let command = strs(get(contract, "command"));
    if !command.first().is_some_and(|c| crate::developer_acceptance::INTERPRETERS.contains(&c.as_str())) {
        return None;
    }
    let script = match command.get(1) {
        Some(script) => script.clone(),
        None => strs(get(given, "args")).into_iter().next()?,
    };
    let lower = script.to_lowercase();
    crate::developer_acceptance::SOURCE_SUFFIXES.iter().any(|x| lower.ends_with(x)).then_some(script)
}

/// A check that cannot run because its script is not in the project (live test 2026-10-30, b2: the
/// contract ran `python3 main.py cf …`, Arc wrote three separate tools, every run ended on "can't open
/// file" and was read as a program that ignores its input). None when the script is there, or the
/// project's files are unknown.
fn missing_script(contract: &Value, given: &Value, sources: &[String]) -> Option<Value> {
    let script = script_of(contract, given)?;
    if sources.is_empty() || sources.iter().any(|f| *f == script) {
        return None;
    }
    let mut command = strs(get(contract, "command"));
    command.extend(strs(get(given, "args")));
    let top: Vec<&str> = sources.iter().filter(|f| !f.contains('/') && !f.starts_with('.')).map(String::as_str).take(12).collect();
    Some(dict(vec![
        ("given", given.clone()),
        ("key", s(&input_key(given))),
        ("ran", json!(false)),
        ("timed_out", json!(false)),
        ("observed", s("")),
        ("missing", s(&script)),
        ("command", s(&command.join(" "))),
        ("why", s(&trf!("manca {}; nel progetto ci sono: {}", script, top.join(", ")))),
    ]))
}

pub fn source_paths(workspace: &dyn Workspace) -> Vec<String> {
    match workspace.list_files() {
        Ok(rows) => py::list(&rows).iter().filter_map(|r| get(r, "path").as_str().map(str::to_string)).collect(),
        Err(_) => Vec::new(),
    }
}

fn argv_for(contract: &Value, args: &[String]) -> JR<Vec<Value>> {
    let command = if py::truthy(get(contract, "command")) { get(contract, "command").clone() } else { json!(["{program}"]) };
    let spec = json!({"command": command, "examples": []});
    let args = Value::Array(args.iter().map(|a| s(a)).collect());
    crate::developer_acceptance::program_argv(&spec, &args).map_err(JobError::from)
}

fn row_with(base: &Value, pairs: Vec<(&str, Value)>) -> Value {
    let mut row = base.clone();
    for (k, v) in pairs {
        py::set(&mut row, k, v);
    }
    row
}

fn read_output(workspace: &dyn Workspace, output: &str, in_folder: bool) -> Option<Vec<u8>> {
    let name = output.rsplit('/').next().unwrap_or(output);
    if in_folder {
        return workspace.read_output_bytes(&format!("{RUN_DIR}/{output}"), MAX_IMAGE_BYTES).ok().flatten()
            .or_else(|| workspace.read_output_bytes(&format!("{RUN_DIR}/{name}"), MAX_IMAGE_BYTES).ok().flatten());
    }
    let mut paths = vec![format!("build/{name}")];
    let second = if output.starts_with("build/") { output.to_string() } else { format!("build/{output}") };
    if !paths.contains(&second) {
        paths.push(second);
    }
    for path in paths {
        if let Ok(Some(data)) = workspace.read_output_bytes(&path, MAX_IMAGE_BYTES) {
            return Some(data);
        }
    }
    None
}

async fn run_one(workspace: &dyn Workspace, contract: &Value, given: &Value, attachments: &[(String, Vec<u8>)], cancel: &Value) -> JR<Value> {
    let mut args = strs(get(given, "args"));
    let stdin = py::str_or_empty(get(given, "stdin"));
    let mut written: Vec<String> = Vec::new();
    let base = dict(vec![("given", given.clone()), ("key", s(&input_key(given))), ("ran", json!(false)),
                         ("timed_out", json!(false)), ("observed", s(""))]);
    // A program that writes a named output file runs in a folder of its own under build/, with a
    // copy of its sources and its inputs, as a person runs it in theirs (live test final5, request
    // 10: run from the project folder, where only build/ is writable, it could not write riepilogo.csv).
    // The file the command names (`-o`/`--output`) counts like the contract's: live test final13,
    // the expected heading was in the HTML written with -o, nothing on stdout.
    let output = output_of_in(contract, given, &source_paths(workspace));
    let copied = if runs_in_folder(contract, &output) { copy_sources(workspace) } else { None };
    let here = if copied.is_some() { RUN_DIR } else { CHECK_DIR };
    let result = async {
        for item in py::list(get(given, "files")) {
            let name = py::str_of(get(item, "name"));
            workspace.write_output(&format!("{here}/{name}"), &py::bytes_value(py::str_of(get(item, "text")).as_bytes()))?;
            written.push(name);
        }
        let attachment = get(given, "attachment").as_str().unwrap_or("").to_string();
        for (name, data) in attachments {
            if args.contains(name) || *name == attachment {
                let payload = match get(given, "attachment_text").as_str() {
                    Some(t) => t.as_bytes().to_vec(),
                    None => data.clone(),
                };
                workspace.write_output(&format!("{here}/{name}"), &py::bytes_value(&payload))?;
                written.push(name.clone());
                if !args.contains(name) {
                    args.push(name.clone());
                }
            }
        }
        let args = if copied.is_some() { args.clone() } else { in_check_dir(&args, &written) };
        if !output.is_empty() {
            let folder = if copied.is_some() { RUN_DIR } else { "build" };
            let _ = workspace.remove_output(&format!("{folder}/{}", output.rsplit('/').next().unwrap_or(&output)));
        }
        if get(contract, "kind").as_str() == Some("window") {
            let result = workspace.observe_app(json!(OBSERVE_SECONDS), get(given, "keys").clone(), cancel.clone(), s(""), s("")).await?;
            if !py::truthy(get(&result, "frames")) {
                let why = if py::truthy(get(&result, "reason")) { get(&result, "reason").clone() } else { s("no_frames") };
                return Ok(row_with(&base, vec![("why", why)]));
            }
            let t = normalize(&frames_text(get(&result, "frames")));
            return Ok(row_with(&base, vec![("ran", json!(true)), ("observed", s(&t)), ("text", s(&t))]));
        }
        if get(contract, "kind").as_str() == Some("http") {
            return Ok(run_server(workspace, contract, given, &args, &base));
        }
        if get(contract, "kind").as_str() == Some("web") {
            let request = contract["delivery_request"].as_str().unwrap_or("");
            let Some(path) = crate::static_delivery::entry("html", &source_paths(workspace), request) else {
                return Ok(row_with(&base, vec![("why", s("ambiguous_static_file"))]));
            };
            let result = workspace.check_web(s(&path), get(given, "steps").clone(), cancel.clone()).await?;
            let result = crate::static_delivery::internet_as_requested(request, result);
            let reason = py::str_or_empty(get(&result, "reason"));
            if !["", "step_failed", "page_errors", "load_failed", "timeout"].contains(&reason.as_str()) && !reason.starts_with("http_") {
                return Ok(row_with(&base, vec![("why", s(&reason))]));
            }
            let t = normalize(&py::str_or_empty(get(&result, "text")));
            let trace = web_trace(given, &result, &t);
            let mut row = row_with(&base, vec![("ran", json!(true)), ("observed", s(&t)), ("text", s(&trace)),
                                               ("web_steps", get(&result, "steps").clone()), ("text_before", get(&result, "text_before").clone())]);
            // A control the contract named, written before the page existed, that the page does not
            // have: the check could not be done, which is not the page's defect (live spinning top).
            // A control the request itself names stays the page's defect.
            // As a whole word or phrase of the request, never inside another word or number.
            let asked = |target: &str| {
                let (target, request) = (target.trim().to_lowercase(), request.to_lowercase());
                !target.is_empty() && request.match_indices(&target).any(|(i, m)| {
                    let before = request[..i].chars().next_back();
                    let after = request[i + m.len()..].chars().next();
                    !before.is_some_and(char::is_alphanumeric) && !after.is_some_and(char::is_alphanumeric)
                })
            };
            let missing_target = reason == "step_failed" && py::list(get(&result, "steps")).iter()
                .any(|step| !py::truthy(get(step, "ok")) && matches!(get(step, "error").as_str(), Some("not_found" | "ambiguous"))
                    && !asked(&py::str_or_empty(get(step, "target"))));
            if missing_target {
                py::set(&mut row, "target_missing", s(&page_problem(&reason, &result)));
            } else if !reason.is_empty() {
                py::set(&mut row, "page_problem", s(&page_problem(&reason, &result)));
            }
            return Ok(row);
        }
        let argv = argv_for(contract, &args)?;
        let stdin_value = if stdin.is_empty() { Value::Null } else { py::bytes_value(stdin.as_bytes()) };
        let result = if copied.is_some() {
            workspace.run_command_in(Value::Array(argv.clone()), Some(cancel.clone()), json!(RUN_LIMIT_S), Some(stdin_value), RUN_DIR.to_string()).await?
        } else {
            workspace.run_command(Value::Array(argv.clone()), Some(cancel.clone()), json!(RUN_LIMIT_S), Some(stdin_value)).await?
        };
        if get(&result, "exit_code").is_null() && !py::truthy(get(&result, "timed_out")) {
            let why = if py::truthy(get(&result, "reason")) { get(&result, "reason").clone() } else { s("not_run") };
            return Ok(row_with(&base, vec![("why", why), ("argv", Value::Array(argv))]));
        }
        let mut printed = normalize(&py::str_or_empty(get(&result, "stdout")));
        if printed.is_empty() {
            printed = normalize(&py::str_or_empty(get(&result, "stderr")));
        }
        let row = row_with(&base, vec![
            ("ran", json!(true)),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("argv", Value::Array(argv)),
            ("observed", s(&printed)),
            ("text", s(&printed)),
        ]);
        let kind = get(contract, "kind").as_str().unwrap_or("");
        // The text files the program wrote in its folder besides the named one are read too, so an
        // expected text found only there is not missing.
        let others = match &copied {
            Some(sources) => written_texts(workspace, sources, &written, &output, cancel).await,
            None => String::new(),
        };
        let row = if others.is_empty() { row } else { row_with(&row, vec![("text", s(&format!("{printed}\n{others}")))]) };
        // The file the request names is what the person reads, whatever the program also prints.
        if matches!(kind, "file" | "image" | "cli") && !output.is_empty() {
            let Some(data) = read_output(workspace, &output, copied.is_some()) else {
                if kind == "cli" {
                    return Ok(row);
                }
                return Ok(row_with(&row, vec![("observed", s("")), ("text", s(&printed)), ("why", s("output_missing"))]));
            };
            let lower = output.to_lowercase();
            if kind == "image" || IMAGE_SUFFIXES.iter().any(|x| lower.ends_with(x)) {
                return Ok(row_with(&row, vec![("observed", s(&format!("image:{}", py::sha256_hex(&data)))),
                                             ("image", py::bytes_value(&data)), ("text", s(&printed))]));
            }
            let content = normalize(&String::from_utf8_lossy(&data));
            let content = text::head(&content, MAX_FILE_CHARS).to_string();
            let shown = [content.as_str(), printed.as_str(), others.as_str()].iter().filter(|t| !t.is_empty()).cloned().collect::<Vec<_>>().join("\n");
            return Ok(row_with(&row, vec![("observed", s(&content)), ("text", s(&shown))]));
        }
        Ok(row)
    }
    .await;
    match &copied {
        Some(sources) => clean_run_dir(workspace, sources, cancel).await,
        None => clean_check_dir(workspace, &written, cancel).await,
    }
    result
}

/// An http check (collaudo-app, build 8: a Node server was checked as a page and never started):
/// the delivered server starts in the sandbox with `PORT` set to a loopback port leased for it and
/// `HOST` 127.0.0.1, gets [`SERVER_START_S`] to answer, receives the check's requests, and is always
/// stopped. What it answered (status and body per request) is the check's output.
fn run_server(workspace: &dyn Workspace, contract: &Value, given: &Value, args: &[String], base: &Value) -> Value {
    let Ok(argv) = argv_for(contract, args) else { return row_with(base, vec![("why", s("no_command"))]) };
    let quoted: Vec<String> = argv.iter().map(|a| shell_quote(&py::str_of(a))).collect();
    let line = format!("PORT=\"${{EARENDEL_TEST_PORTS%%,*}}\" HOST=127.0.0.1 exec {}", quoted.join(" "));
    let run = match workspace.start_shell(&line, (SERVER_START_S + 60) as f64, None) {
        Ok(Some(run)) => run,
        _ => return row_with(base, vec![("why", s("server_unavailable"))]),
    };
    // Stopped, and waited for (bounded): the next check starts its own server on a free port.
    let stop = |row: Value| {
        run.stop();
        let asked = std::time::Instant::now();
        while run.finished().is_none() && asked.elapsed().as_secs() < 5 {
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        row
    };
    let Some(port) = run.ports().first().copied() else { return stop(row_with(base, vec![("why", s("no_port"))])) };
    let started = std::time::Instant::now();
    loop {
        if std::net::TcpStream::connect_timeout(&std::net::SocketAddr::from(([127, 0, 0, 1], port)), std::time::Duration::from_millis(300)).is_ok() {
            break;
        }
        if let Some(ended) = run.finished() {
            let said = [py::str_or_empty(get(&ended, "stderr")), py::str_or_empty(get(&ended, "stdout"))].join("\n");
            let said = normalize(&said);
            return stop(row_with(base, vec![("ran", json!(true)), ("exit_code", get(&ended, "exit_code").clone()), ("observed", s(&said)), ("text", s(&said)),
                                             ("page_problem", s(&trf!("il server si è fermato prima di rispondere: {}", text::head(&said, 200))))]));
        }
        if started.elapsed().as_secs() >= SERVER_START_S {
            let (printed, _, _) = run.output_since(0);
            return stop(row_with(base, vec![("ran", json!(true)), ("observed", s("")), ("text", s(&normalize(&printed))),
                                             ("page_problem", s(&trf!("il server non ha risposto sulla porta {} entro {} s (legge PORT?)", port, SERVER_START_S)))]));
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
    }
    let mut lines = Vec::new();
    for r in py::list(get(given, "requests")) {
        let (method, path, body) = (py::str_of(get(r, "method")), py::str_of(get(r, "path")), py::str_or_empty(get(r, "body")));
        // A connection the server closed without answering is tried once more (it may still be starting).
        let answer = http_call(port, &method, &path, &body).or_else(|_| {
            std::thread::sleep(std::time::Duration::from_millis(300));
            http_call(port, &method, &path, &body)
        });
        lines.push(match answer {
            Ok((status, answer)) => format!("{method} {path} → {status} {}", text::head(answer.trim(), 1500)),
            Err(why) => trf!("{} {} → nessuna risposta ({})", method, path, why),
        });
    }
    let observed = normalize(&lines.join("\n"));
    stop(row_with(base, vec![("ran", json!(true)), ("exit_code", json!(0)), ("observed", s(&observed)), ("text", s(&observed))]))
}

fn shell_quote(text: &str) -> String {
    if !text.is_empty() && text.chars().all(|c| c.is_ascii_alphanumeric() || "/._-=:,+@%".contains(c)) {
        text.to_string()
    } else {
        format!("'{}'", text.replace('\'', "'\\''"))
    }
}

/// Arguments that name a file the check wrote, or its folder, point into [`CHECK_DIR`].
fn in_check_dir(args: &[String], written: &[String]) -> Vec<String> {
    args.iter()
        .map(|a| {
            let folder = written.iter().any(|w| w.strip_prefix(a.as_str()).is_some_and(|rest| rest.starts_with('/')));
            if written.contains(a) || folder { format!("{CHECK_DIR}/{a}") } else { a.clone() }
        })
        .collect()
}

const LISTING: &str = "import json, os\nr = 'build/checker-in'\nprint(json.dumps(sorted(os.path.relpath(os.path.join(d, f), r) for d, _, fs in os.walk(r) for f in fs)))";

/// Where a program that writes a named output file runs (see [`run_one`]).
pub const RUN_DIR: &str = "build/checker-run";

/// The file the program writes: the contract's `output`, else the one the check's arguments name
/// after `-o`, `--output` or `--output=`, else the last argument naming a file the check does not give.
fn output_of(contract: &Value, given: &Value) -> String {
    output_of_in(contract, given, &[])
}

/// [`output_of`], where a file the project already has (`sources`) is an input, never the output
/// (collaudo-app, build 12: «main.py spese.csv» took the delivered spese.csv for the output, ran in
/// build/checker-run and removed the copied data before the run).
fn output_of_in(contract: &Value, given: &Value, sources: &[String]) -> String {
    let named = py::str_or_empty(get(contract, "output"));
    if !named.is_empty() {
        return named;
    }
    let args = strs(get(given, "args"));
    for (i, a) in args.iter().enumerate() {
        if let Some(v) = a.strip_prefix("--output=") {
            return v.to_string();
        }
        if (a == "-o" || a == "--output") && i + 1 < args.len() {
            return args[i + 1].clone();
        }
    }
    // A file name no check gives, as a plain argument (`main.py in.csv out.csv`): the file the program
    // writes. Live test final27c: the new CSV went there, stdout stayed empty for every input, and
    // different data looked like the same result (input_ignored).
    let mut inputs: Vec<String> = py::list(get(given, "files")).iter().map(|f| py::str_of(get(f, "name"))).collect();
    inputs.extend(get(given, "attachment").as_str().map(str::to_string));
    inputs.extend(sources.iter().cloned());
    args.iter()
        .rev()
        .find(|a| {
            let lower = a.to_lowercase();
            pycompat::pyre!(r"[\w][\w-]*(\.[\w-]+)*\.[A-Za-z][A-Za-z0-9]{0,5}").is_fullmatch(a)
                && !crate::developer_acceptance::SOURCE_SUFFIXES.iter().any(|x| lower.ends_with(x))
                && !inputs.iter().any(|g| g == *a || g.starts_with(&format!("{a}/")))
        })
        .cloned()
        .unwrap_or_default()
}

/// A check whose program writes a named file ([`output_of`]), or any script an interpreter runs: each
/// in a fresh folder with a copy of the sources, as a person runs it in theirs. collaudo-app, build 20:
/// a to-do list's checks shared the tasks.json earlier runs left (ids began at 3), and a default
/// data path under build/ worked only because the host's build/ existed.
fn runs_in_folder(contract: &Value, output: &str) -> bool {
    const INTERPRETERS: [&str; 7] = ["python3", "python", "node", "ruby", "perl", "bash", "sh"];
    matches!(get(contract, "kind").as_str(), Some("cli" | "file" | "image"))
        && (!output.is_empty() || get(contract, "command")[0].as_str().is_some_and(|p| INTERPRETERS.contains(&p)))
}

/// Text files the program wrote in [`RUN_DIR`] other than its sources, its inputs and `output`.
async fn written_texts(workspace: &dyn Workspace, sources: &[String], inputs: &[String], output: &str, cancel: &Value) -> String {
    let listing = LISTING.replace("build/checker-in", RUN_DIR);
    let listed = workspace.run_command(json!(["python3", "-c", listing]), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await.ok()
        .filter(|r| get(r, "exit_code") == &json!(0))
        .and_then(|r| serde_json::from_str::<Vec<String>>(py::str_or_empty(get(&r, "stdout")).trim()).ok())
        .unwrap_or_default();
    let output_name = output.rsplit('/').next().unwrap_or(output);
    let mut out = String::new();
    for name in listed {
        let lower = name.to_lowercase();
        let is_text = [".txt", ".html", ".htm", ".md", ".csv", ".json", ".xml", ".log"].iter().any(|x| lower.ends_with(x));
        if !is_text || sources.contains(&name) || inputs.contains(&name) || name == output || name == output_name {
            continue;
        }
        if let Ok(Some(data)) = workspace.read_output_bytes(&format!("{RUN_DIR}/{name}"), MAX_IMAGE_BYTES) {
            out.push_str(text::head(&normalize(&String::from_utf8_lossy(&data)), MAX_FILE_CHARS));
            out.push('\n');
        }
    }
    out.trim_end().to_string()
}

/// The project's sources copied into [`RUN_DIR`]; None when there is nothing to copy.
fn copy_sources(workspace: &dyn Workspace) -> Option<Vec<String>> {
    let mut copied = Vec::new();
    for path in source_paths(workspace) {
        if path.starts_with("build/") || path.split('/').any(|p| p.starts_with('.')) {
            continue;
        }
        let Ok(text) = workspace.read_file(&s(&path)) else { continue };
        if workspace.write_output(&format!("{RUN_DIR}/{path}"), &py::bytes_value(py::str_of(&text).as_bytes())).is_ok() {
            copied.push(path);
        }
    }
    (!copied.is_empty()).then_some(copied)
}

/// Everything in [`RUN_DIR`] after a run (the sources, the inputs, what the program wrote) is removed.
async fn clean_run_dir(workspace: &dyn Workspace, sources: &[String], cancel: &Value) {
    let listing = LISTING.replace("build/checker-in", RUN_DIR);
    let listed = workspace.run_command(json!(["python3", "-c", listing]), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await.ok()
        .filter(|r| get(r, "exit_code") == &json!(0))
        .and_then(|r| serde_json::from_str::<Vec<String>>(py::str_or_empty(get(&r, "stdout")).trim()).ok())
        .unwrap_or_default();
    for name in sources.iter().chain(listed.iter()) {
        let _ = workspace.remove_output(&format!("{RUN_DIR}/{name}"));
    }
}

/// The files now in [`CHECK_DIR`], relative to it; None when they cannot be listed.
async fn check_dir_names(workspace: &dyn Workspace, cancel: &Value) -> Option<Vec<String>> {
    let result = workspace.run_command(json!(["python3", "-c", LISTING]), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await.ok()?;
    if get(&result, "exit_code") != &json!(0) {
        return None;
    }
    serde_json::from_str::<Vec<String>>(py::str_or_empty(get(&result, "stdout")).trim()).ok()
}

/// What a check wrote and what its program left there (a renamed file, rc1 row 37) is removed.
async fn clean_check_dir(workspace: &dyn Workspace, written: &[String], cancel: &Value) {
    let mut names: Vec<String> = written.to_vec();
    if written.iter().any(|w| w.contains('/')) {
        names.extend(check_dir_names(workspace, cancel).await.unwrap_or_default());
    }
    for name in names {
        let _ = workspace.remove_output(&format!("{CHECK_DIR}/{name}"));
    }
}

/// The check's input file (or folder) replaced by one that does not exist: a person who mistypes
/// the name reads a clear message, not an interpreter's traceback (rc1 trial row 35).
async fn probe_missing_file(workspace: &dyn Workspace, contract: &Value, given: &Value, cancel: &Value) -> JR<Option<Value>> {
    let mut names: Vec<String> = py::list(get(given, "files")).iter().map(|f| py::str_of(get(f, "name"))).collect();
    if let Some(attachment) = get(given, "attachment").as_str().filter(|a| !a.is_empty()) {
        names.push(attachment.to_string());
    }
    let mut args = strs(get(given, "args"));
    let Some(at) = args.iter().position(|a| names.iter().any(|n| n == a || n.starts_with(&format!("{a}/")))) else { return Ok(None) };
    args[at] = format!("{CHECK_DIR}/non-esiste-{}", args[at].rsplit('/').next().unwrap_or("file"));
    let argv = argv_for(contract, &args)?;
    let result = workspace.run_command(Value::Array(argv), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await?;
    let printed = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
    let ran = !get(&result, "exit_code").is_null() || py::truthy(get(&result, "timed_out"));
    Ok(Some(dict(vec![("given", given.clone()), ("key", s("missing_file")), ("ran", json!(ran)),
                      ("timed_out", json!(py::truthy(get(&result, "timed_out")))), ("observed", s(&normalize(&printed))),
                      ("text", s(&printed))])))
}

/// A program that renames or rewrites the files of its folder, run a second time on what the first
/// run left: the names must not change again (rc1 trial row 37: "2026-07-15_2026-07-15_mare.jpg").
async fn probe_twice(workspace: &dyn Workspace, contract: &Value, given: &Value, cancel: &Value) -> JR<Option<Value>> {
    let files = py::list(get(given, "files"));
    if files.is_empty() {
        return Ok(None);
    }
    let mut written: Vec<String> = Vec::new();
    for item in files {
        let name = py::str_of(get(item, "name"));
        workspace.write_output(&format!("{CHECK_DIR}/{name}"), &py::bytes_value(py::str_of(get(item, "text")).as_bytes()))?;
        written.push(name);
    }
    let argv = argv_for(contract, &in_check_dir(&strs(get(given, "args")), &written))?;
    let mut row = None;
    let first_run = workspace.run_command(Value::Array(argv.clone()), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await?;
    let mut sorted = written.clone();
    sorted.sort();
    if get(&first_run, "exit_code") == &json!(0) {
        if let Some(first) = check_dir_names(workspace, cancel).await.filter(|names| *names != sorted) {
            let second_run = workspace.run_command(Value::Array(argv), Some(cancel.clone()), json!(RUN_LIMIT_S), None).await?;
            let second = check_dir_names(workspace, cancel).await.unwrap_or_default();
            let changed = get(&second_run, "exit_code") == &json!(0) && second != first;
            row = Some(dict(vec![("given", given.clone()), ("key", s("twice")), ("ran", json!(true)), ("timed_out", json!(false)),
                                 ("observed", s(&second.join(", "))), ("changed_again", json!(changed)), ("names", s(&second.join(", ")))]));
        }
    }
    let mut all = written.clone();
    all.extend(check_dir_names(workspace, cancel).await.unwrap_or_default());
    for name in all {
        let _ = workspace.remove_output(&format!("{CHECK_DIR}/{name}"));
    }
    Ok(row)
}

/// What a person saw on a web page, step by step: the page before any step, then after each
/// step what it showed, ending with the final page (what `shows` and the judge read).
fn web_trace(given: &Value, result: &Value, last: &str) -> String {
    let planned = py::list(get(given, "steps"));
    let done = py::list(get(result, "steps"));
    if done.is_empty() {
        return last.to_string();
    }
    let mut lines = vec![trf!("all’apertura: {}", text::head(&normalize(&py::str_or_empty(get(result, "text_before"))), 300))];
    for (i, row) in done.iter().enumerate() {
        let step = planned.get(i).cloned().unwrap_or_else(|| (*row).clone());
        lines.push(trf!("dopo «{}»: {}", step_text(&step), text::head(&normalize(&py::str_or_empty(get(row, "page_text"))), 300)));
    }
    lines.push(last.to_string());
    lines.join("\n")
}

/// The first number written after `label` in `text` (case ignored, within 40 characters; a
/// decimal comma or point), or None when the page does not show it.
fn number_after(text: &str, label: &str) -> Option<f64> {
    let lower = text.to_lowercase();
    let at = lower.find(&label.to_lowercase())? + label.to_lowercase().len();
    let rest: String = lower[at..].chars().take(40).collect();
    let start = rest.find(|c: char| c.is_ascii_digit())?;
    let negative = rest[..start].ends_with('-') || rest[..start].ends_with('−');
    let digits: String = rest[start..].chars().take_while(|c| c.is_ascii_digit() || *c == ',' || *c == '.').collect();
    let digits = digits.trim_end_matches(['.', ',']);
    // «1.250,5» and «1,250.5»: the last separator is the decimal one when two kinds appear.
    let normal = match (digits.rfind(','), digits.rfind('.')) {
        (Some(c), Some(d)) if c > d => digits.replace('.', "").replace(',', "."),
        (Some(_), Some(_)) => digits.replace(',', ""),
        (Some(_), None) => digits.replace(',', "."),
        _ => digits.to_string(),
    };
    normal.parse::<f64>().ok().map(|v| if negative { -v } else { v })
}

/// The steps of one web check whose named value moved against what the check expects, compared
/// on the page before the step and after it. A value the page does not show is left to the judge.
fn wrong_changes(check: &Value, row: &Value) -> Vec<(String, String)> {
    let planned = py::list(get(get(check, "given"), "steps"));
    let done = py::list(get(row, "web_steps"));
    let mut found = Vec::new();
    for (i, step) in planned.iter().enumerate() {
        let (watch, change) = (py::str_or_empty(get(step, "watch")), py::str_or_empty(get(step, "change")));
        if watch.is_empty() || change.is_empty() || change == "none" || i >= done.len() || !py::truthy(get(&done[i], "ok")) {
            continue;
        }
        let before = if i == 0 { py::str_or_empty(get(row, "text_before")) } else { py::str_or_empty(get(&done[i - 1], "page_text")) };
        let after = py::str_or_empty(get(&done[i], "page_text"));
        let (Some(a), Some(b)) = (number_after(&before, &watch), number_after(&after, &watch)) else { continue };
        let fits = match change.as_str() {
            "increases" => b > a,
            "decreases" => b < a,
            "changes" => b != a,
            _ => b == a,
        };
        if !fits {
            let wanted = match change.as_str() {
                "increases" => tr("salire"),
                "decreases" => tr("scendere"),
                "changes" => tr("cambiare"),
                _ => tr("restare uguale"),
            };
            found.push(("not_matched".to_string(),
                        trf!("prova {}: dopo «{}» «{}» passa da {} a {}, doveva {}", index_of(row) + 1, step_text(step), watch, a, b, wanted)));
        }
    }
    found
}

/// What went wrong on a page, in the delivery's words (the host's browser reports it in codes).
fn page_problem(reason: &str, result: &Value) -> String {
    if reason == "step_failed" {
        if let Some(step) = py::list(get(result, "steps")).iter().find(|s| !py::truthy(get(s, "ok"))) {
            let what = match get(step, "error").as_str() {
                Some("not_found") => tr("non c’è"),
                Some("ambiguous") => tr("non si distingue da altri controlli"),
                Some("disabled") => tr("è disattivato"),
                Some("covered") => tr("è coperto da un altro elemento"),
                _ => tr("non ha risposto"),
            };
            return trf!("al passo {} ({}) il controllo {}", py::str_of(get(step, "step")), step_text(step), what);
        }
    }
    if reason == "page_errors" {
        if let Some(url) = py::list(get(result, "internet")).first() {
            return trf!("la pagina prende {} da internet, ma deve funzionare senza rete", py::str_of(url));
        }
        if let Some(entry) = py::list(get(result, "console")).iter().find(|e| get(e, "kind").as_str() != Some("alert")) {
            return trf!("la pagina segnala un errore: {}", text::head(&py::str_of(get(entry, "text")), 200));
        }
        if let Some(missing) = py::list(get(result, "missing")).first() {
            return trf!("la pagina chiede un file che non c’è: {}", py::str_of(missing));
        }
    }
    match reason {
        "load_failed" | "timeout" => tr("la pagina non si è aperta").to_string(),
        other => trf!("la pagina ha risposto {}", other.trim_start_matches("http_")),
    }
}

fn tagged(origin: &str, index: usize, how: Option<&str>, row: Value) -> Value {
    let mut out = dict(vec![("origin", s(origin)), ("index", json!(index))]);
    if let Some(how) = how {
        py::set(&mut out, "how", s(how));
    }
    if let Value::Object(m) = row {
        for (k, v) in m {
            py::set(&mut out, &k, v);
        }
    }
    out
}

/// `check(workspace, contract, attachments, judge, vision, cancel_event, source_state)`.
pub async fn check(
    workspace: &dyn Workspace,
    contract: &Value,
    attachments: &[(String, Vec<u8>)],
    judge: Option<&dyn Judge>,
    vision: Option<&dyn Vision>,
    cancel: &Value,
    source_state: &Value,
) -> JR<Value> {
    let mut observations: Vec<Value> = Vec::new();
    let runnable = !contract.is_null() && get(contract, "kind").as_str() != Some("none");
    let sources = if runnable { source_paths(workspace) } else { Vec::new() };
    let read = |path: &str| workspace.read_file(&s(path)).ok().map(|v| py::str_of(&v));
    let resolved = if runnable { scripts_per_check(&delivered_command(contract, &sources), &sources, &read) } else { contract.clone() };
    let contract = &resolved;
    if runnable {
        for (index, check) in py::list(get(contract, "checks")).iter().enumerate() {
            let mut given = get(check, "given").clone();
            let args = strs(get(&given, "args"));
            if let Some((name, _)) = attachments.iter().find(|(n, _)| args.contains(n)) {
                py::set(&mut given, "attachment", s(name));
            }
            if let Some(missing) = missing_script(contract, &given, &sources) {
                observations.push(tagged("check", index, None, missing));
                continue;
            }
            let row = run_one(workspace, contract, &given, attachments, cancel).await?;
            observations.push(tagged("check", index, None, row));
        }
        if !matches!(get(contract, "kind").as_str(), Some("window") | Some("web")) {
            let texts: Vec<(String, String)> = attachments
                .iter()
                .filter_map(|(n, d)| String::from_utf8(d.clone()).ok().map(|t| (n.clone(), t)))
                .collect();
            let first = observations.iter().find(|r| ran(r) && has_input(get(r, "given"))).cloned();
            if let Some(row) = first {
                for (how, given) in perturbations(get(&row, "given"), &texts) {
                    let changed = run_one(workspace, contract, &given, attachments, cancel).await?;
                    observations.push(tagged("perturbation", index_of(&row), Some(&how), changed));
                }
            }
            let checked: Vec<(usize, Value)> = observations
                .iter()
                .filter(|r| get(r, "origin").as_str() == Some("check") && ran(r))
                .map(|r| (index_of(r), get(r, "given").clone()))
                .collect();
            if let Some((index, given)) = checked.first() {
                if let Some(probe) = probe_missing_file(workspace, contract, given, cancel).await? {
                    observations.push(tagged("probe", *index, Some("missing_file"), probe));
                }
            }
            if let Some((index, given)) = checked.iter().find(|(_, g)| !py::list(get(g, "files")).is_empty()) {
                if let Some(probe) = probe_twice(workspace, contract, given, cancel).await? {
                    observations.push(tagged("probe", *index, Some("twice"), probe));
                }
            }
        }
    }
    let mut judged = Map::new();
    if runnable {
        let checks = py::list(get(contract, "checks"));
        let rows: Vec<&Value> = observations
            .iter()
            .filter(|r| get(r, "origin").as_str() == Some("check") && ran(r)
                && py::list(get(&checks[index_of(r)], "shows")).is_empty() && !text::strip(&observed_of(r)).is_empty())
            .collect();
        let texts: Vec<usize> = rows.iter().filter(|r| !py::has(r, "image")).map(|r| index_of(r)).collect();
        if !texts.is_empty() {
            if let Some(judge) = judge {
                let messages = judge_messages(contract, &observations, &texts)?;
                match judge.judge(messages, judge_schema()).await {
                    Ok(value) => judged.extend(judged_answers(&value, &observations)),
                    Err(error) if caught(&error) => {}
                    Err(error) => return Err(error),
                }
            }
        }
        for row in rows.iter().filter(|r| py::has(r, "image")) {
            let Some(vision) = vision else { continue };
            let sees = py::str_of(get(&checks[index_of(row)], "sees"));
            let image = py::bytes_of(get(row, "image")).unwrap_or_default();
            match vision.see(VISION_PROMPT.replace("{sees}", &sees), image).await {
                Ok(answer) => {
                    judged.insert(index_of(row).to_string(), json!({"matches": py::truthy(get(&answer, "matches")),
                                                                    "saw": text::head(&py::str_or_empty(get(&answer, "saw")), 400)}));
                }
                Err(error) if caught(&error) => {}
                Err(error) => return Err(error),
            }
        }
    }
    let mut result = verdict(contract, &observations, &judged, source_state);
    let shown: Vec<Value> = observations
        .iter()
        .take(12)
        .map(|row| {
            let mut out = Map::new();
            for key in ["origin", "index", "how", "ran", "timed_out", "exit_code", "observed", "why", "missing", "command"] {
                if py::has(row, key) {
                    let v = get(row, key);
                    out.insert(key.into(), if key == "observed" { s(text::head(&py::str_of(v), 300)) } else { v.clone() });
                }
            }
            Value::Object(out)
        })
        .collect();
    py::set(&mut result, "observed", Value::Array(shown));
    Ok(result)
}

// The host's word -------------------------------------------------------------

/// `labelled_verified(result)`: the one test for "Progetto verificato", for the chat and the bench.
pub fn labelled_verified(result: &Value) -> bool {
    py::truthy(get(result, "ok")) && !py::truthy(get(result, "review_concerns"))
        && get(get(result, "acceptance"), "state").as_str() == Some("observed_pass")
}

/// The first sentence of a delivery whose job changed no file.
pub const NO_CHANGES_HEADLINE: &str = "Nessuna modifica: non ho cambiato nessun file del progetto. Se la richiesta chiedeva di cambiare o costruire qualcosa, non è stato fatto; qui sotto c\u{2019}è solo la mia risposta.";

/// The first sentence of a delivery for a request that only ran or checked the project.
pub const RUN_ONLY_HEADLINE: &str = "Solo esecuzione, come chiedevi: non ho cambiato nessun file del progetto. Qui sotto c\u{2019}è quello che ho eseguito e visto; se propongo una correzione, non l\u{2019}ho applicata.";
pub const RUN_ONLY_CHANGED_HEADLINE: &str = "Solo esecuzione, come chiedevi, ma un comando eseguito ha cambiato file del progetto: controllali in Rivedi o annulla. Qui sotto c\u{2019}è quello che ho eseguito e visto.";

/// `reservation(acceptance)`: the host's sentence for a delivery not observed passing.
pub fn reservation(acceptance: &Value) -> String {
    let code = get(acceptance, "reason").as_str().filter(|c| !c.is_empty()).unwrap_or("no_contract");
    let reason = reason_text(code).unwrap_or_else(|| reason_text("no_contract").unwrap());
    let detail = text::strip(&py::str_or_empty(get(acceptance, "detail"))).to_string();
    if !detail.is_empty() && blocking(code) { format!("{reason} ({detail})") } else { reason.to_string() }
}

/// `headline(verification, concerns, acceptance)`: the first sentence of a delivery.
pub fn headline(verification: &str, concerns: &Value, acceptance: &Value) -> JR<String> {
    // No verdict (founder decision 2026-11-25): the first sentence says only that it is done; what ran
    // follows as facts ([`facts_text`]) before the download line.
    if get(acceptance, "state").as_str() == Some("facts") {
        return Ok(tr("Fatto.").to_string());
    }
    // The job changed no file: neither a success nor verified, and said plainly (founder's check of
    // 2076f7a7: a request to change or build something that changed nothing must not look done).
    if get(acceptance, "state").as_str() == Some("no_changes") {
        return Ok(tr(NO_CHANGES_HEADLINE).to_string());
    }
    if get(acceptance, "state").as_str() == Some("run_only") {
        return Ok(if py::truthy(get(acceptance, "changed")) { tr(RUN_ONLY_CHANGED_HEADLINE) } else { tr(RUN_ONLY_HEADLINE) }.to_string());
    }
    let passed = get(acceptance, "state").as_str() == Some("observed_pass");
    if !py::truthy(concerns) && passed {
        return Ok(trf!("Progetto verificato: {}.", verification));
    }
    // Nobody saw it run: said first and plainly, so Arc's own account below is read as such (live
    // test 2026-10-30, b2: a validator that refused valid codes went out "con riserve" on a reason
    // nobody could connect to it).
    if never_ran(acceptance) {
        let mut line = trf!(
            "Consegnato con riserve: non l\u{2019}ho visto funzionare, perché {}. Sono passati solo i controlli scelti da Arc ({}), e non bastano a dirlo verificato.",
            text::rstrip_chars(&reservation(acceptance), "."),
            verification
        );
        if let Some(concerns) = concerns.as_str().filter(|c| !c.trim().is_empty()) {
            let words = text::split_ws(&concerns.replace("Not delivered. Verified problems:", "")).join(" ");
            line.push_str(&trf!(" Inoltre la revisione del codice segnala ancora: {}.", text::rstrip_chars(text::head(&words, 600), ".")));
        }
        line.push_str(tr(" Provalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto."));
        return Ok(line);
    }
    let mut parts = Vec::new();
    if !passed {
        parts.push(reservation(acceptance));
    }
    if py::truthy(concerns) {
        let Some(concerns) = concerns.as_str() else {
            return Err(JobError::raise("AttributeError", "'object' has no attribute 'replace'"));
        };
        let words = text::split_ws(&concerns.replace("Not delivered. Verified problems:", "")).join(" ");
        parts.push(trf!("la revisione del codice segnala ancora: {}", text::head(&words, 600)));
    }
    let joined = parts.join(tr("; inoltre "));
    Ok(trf!(
        "Consegnato con riserve: {}, ma {}. Provalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto.",
        verification,
        text::rstrip_chars(&joined, ".")
    ))
}

/// One line per fact: what ran, its exit code (or yes/no), and the output excerpt when it failed or the
/// model ran it.
pub fn facts_lines(facts: &[Value]) -> Vec<String> {
    let mut lines = Vec::new();
    for fact in facts {
        let what = py::str_or_empty(get(fact, "what"));
        let ok = py::truthy(get(fact, "ok"));
        let excerpt = py::str_or_empty(get(fact, "excerpt")).replace('`', "'");
        let profile = what.split_whitespace().next().unwrap_or("");
        let target = what.split_whitespace().nth(1).unwrap_or("");
        let label = if get(fact, "by").as_str() == Some("host") {
            match profile {
                "existing_tests" => tr("i test che il progetto aveva già").to_string(),
                p if p.ends_with("_build") => tr("compila").to_string(),
                p if p.ends_with("_test") => tr("test del progetto").to_string(),
                p if p.ends_with("_check") => tr("controllo della sintassi").to_string(),
                "check_web" => trf!("pagina {}, aperta nel browser", target),
                "check_static_file" => trf!("file {}", target),
                _ => what.clone(),
            }
        } else {
            format!("`{}`", what.replace('`', "'"))
        };
        let outcome = match get(fact, "exit_code").as_i64() {
            Some(code) => trf!("uscita {}", code),
            None if ok => tr("sì").to_string(),
            None => tr("no").to_string(),
        };
        let mut line = format!("- {label}: {outcome}");
        if !excerpt.is_empty() && (!ok || get(fact, "by").as_str() == Some("model")) {
            line.push_str(&trf!(" — «{}»", text::head(&excerpt, 160)));
        }
        lines.push(line);
    }
    lines
}

/// A delivery's facts as the person reads them (founder decision 2026-11-25): what ran, its exit code
/// and a short excerpt; no verdict word. Nothing ran: said plainly.
pub fn facts_text(acceptance: &Value) -> String {
    let lines = facts_lines(py::list(get(acceptance, "facts")));
    let mut text = if lines.is_empty() {
        tr("Non l\u{2019}ho eseguito: durante il lavoro non è stato eseguito nessun comando, test o prova della pagina. Provalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto.").to_string()
    } else {
        trf!("Ecco cosa è stato eseguito e cosa è uscito:\n\n{}\n\nProvalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto.", lines.join("\n"))
    };
    let notes: Vec<String> = py::list(get(acceptance, "notes")).iter().map(|n| format!("- {}", py::str_of(n))).collect();
    if !notes.is_empty() {
        text.push_str(&trf!("\n\nDa guardare quando lo provi:\n{}", notes.join("\n")));
    }
    text
}

/// `feedback(result)`: what the actor reads when the checker refuses a finish.
pub fn feedback(result: &Value) -> Value {
    let problems = if py::truthy(get(result, "problems")) { py::list(get(result, "problems")).to_vec() } else {
        vec![json!([get(result, "reason"), get(result, "detail")])]
    };
    let lines: Vec<Value> = problems.iter().map(|p| s(&format!("{}: {}", py::str_of(&py::list(p)[0]), py::str_of(&py::list(p)[1])))).collect();
    let observed: Vec<Value> = py::list(get(result, "observed")).iter().filter(|r| get(r, "origin").as_str() == Some("check")).take(4).cloned().collect();
    dict(vec![
        ("ok", json!(false)),
        ("verified", json!(false)),
        ("stage", s("checker")),
        ("reason", get(result, "reason").clone()),
        ("problems", Value::Array(lines)),
        ("observed", Value::Array(observed)),
        ("note", s(if get(result, "reason").as_str() == Some("missing_command") {
            "An independent checker runs the program the way the user will, with the commands the user was shown (listed in problems). The program file they name is not in the project, so nothing could be run. Make those commands work as written: write that file, or an entry point with that name that runs the tools you wrote."
        } else {
            "An independent checker ran the program the way the user will, on inputs it chose from the request, and compared what it saw with what the user expects. Fix the program so its output follows its input; do not special-case these inputs. Change only what the problems name, with apply_edit on the existing file: do not rewrite the file. This is the only time the work comes back: after this finish it is delivered as it is."
        })),
    ])
}

/// Pure functions for the differential (`tests/rust_port/developer_checker_diff.py`).
pub fn bridge(function: &str, p: &Value) -> Result<Value, String> {
    let a = |k: &str| get(p, k).clone();
    let rows = |k: &str| py::list(get(p, k)).to_vec();
    let fail = |e: JobError| e.message().to_string();
    Ok(match function {
        "validate_contract" => validate_contract(&a("value")),
        "contract_text" => s(&contract_text(&a("contract"))),
        "normalize" => s(&normalize(&py::str_of(&a("text")))),
        "shows_found" => json!(shows_found(&py::str_of(&a("fragment")), &py::str_of(&a("observed")))),
        "perturbations" => {
            let texts: Vec<(String, String)> = py::plain_dict(get(p, "attachments"))
                .map(|m| m.iter().map(|(k, v)| (k.clone(), py::str_of(v))).collect())
                .unwrap_or_default();
            Value::Array(perturbations(&a("given"), &texts).into_iter().map(|(h, g)| json!([h, g])).collect())
        }
        "sanity" => Value::Array(sanity(&a("contract"), &rows("observations")).into_iter().map(|(r, d)| json!([r, d])).collect()),
        "verdict" => {
            let judged = py::plain_dict(get(p, "judged")).cloned().unwrap_or_default();
            verdict(&a("contract"), &rows("observations"), &judged, &a("source_state"))
        }
        "judged_answers" => Value::Object(judged_answers(&a("value"), &rows("observations"))),
        "labelled_verified" => json!(labelled_verified(&a("result"))),
        "headline" => s(&headline(&py::str_of(&a("verification")), &a("concerns"), &a("acceptance")).map_err(fail)?),
        "feedback" => feedback(&a("result")),
        other => return Err(format!("unknown function {other}")),
    })
}

#[cfg(test)]
mod tests {
    //! The same behaviours as tests/test_acceptance_checker.py: an artifact that ignores its input or
    //! was never executed is never labelled verified; one that meets the contract is.
    use super::*;
    use std::sync::{Arc, Mutex};

    #[test]
    fn a_guessed_script_name_runs_the_delivered_entry_point() {
        let contract = json!({"kind": "cli", "command": ["python3", "rename_photos.py"], "checks": []});
        let named = |sources: &[&str]| -> Value {
            let sources: Vec<String> = sources.iter().map(|f| f.to_string()).collect();
            get(&delivered_command(&contract, &sources), "command").clone()
        };
        assert_eq!(named(&["leggi_dati.py", "main.py", "build/in/x.py"]), json!(["python3", "main.py"]));
        assert_eq!(named(&["rinomina.py", "README.md"]), json!(["python3", "rinomina.py"]));
        assert_eq!(named(&["rename_photos.py", "main.py"]), json!(["python3", "rename_photos.py"]));
        assert_eq!(named(&["a.py", "b.py"]), json!(["python3", "rename_photos.py"]));
        assert_eq!(named(&[]), json!(["python3", "rename_photos.py"]));
        let compiled = json!({"kind": "cli", "command": ["{program}"], "checks": []});
        assert_eq!(delivered_command(&compiled, &["main.rs".into()]), compiled);
        let node = json!({"kind": "cli", "command": ["node", "tool.js", "--x"], "checks": []});
        assert_eq!(get(&delivered_command(&node, &["main.js".into()]), "command"), &json!(["node", "main.js", "--x"]));
    }

    type Program = fn(&[String], &str, &Map<String, Value>) -> Option<(String, i64)>;

    struct Fake {
        program: Program,
        files: Mutex<Map<String, Value>>,
        web: Option<fn(&Value) -> Value>,
        /// What a run does to the files (a renamer), before the program's output is read.
        mutate: Option<fn(&[String], &mut Map<String, Value>)>,
        /// A real loopback server standing for the program start_shell starts.
        server: Option<Arc<ServerRun>>,
    }

    struct ServerRun {
        lines: Mutex<Vec<String>>,
        stopped: std::sync::atomic::AtomicBool,
        port: u16,
    }

    impl crate::jobs_host::Background for ServerRun {
        fn output_since(&self, from: usize) -> (String, usize, usize) {
            (String::new(), from, 0)
        }
        fn finished(&self) -> Option<Value> {
            None
        }
        fn stop(&self) {
            self.stopped.store(true, std::sync::atomic::Ordering::SeqCst);
        }
        fn ports(&self) -> Vec<u16> {
            vec![self.port]
        }
    }

    /// A tiny HTTP server with one endpoint: GET /somma?a=X&b=Y answers {"risultato":X+Y}, 400 when
    /// a value is not a number, 404 elsewhere.
    fn somma_server() -> u16 {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            for stream in listener.incoming().flatten() {
                let mut stream = stream;
                let mut buf = [0u8; 2048];
                let n = stream.read(&mut buf).unwrap_or(0);
                let request = String::from_utf8_lossy(&buf[..n]).to_string();
                let target = request.split_whitespace().nth(1).unwrap_or("/").to_string();
                let (status, body) = match target.split_once('?') {
                    Some(("/somma", query)) => {
                        let get = |k: &str| query.split('&').find_map(|p| p.strip_prefix(&format!("{k}="))).and_then(|v| v.parse::<f64>().ok());
                        match (get("a"), get("b")) {
                            (Some(a), Some(b)) => ("200 OK", format!("{{\"risultato\":{}}}", a + b)),
                            _ => ("400 Bad Request", "{\"errore\":\"a e b devono essere numeri\"}".to_string()),
                        }
                    }
                    _ => ("404 Not Found", "{}".to_string()),
                };
                let _ = write!(stream, "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len());
            }
        });
        port
    }

    fn nope<T>(name: &str) -> JR<T> {
        Err(JobError::raise("AttributeError", format!("no {name}")))
    }

    impl Workspace for Fake {
        fn start_shell(&self, line: &str, _: f64, _: Option<Vec<u8>>) -> JR<Option<Arc<dyn crate::jobs_host::Background>>> {
            Ok(self.server.clone().map(|run| {
                run.lines.lock().unwrap().push(line.to_string());
                run as Arc<dyn crate::jobs_host::Background>
            }))
        }
        fn has(&self, _: &str) -> bool { true }
        fn root(&self) -> JR<Option<String>> { Ok(Some("/fake".into())) }
        fn list_files(&self) -> JR<Value> { nope("list_files") }
        fn read_file(&self, _: &Value) -> JR<Value> { nope("read_file") }
        fn write_file(&self, _: &Value, _: &Value) -> JR<()> { nope("write_file") }
        fn rollback_file(&self, _: &Value) -> JR<()> { nope("rollback_file") }
        fn delete_file(&self, _: &Value) -> JR<Value> { nope("delete_file") }
        fn read_output(&self, _: &Value, _: usize) -> JR<Value> { nope("read_output") }
        fn parts(&self, _: &Value) -> JR<()> { Ok(()) }
        fn lock(&self) -> JR<()> { Ok(()) }
        fn unlock(&self) -> JR<()> { Ok(()) }
        fn running(&self) -> JR<bool> { Ok(false) }
        fn prerequisites(&self) -> JR<Value> { nope("prerequisites") }
        fn commands(&self) -> JR<Value> { nope("commands") }
        fn check_identity(&self, _: &Value, _: &Value) -> JR<Value> { nope("check_identity") }
        fn run<'a>(&'a self, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("run") }) }
        fn run_command<'a>(&'a self, argv: Value, _: Option<Value>, _: Value, stdin: Option<Value>) -> Fut<'a, JR<Value>> {
            Box::pin(async move {
                let argv = strs(&argv);
                if argv.get(1).map(String::as_str) == Some("-c") && argv.get(2).map(String::as_str) == Some(LISTING) {
                    let mut names: Vec<String> = self.files.lock().unwrap().keys()
                        .filter_map(|k| k.strip_prefix(&format!("{CHECK_DIR}/")).map(str::to_string)).collect();
                    names.sort();
                    return Ok(json!({"ok": true, "exit_code": 0, "stdout": serde_json::to_string(&names).unwrap(), "stderr": ""}));
                }
                if let Some(mutate) = self.mutate {
                    mutate(&argv, &mut self.files.lock().unwrap());
                }
                let text = stdin.as_ref().and_then(py::bytes_of).map(|b| String::from_utf8_lossy(&b).to_string()).unwrap_or_default();
                let files = self.files.lock().unwrap().clone();
                Ok(match (self.program)(&argv, &text, &files) {
                    None => json!({"ok": false, "reason": "command_not_allowed", "exit_code": null, "stdout": "", "stderr": ""}),
                    Some((out, code)) => json!({"ok": code == 0, "exit_code": code, "stdout": out, "stderr": "", "timed_out": false}),
                })
            })
        }
        fn run_shell<'a>(&'a self, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("run_shell") }) }
        fn observe_app<'a>(&'a self, _: Value, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("observe_app") }) }
        fn check_web<'a>(&'a self, _: Value, steps: Value, _: Value) -> Fut<'a, JR<Value>> {
            Box::pin(async move { Ok(match self.web { Some(page) => page(&steps), None => json!({"ok": false, "reason": "web_check_unavailable"}) }) })
        }
        fn remove_output(&self, path: &str) -> JR<()> { self.files.lock().unwrap().remove(path); Ok(()) }
        fn write_output(&self, path: &str, data: &Value) -> JR<()> { self.files.lock().unwrap().insert(path.into(), data.clone()); Ok(()) }
        fn remove_stray_outputs(&self) -> JR<Value> { nope("remove_stray_outputs") }
        fn install_package(&self, _: &Value, _: &Value) -> JR<Value> { nope("install_package") }
        fn package_app(&self) -> JR<()> { nope("package_app") }
        fn export_zip(&self) -> JR<Value> { nope("export_zip") }
        fn read_memory(&self) -> JR<Value> { nope("read_memory") }
        fn write_memory(&self, _: &str) -> JR<()> { nope("write_memory") }
        fn data_inspect(&self, _: &Value) -> JR<Value> { nope("data_inspect") }
        fn discard_migration(&self, _: &Value) -> JR<()> { nope("discard_migration") }
        fn promote_migration(&self, _: &Value, _: Value) -> JR<Value> { nope("promote_migration") }
        fn recover_migration_promotion(&self, _: &Value) -> JR<Value> { nope("recover_migration_promotion") }
        fn stage_migration<'a>(&'a self, _: Value, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("stage_migration") }) }
        fn open_fresh<'a>(&'a self, _: &'a std::path::Path) -> Fut<'a, JR<Box<dyn Workspace + 'a>>> { Box::pin(async { nope("open_fresh") }) }
    }

    /// Live test on final5, request 10 (progetto-7421799cfbee, contatore_file.py): the request
    /// asks for riepilogo.csv; the contract named it, but a `cli` check compared stdout, and the
    /// program, run from the project folder where only build/ is writable, could not write it.
    const COUNTS: &str = "fammi uno script python che prende una cartella di file .txt e per ognuno conta righe e parole, \
        poi salva tutto in riepilogo.csv. alcuni file sono in latin-1 e altri in utf-8: fai studiare a parte a un aiutante \
        come leggerli tutti senza errori, poi scrivi lo script";

    type FolderProgram = fn(&[String], &str, &Map<String, Value>) -> (String, i64, Option<(String, String)>);

    /// A workspace whose runs know their working folder: the program writes its output there.
    struct FolderFake {
        sources: Vec<(&'static str, &'static str)>,
        program: FolderProgram,
        files: Mutex<Map<String, Value>>,
        runs: Mutex<Vec<String>>,
    }

    impl Workspace for FolderFake {
        fn has(&self, _: &str) -> bool { true }
        fn root(&self) -> JR<Option<String>> { Ok(Some("/fake".into())) }
        fn list_files(&self) -> JR<Value> { Ok(Value::Array(self.sources.iter().map(|(p, _)| json!({"path": p})).collect())) }
        fn read_file(&self, path: &Value) -> JR<Value> {
            self.sources.iter().find(|(p, _)| Some(*p) == path.as_str()).map(|(_, t)| s(t)).ok_or_else(|| JobError::raise("WorkspaceError", "missing"))
        }
        fn write_file(&self, _: &Value, _: &Value) -> JR<()> { nope("write_file") }
        fn rollback_file(&self, _: &Value) -> JR<()> { nope("rollback_file") }
        fn delete_file(&self, _: &Value) -> JR<Value> { nope("delete_file") }
        fn read_output(&self, _: &Value, _: usize) -> JR<Value> { nope("read_output") }
        fn read_output_bytes(&self, path: &str, _: usize) -> JR<Option<Vec<u8>>> {
            Ok(self.files.lock().unwrap().get(path).and_then(py::bytes_of))
        }
        fn parts(&self, _: &Value) -> JR<()> { Ok(()) }
        fn lock(&self) -> JR<()> { Ok(()) }
        fn unlock(&self) -> JR<()> { Ok(()) }
        fn running(&self) -> JR<bool> { Ok(false) }
        fn prerequisites(&self) -> JR<Value> { nope("prerequisites") }
        fn commands(&self) -> JR<Value> { nope("commands") }
        fn check_identity(&self, _: &Value, _: &Value) -> JR<Value> { nope("check_identity") }
        fn run<'a>(&'a self, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("run") }) }
        fn run_command<'a>(&'a self, argv: Value, cancel: Option<Value>, timeout: Value, stdin: Option<Value>) -> Fut<'a, JR<Value>> {
            self.run_command_in(argv, cancel, timeout, stdin, String::new())
        }
        fn run_command_in<'a>(&'a self, argv: Value, _: Option<Value>, _: Value, stdin: Option<Value>, cwd: String) -> Fut<'a, JR<Value>> {
            Box::pin(async move {
                let argv = strs(&argv);
                if argv.get(1).map(String::as_str) == Some("-c") {
                    let mut names: Vec<String> = self.files.lock().unwrap().keys().filter_map(|k| k.strip_prefix("build/").map(|r| r.to_string())).collect();
                    names.sort();
                    let rooted: Vec<String> = names.iter().filter_map(|n| n.split_once('/').map(|(_, rest)| rest.to_string())).collect();
                    return Ok(json!({"ok": true, "exit_code": 0, "stdout": serde_json::to_string(&rooted).unwrap(), "stderr": ""}));
                }
                self.runs.lock().unwrap().push(cwd.clone());
                let text = stdin.as_ref().and_then(py::bytes_of).map(|b| String::from_utf8_lossy(&b).to_string()).unwrap_or_default();
                // What the program sees in its working folder, relative to it.
                let here: Map<String, Value> = self.files.lock().unwrap().iter()
                    .filter_map(|(k, v)| if cwd.is_empty() { Some((k.clone(), v.clone())) } else { k.strip_prefix(&format!("{cwd}/")).map(|r| (r.to_string(), v.clone())) })
                    .collect();
                let (out, mut code, written) = (self.program)(&argv, &text, &here);
                if let Some((name, content)) = written {
                    // The sandbox lets a run write only under build/.
                    if cwd.starts_with("build/") {
                        self.files.lock().unwrap().insert(format!("{cwd}/{name}"), py::bytes_value(content.as_bytes()));
                    } else {
                        code = 1;
                    }
                }
                Ok(json!({"ok": code == 0, "exit_code": code, "stdout": out, "stderr": "", "timed_out": false}))
            })
        }
        fn run_shell<'a>(&'a self, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("run_shell") }) }
        fn observe_app<'a>(&'a self, _: Value, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("observe_app") }) }
        fn remove_output(&self, path: &str) -> JR<()> { self.files.lock().unwrap().remove(path); Ok(()) }
        fn write_output(&self, path: &str, data: &Value) -> JR<()> { self.files.lock().unwrap().insert(path.into(), data.clone()); Ok(()) }
        fn remove_stray_outputs(&self) -> JR<Value> { nope("remove_stray_outputs") }
        fn install_package(&self, _: &Value, _: &Value) -> JR<Value> { nope("install_package") }
        fn package_app(&self) -> JR<()> { nope("package_app") }
        fn export_zip(&self) -> JR<Value> { nope("export_zip") }
        fn read_memory(&self) -> JR<Value> { nope("read_memory") }
        fn write_memory(&self, _: &str) -> JR<()> { nope("write_memory") }
        fn data_inspect(&self, _: &Value) -> JR<Value> { nope("data_inspect") }
        fn discard_migration(&self, _: &Value) -> JR<()> { nope("discard_migration") }
        fn promote_migration(&self, _: &Value, _: Value) -> JR<Value> { nope("promote_migration") }
        fn recover_migration_promotion(&self, _: &Value) -> JR<Value> { nope("recover_migration_promotion") }
        fn stage_migration<'a>(&'a self, _: Value, _: Value, _: Value, _: Value, _: Value) -> Fut<'a, JR<Value>> { Box::pin(async { nope("stage_migration") }) }
        fn open_fresh<'a>(&'a self, _: &'a std::path::Path) -> Fut<'a, JR<Box<dyn Workspace + 'a>>> { Box::pin(async { nope("open_fresh") }) }
    }

    /// contatore_file.py as delivered: a summary on stdout, the counts in riepilogo.csv next to it.
    fn csv_counter(argv: &[String], _: &str, here: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        let Some(folder) = argv.get(2) else { return ("uso: contatore_file.py CARTELLA\n".into(), 1, None) };
        let mut names: Vec<&String> = here.keys().filter(|k| k.starts_with(&format!("{folder}/")) && k.ends_with(".txt")).collect();
        if names.is_empty() || !argv[1].ends_with(".py") || !here.contains_key(&argv[1]) {
            return (format!("Errore: '{folder}' non è una cartella valida.\n"), 1, None);
        }
        names.sort();
        let mut summary = format!("Elaborazione della cartella: {folder}\n");
        let mut csv = "filename,lines,words\n".to_string();
        for name in names {
            let body = String::from_utf8_lossy(&py::bytes_of(&here[name]).unwrap_or_default()).to_string();
            let (lines, words) = (body.lines().count(), body.split_whitespace().count());
            let short = name.rsplit('/').next().unwrap();
            summary += &format!("  {short}: {lines} righe, {words} parole\n");
            csv += &format!("{short},{lines},{words}\n");
        }
        (summary, 0, Some(("riepilogo.csv".into(), csv)))
    }

    fn counts_contract(shows: Value) -> Value {
        validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "output": "riepilogo.csv", "checks": [
            {"given": {"args": ["test_folder"], "stdin": "", "keys": "", "files": [
                {"name": "test_folder/file_utf8.txt", "text": "Ciao mondo\nBenvenuto"},
                {"name": "test_folder/file_latin1.txt", "text": "Café\nRésumé"}]},
             "sees": "Lo script genera un file CSV con il conteggio delle righe e delle parole per ciascun file.", "shows": shows}]}))
    }

    /// A report generator as delivered in the final13 live test: one line on stdout, the report in
    /// the HTML file the command names with -o.
    fn html_report(argv: &[String], _: &str, here: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        let out = argv.iter().position(|a| a == "-o").and_then(|i| argv.get(i + 1)).cloned();
        match (out, here.contains_key("books.json")) {
            (Some(name), true) => ("Report scritto.\n".into(), 0, Some((name, "<html><h2>Statistiche per Autore</h2><p>Calvino: 2</p></html>".into()))),
            _ => ("uso: report.py books.json -o FILE\n".into(), 1, None),
        }
    }

    /// The gym program as delivered on final22: main.py dispatches subcommands; the modules have no
    /// entry point, so running one directly imports it and prints nothing.
    fn gym(argv: &[String], _: &str, here: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        let (Some(script), Some(sub), Some(file)) = (argv.get(1), argv.get(2), argv.get(3)) else { return (String::new(), 0, None) };
        if script != "main.py" {
            return (String::new(), 0, None);
        }
        if !here.contains_key(file.as_str()) && !here.contains_key(&format!("{CHECK_DIR}/{}", file.rsplit('/').next().unwrap())) && !file.starts_with(CHECK_DIR) {
            return (format!("Errore: file non trovato '{file}'\n"), 1, None);
        }
        let shown = match sub.as_str() {
            "iscritti" => "Da rinnovare: Mario, Luigi",
            "presenze" => "Domenica: 2, Lunedì: 1",
            "corsi" => "Corsi pieni: Yoga, CrossFit",
            _ => return ("uso: main.py {iscritti,presenze,corsi,incasso}\n".into(), 2, None),
        };
        (format!("{shown}\n"), 0, None)
    }

    const GYM_MAIN: &str = "import argparse\nsub = p.add_subparsers()\nsub.add_parser(\"iscritti\")\nsub.add_parser(\"presenze\")\n\
        sub.add_parser(\"corsi\")\nsub.add_parser(\"incasso\")\nif __name__ == \"__main__\":\n    main()\n";

    /// Live test final22 (progetto-d52d554bb406, job 20261101T104315776Z-38c8c7d3): the contract named
    /// `python3 iscritti.py`, two checks named another module first; every run printed nothing.
    fn gym_contract() -> Value {
        let file = |name: &str, text: &str| json!([{"name": name, "text": text}]);
        validate_contract(&json!({"kind": "cli", "command": ["python3", "iscritti.py"], "output": "", "checks": [
            {"given": {"args": ["iscritti.py", "iscritti.csv", "2026-12-31"], "stdin": "", "keys": "",
                       "files": file("iscritti.csv", "nome;data_iscrizione;mesi_pagati\nMario;2025-01-15;12\n")},
             "sees": "Il programma elenca chi deve rinnovare.", "shows": ["Mario"]},
            {"given": {"args": ["presenze.py", "presenze.json"], "stdin": "", "keys": "",
                       "files": file("presenze.json", "[{\"data\": \"2026-11-01\", \"ora\": \"10:00\"}]")},
             "sees": "Il conteggio delle presenze per giorno.", "shows": ["Domenica"]},
            {"given": {"args": ["corsi.py", "corsi.csv"], "stdin": "", "keys": "",
                       "files": file("corsi.csv", "corso;posti;prenotati\nYoga;10;10\n")},
             "sees": "I corsi pieni.", "shows": ["Yoga"]}]}))
    }

    #[test]
    fn a_module_without_an_entry_point_runs_through_the_main_that_dispatches_it() {
        let module = "class Registry:\n    pass\n";
        let ws = FolderFake {
            sources: vec![("main.py", GYM_MAIN), ("iscritti.py", module), ("presenze.py", module), ("corsi.py", module), ("incasso.py", module),
                          ("tests/test_iscritti.py", "import unittest\n")],
            program: gym,
            files: Mutex::new(Map::new()),
            runs: Mutex::new(Vec::new()),
        };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &gym_contract(), &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert!(!get(&verdict, "problems").to_string().contains("no_output"), "{verdict}");
        assert_eq!(get(&verdict, "state"), &json!("observed_pass"), "{verdict}");
    }

    #[test]
    fn each_check_runs_its_own_script_and_a_script_with_an_entry_point_stays() {
        let sources: Vec<String> = ["main.py", "iscritti.py", "presenze.py", "corsi.py"].iter().map(|f| f.to_string()).collect();
        let args = |contract: &Value| -> Vec<Vec<String>> { py::list(get(contract, "checks")).iter().map(|c| strs(get(get(c, "given"), "args"))).collect() };
        let module = |p: &str| -> Option<String> { Some(if p == "main.py" { GYM_MAIN.to_string() } else { "x = 1\n".to_string() }) };
        let fixed = scripts_per_check(&gym_contract(), &sources, &module);
        assert_eq!(get(&fixed, "command"), &json!(["python3"]));
        let checker_in = |n: &str| n.to_string();
        assert_eq!(args(&fixed), vec![
            vec!["main.py", "iscritti", "iscritti.csv", "2026-12-31"].into_iter().map(checker_in).collect::<Vec<_>>(),
            vec!["main.py", "presenze", "presenze.json"].into_iter().map(checker_in).collect(),
            vec!["main.py", "corsi", "corsi.csv"].into_iter().map(checker_in).collect(),
        ]);
        // Scripts that run on their own are left as the contract has them.
        let scripts = |_: &str| -> Option<String> { Some("if __name__ == \"__main__\":\n    main()\n".to_string()) };
        assert_eq!(args(&scripts_per_check(&gym_contract(), &sources, &scripts))[1], vec!["presenze.py".to_string(), "presenze.json".into()]);
        // A check that does not name a script gets the command's; unknown files change nothing.
        let plain = validate_contract(&json!({"kind": "cli", "command": ["python3", "report.py"], "checks": [
            {"given": {"args": ["books.json"], "stdin": "", "keys": "", "files": []}, "sees": "x", "shows": ["x"]}]}));
        assert_eq!(args(&scripts_per_check(&plain, &["report.py".into()], &scripts))[0], vec!["report.py".to_string(), "books.json".into()]);
        assert_eq!(scripts_per_check(&plain, &[], &scripts), plain);
    }

    /// final25 B&B (progetto-1191e32f6a51): the contract ran `python3 prenotazioni.py FILE`; the
    /// delivered main.py takes the file and an option per module (`--prenotazioni`), the modules have no
    /// entry point, and two deliveries were refused as no_output.
    #[test]
    fn a_module_runs_through_main_with_its_option_or_with_main_alone() {
        let sources: Vec<String> = ["main.py", "prenotazioni.py", "colazioni.py"].iter().map(|f| f.to_string()).collect();
        let contract = validate_contract(&json!({"kind": "cli", "command": ["python3", "prenotazioni.py"], "checks": [
            {"given": {"args": ["prenotazioni.py", "in.csv"], "stdin": "", "keys": "", "files": []}, "sees": "x", "shows": []}]}));
        let args = |main: &'static str| -> Vec<String> {
            let read = move |p: &str| -> Option<String> { Some(if p == "main.py" { main.to_string() } else { "def load():\n    pass\n".to_string() }) };
            strs(get(get(&py::list(get(&scripts_per_check(&contract, &sources, &read), "checks"))[0], "given"), "args"))
        };
        let flags = "p.add_argument(\"--prenotazioni\", action=\"store_true\")\nif __name__ == \"__main__\":\n    main()\n";
        assert_eq!(args(flags), vec!["main.py", "in.csv", "--prenotazioni"]);
        let plain = "import sys\nif __name__ == \"__main__\":\n    main(sys.argv[1])\n";
        assert_eq!(args(plain), vec!["main.py", "in.csv"], "main.py alone runs every module");
    }

    /// final25 B&B: both checks stopped on the same ModuleNotFoundError and the delivery was refused
    /// as input_ignored, so Arc changed its logic instead of its import. A crash is program_failed,
    /// with the error line.
    #[test]
    fn a_check_that_crashes_is_a_failed_program_not_ignored_input() {
        let contract = validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["a.csv"], "stdin": "", "keys": "", "files": []}, "sees": "sovrapposizione", "shows": []},
            {"given": {"args": ["b.csv"], "stdin": "", "keys": "", "files": []}, "sees": "nessuna", "shows": []}]}));
        let crash = "Traceback (most recent call last):\n  File \"prenotazioni.py\", line 16, in <module>\n    from leggi_dati import load_table\nModuleNotFoundError: No module named 'leggi_dati'";
        let row = |i: usize, file: &str| json!({"origin": "check", "index": i, "ran": true, "timed_out": false, "exit_code": 1,
                                                "given": {"args": [file]}, "observed": crash, "text": crash});
        let found = sanity(&contract, &[row(0, "a.csv"), row(1, "b.csv")]);
        let first = found.iter().min_by_key(|(r, _)| reason_order(r)).unwrap();
        assert_eq!(first.0, "program_failed", "{found:?}");
        assert!(first.1.contains("ModuleNotFoundError: No module named 'leggi_dati'"), "{found:?}");
    }

    /// final25 B&B (progetto-1191e32f6a51): three parts planned, a contract with two checks, both on
    /// prenotazioni.py; colazioni.py and tassa.py never ran and the wrong breakfast count went unseen.
    /// The host names the parts without a check and asks again; the second contract is kept only when
    /// it runs more of them.
    #[test]
    fn every_part_of_the_plan_has_a_check_or_the_contract_is_asked_again() {
        let planned: Vec<String> = ["prenotazioni.py", "colazioni.py", "tassa.py"].iter().map(|f| f.to_string()).collect();
        let check = |args: &[&str]| json!({"given": {"args": args, "stdin": "", "keys": "", "files": []}, "sees": "x", "shows": []});
        let bnb = validate_contract(&json!({"kind": "cli", "command": ["python3", "prenotazioni.py"], "checks": [
            check(&["prenotazioni.py", "in.csv"]), check(&["prenotazioni.py", "no_overlap.csv"])]}));
        assert_eq!(uncovered_parts(&bnb, &planned), vec!["colazioni.py".to_string(), "tassa.py".to_string()]);
        let asked = with_missing(contract_messages("uno strumento per il B&B", "python", &[]), &uncovered_parts(&bnb, &planned));
        assert!(asked[1]["content"].as_str().unwrap().contains("<missing_checks>No check runs colazioni.py, tassa.py."), "{asked}");

        // A check per part, by file, by name (a subcommand) or by option.
        let full = validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            check(&["prenotazioni", "in.csv"]), check(&["in.csv", "--colazioni"]), check(&["tassa.py", "in.csv"])]}));
        assert!(uncovered_parts(&full, &planned).is_empty());
        assert_eq!(better_contract(bnb.clone(), full.clone(), &planned), full, "the second runs every part");
        let worse = validate_contract(&json!({"kind": "cli", "command": ["python3", "tassa.py"], "checks": [check(&["tassa.py", "in.csv"])]}));
        assert_eq!(better_contract(bnb.clone(), worse, &planned), bnb, "no better: the first stays");
        assert_eq!(better_contract(bnb.clone(), Value::Null, &planned), bnb, "the second failed: the first stays");
        assert!(uncovered_parts(&bnb, &["main.py".to_string()]).is_empty(), "one program: nothing to split");
    }

    /// The Celsius converter as delivered on final27c (progetto-b01f7c7b14ab): `main.py IN OUT`, the
    /// new CSV in OUT, nothing on stdout.
    fn fahrenheit(argv: &[String], _: &str, here: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        let (Some(input), Some(out)) = (argv.get(2), argv.get(3)) else { return ("usage: main.py input_csv output_csv\n".into(), 2, None) };
        let Some(data) = here.get(input.as_str()).and_then(py::bytes_of) else { return (format!("Errore: file non trovato: {input}\n"), 1, None) };
        let mut csv = "citta;c;f\n".to_string();
        for line in String::from_utf8_lossy(&data).lines().skip(1) {
            let (city, c) = line.split_once(';').unwrap();
            let c: f64 = c.trim().parse().unwrap();
            csv += &format!("{city};{c};{:.2}\n", c * 9.0 / 5.0 + 32.0);
        }
        (String::new(), 0, Some((out.clone(), csv)))
    }

    /// Live test final27c: a program that writes the file its last argument names, and prints nothing.
    /// The checker read only stdout, empty for every input, so different data looked like the same
    /// result. The file a positional argument names, when no check gives it, is the program's output.
    #[test]
    fn the_file_a_positional_argument_names_is_the_output_read() {
        let ws = FolderFake { sources: vec![("main.py", "print(1)\n")], program: fahrenheit, files: Mutex::new(Map::new()), runs: Mutex::new(Vec::new()) };
        let case = |text: &str, shows: &str| json!({"given": {"args": ["temperature.csv", "risultato.csv"], "stdin": "", "keys": "",
            "files": [{"name": "temperature.csv", "text": text}]}, "sees": "Il nuovo CSV ha la colonna in Fahrenheit.", "shows": [shows]});
        let contract = validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
            case("citta;c\nRoma;100\nOslo;0\n", "212.00"), case("citta;c\nYakutsk;-40\n", "-40.00")]}));
        assert_eq!(output_of(&contract, get(&py::list(get(&contract, "checks"))[0], "given")), "risultato.csv");
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &contract, &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert_eq!(get(&verdict, "state"), &json!("observed_pass"), "{verdict}");
        assert!(py::str_of(&get(&verdict, "observed")[0]["observed"]).contains("Roma;100;212.00"), "{verdict}");
    }

    #[test]
    fn an_expected_text_in_the_file_the_command_writes_with_o_is_found() {
        let ws = FolderFake { sources: vec![("report.py", "print(1)\n")], program: html_report, files: Mutex::new(Map::new()), runs: Mutex::new(Vec::new()) };
        let contract = validate_contract(&json!({"kind": "cli", "command": ["python3", "report.py"], "checks": [
            {"given": {"args": ["books.json", "-o", "report.html"], "stdin": "", "keys": "", "files": [{"name": "books.json", "text": "[{\"autore\": \"Calvino\"}]"}]},
             "sees": "Il report HTML ha la sezione Statistiche per Autore.", "shows": ["Statistiche per Autore"]}]}));
        assert_eq!(output_of(&contract, &get(&py::list(get(&contract, "checks"))[0], "given").clone()), "report.html");
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &contract, &[], None, None, &Value::Null, &s("state"))).unwrap();
        let problems = get(&verdict, "problems").to_string();
        assert!(!problems.contains("missing_text"), "{verdict}");
        assert_eq!(ws.runs.lock().unwrap().first().map(String::as_str), Some(RUN_DIR), "it ran in a folder of its own, where it may write");
        assert!(ws.files.lock().unwrap().keys().all(|k| !k.starts_with(RUN_DIR)), "the run folder is left clean");
    }

    #[test]
    fn a_named_output_file_is_read_from_where_the_program_writes_it() {
        let ws = FolderFake { sources: vec![("contatore_file.py", "print(1)\n")], program: csv_counter, files: Mutex::new(Map::new()), runs: Mutex::new(Vec::new()) };
        let contract = counts_contract(json!(["file_utf8.txt,2,3", "file_latin1.txt,2,2"]));
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &contract, &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert_eq!(get(&verdict, "state"), &json!("observed_pass"), "{verdict}");
        // The program ran in a folder of its own under build/, with its sources and inputs, and the row
        // compared is the file's, not the summary on stdout.
        // The check and its perturbation; the probes (a missing folder, a second run) read no output file.
        assert_eq!(ws.runs.lock().unwrap()[..2], [RUN_DIR, RUN_DIR], "{:?}", ws.runs.lock().unwrap());
        assert!(py::str_of(&get(&verdict, "observed")[0]["observed"]).contains("file_utf8.txt,2,3"), "{verdict}");
        assert!(ws.files.lock().unwrap().keys().all(|k| !k.starts_with(RUN_DIR)), "the run folder is left clean: {:?}", ws.files.lock().unwrap().keys());
    }

    #[test]
    fn an_expected_text_the_request_does_not_state_is_left_to_the_sentence() {
        // The contract's «file_utf8.txt,2,2» was its own arithmetic, and wrong ("Ciao mondo\nBenvenuto"
        // has 3 words): 25 of 37 minutes went into chasing it. Texts the request states stay literal.
        let (stated, dropped) = stated_shows(&counts_contract(json!(["file_utf8.txt,2,2", "riepilogo.csv"])), COUNTS);
        assert_eq!((get(&get(&stated, "checks")[0], "shows").clone(), dropped), (json!(["riepilogo.csv"]), 1));
        let days = "mi dice quanti giorni mancano a una data, tipo scadenza.py 2026-12-25\n\nRichiesta successiva dell’utente:\n\
                    se manca un giorno solo scrive “Mancano 1 giorni”: in quel caso deve scrivere “Manca 1 giorno”";
        let contract = validate_contract(&json!({"kind": "cli", "command": ["python3", "scadenza.py"], "output": "", "checks": [
            {"given": {"args": ["2026-10-31"], "stdin": "", "files": [], "keys": ""}, "sees": "un giorno", "shows": ["manca 1 GIORNO", "Mancano 0 giorni"]}]}));
        let (stated, dropped) = stated_shows(&contract, days);
        assert_eq!((get(&get(&stated, "checks")[0], "shows").clone(), dropped), (json!(["manca 1 GIORNO"]), 1));
        assert!(stated_shows(&Value::Null, days).0.is_null());
    }

    #[test]
    fn the_contract_knows_today_for_inputs_that_depend_on_the_date() {
        // On the correction the contract tested «Manca 1 giorno» on 2025-12-26, a date already past.
        let line = crate::developer_tools::today_text(2026, 10, 30, 5, 10, 17, "Europe/Rome");
        let messages = contract_messages_on("quanti giorni mancano a una data", "python", &[], Some(&line));
        assert!(py::str_of(&messages[1]["content"]).ends_with(&format!("\n{line}")), "{messages}");
        assert!(line.starts_with("<today>") && line.contains("2026-10-30"), "{line}");
        assert!(py::str_of(&messages[0]["content"]).contains("<today>"), "the instruction says how to use it");
        assert_eq!(contract_messages_on("x", "python", &[], None)[1], contract_messages("x", "python", &[])[1]);
    }

    fn sum_contract() -> Value {
        validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
            {"given": {"args": [], "stdin": "3\n4\n", "files": [], "keys": ""}, "sees": "il totale 7", "shows": ["7"]},
            {"given": {"args": [], "stdin": "10\n20\n5\n", "files": [], "keys": ""}, "sees": "il totale 35", "shows": ["35"]}]}))
    }

    fn run(program: Program, contract: &Value) -> Value {
        let ws = Fake { program, files: Mutex::new(Map::new()), web: None, mutate: None, server: None };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(check(&ws, contract, &[], None, None, &Value::Null, &s("state"))).unwrap()
    }

    fn summing(_: &[String], stdin: &str, _: &Map<String, Value>) -> Option<(String, i64)> {
        Some((format!("Totale: {}\n", stdin.split_whitespace().filter_map(|x| x.parse::<i64>().ok()).sum::<i64>()), 0))
    }
    fn constant(_: &[String], _: &str, _: &Map<String, Value>) -> Option<(String, i64)> {
        Some(("Totale: 42\n".into(), 0))
    }
    fn unrunnable(_: &[String], _: &str, _: &Map<String, Value>) -> Option<(String, i64)> {
        None
    }

    fn run_mutating(program: Program, mutate: fn(&[String], &mut Map<String, Value>), contract: &Value) -> Value {
        let ws = Fake { program, files: Mutex::new(Map::new()), web: None, mutate: Some(mutate), server: None };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, contract, &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert!(ws.files.lock().unwrap().keys().all(|k| !k.starts_with(CHECK_DIR)), "the check folder is left clean");
        verdict
    }

    fn folder_contract() -> Value {
        validate_contract(&json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
            {"given": {"args": ["foto"], "stdin": "", "files": [{"name": "foto/mare.jpg", "text": "x"}, {"name": "foto/nota.txt", "text": "y"}],
                       "keys": ""}, "sees": "la foto rinominata con la data davanti", "shows": ["2026-10-29_mare.jpg"]}]}))
    }

    /// rc1 trial row 37: "2026-07-15_2026-07-15_mare.jpg" after a second run.
    fn prefix_every_time(argv: &[String], files: &mut Map<String, Value>) {
        let Some(folder) = argv.get(2).filter(|a| a.starts_with(CHECK_DIR)) else { return };
        let names: Vec<String> = files.keys().filter(|k| k.starts_with(&format!("{folder}/")) && k.ends_with(".jpg")).cloned().collect();
        for name in names {
            let (dir, file) = name.rsplit_once('/').unwrap();
            let value = files.remove(&name).unwrap();
            files.insert(format!("{dir}/2026-10-29_{file}"), value);
        }
    }
    fn prefix_once(argv: &[String], files: &mut Map<String, Value>) {
        let Some(folder) = argv.get(2).filter(|a| a.starts_with(CHECK_DIR)) else { return };
        let names: Vec<String> = files.keys().filter(|k| k.starts_with(&format!("{folder}/")) && k.ends_with(".jpg")).cloned().collect();
        for name in names {
            let (dir, file) = name.rsplit_once('/').unwrap();
            if !pycompat::pyre!(r"^\d{4}-\d{2}-\d{2}_").is_search(file) {
                let value = files.remove(&name).unwrap();
                files.insert(format!("{dir}/2026-10-29_{file}"), value);
            }
        }
    }
    fn renamer_output(argv: &[String], _: &str, files: &Map<String, Value>) -> Option<(String, i64)> {
        let folder = argv.get(2)?;
        if !files.keys().any(|k| k.starts_with(&format!("{folder}/"))) {
            return Some(("Traceback (most recent call last):\n  File \"main.py\", line 9\nFileNotFoundError: x\n".into(), 1));
        }
        let names: Vec<&String> = files.keys().filter(|k| k.starts_with(&format!("{folder}/"))).collect();
        Some((names.iter().map(|n| n.rsplit('/').next().unwrap().to_string()).collect::<Vec<_>>().join("\n") + "\n", 0))
    }
    fn clear_message(argv: &[String], stdin: &str, files: &Map<String, Value>) -> Option<(String, i64)> {
        match renamer_output(argv, stdin, files) {
            Some((out, 1)) if out.starts_with("Traceback") => Some(("La cartella non esiste.\n".into(), 1)),
            other => other,
        }
    }

    #[test]
    fn a_program_that_renames_again_on_a_second_run_is_reserved() {
        assert!(safe_name("foto/mare.jpg") && !safe_name("a/b/c.jpg") && !safe_name("/x.jpg"));
        assert_eq!(in_check_dir(&["foto".into(), "-v".into()], &["foto/mare.jpg".into()]), vec![format!("{CHECK_DIR}/foto"), "-v".into()]);
        let verdict = run_mutating(clear_message, prefix_every_time, &folder_contract());
        assert_eq!(verdict["reason"], json!("not_repeatable"), "{verdict}");
        assert!(headline("controlli sui sorgenti e test superati", &Value::Null, &verdict).unwrap().starts_with("Consegnato con riserve"));
        let verdict = run_mutating(clear_message, prefix_once, &folder_contract());
        assert_ne!(verdict["reason"], json!("not_repeatable"), "{verdict}");
    }

    /// rc1 trial row 35: a missing file ended in a traceback.
    #[test]
    fn a_traceback_on_a_missing_file_is_reserved() {
        assert!(shows_traceback("Traceback (most recent call last):\n  File \"main.py\""));
        assert!(shows_traceback("Error: ENOENT\n    at Object.openSync (node:fs:573:3)\n"));
        assert!(!shows_traceback("Errore: il file voti.txt non esiste."));
        let verdict = run_mutating(renamer_output, prefix_once, &folder_contract());
        assert_eq!(verdict["reason"], json!("traceback"), "{verdict}");
        let verdict = run_mutating(clear_message, prefix_once, &folder_contract());
        assert_ne!(verdict["reason"], json!("traceback"), "{verdict}");
    }

    #[test]
    fn an_artifact_that_ignores_its_input_is_never_verified() {
        let verdict = run(constant, &sum_contract());
        assert_eq!(verdict["reason"], json!("input_ignored"));
        let line = headline("controlli sui sorgenti e test superati", &Value::Null, &verdict).unwrap();
        assert!(line.starts_with("Consegnato con riserve"), "{line}");
        assert!(!labelled_verified(&json!({"ok": true, "acceptance": verdict})));
    }

    #[test]
    fn an_artifact_never_executed_is_reserved() {
        let verdict = run(unrunnable, &sum_contract());
        assert_eq!((verdict["state"].clone(), verdict["reason"].clone()), (json!("reserved"), json!("not_executed")));
        assert!(headline("build e test superati", &Value::Null, &verdict).unwrap().starts_with("Consegnato con riserve"));
        assert!(headline("build e test superati", &Value::Null, &Value::Null).unwrap().starts_with("Consegnato con riserve"));
    }

    #[test]
    fn an_artifact_that_meets_the_contract_is_verified() {
        let verdict = run(summing, &sum_contract());
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
        assert!(labelled_verified(&json!({"ok": true, "acceptance": verdict})));
        assert_eq!(headline("build e test superati", &Value::Null, &verdict).unwrap(), "Progetto verificato: build e test superati.");
    }

    #[test]
    fn model_text_never_sets_the_label() {
        let claims = json!({"ok": true, "verified": true, "summary": "Progetto verificato",
                            "acceptance": {"state": "reserved", "reason": "input_ignored", "detail": "Progetto verificato"}});
        assert!(!labelled_verified(&claims));
        assert!(headline("x", &Value::Null, &claims["acceptance"]).unwrap().starts_with("Consegnato con riserve"));
    }

    #[test]
    fn numbers_stand_alone_and_perturbations_are_small() {
        assert!(shows_found("7", "Totale: 7") && !shows_found("7", "Totale: 17") && !shows_found("12", "ore 3.12"));
        let changed = perturbations(&json!({"args": [], "stdin": "a 9\nb 099\n", "files": [], "keys": ""}), &[]);
        assert_eq!(changed[0].1["stdin"], json!("a 9\nb 100\n"));
        assert_eq!(changed[1].1["stdin"], json!("a 9\n"));
    }

    // Web pages (kind "web"): the host's browser is the checker's hands.

    fn counter_contract() -> Value {
        let click = json!({"action": "click", "target": "Aggiungi", "text": ""});
        validate_contract(&json!({"kind": "web", "command": [], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [click]}, "sees": "il contatore dice 1", "shows": ["Clic: 1"]},
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [click, click]}, "sees": "il contatore dice 2", "shows": ["Clic: 2"]}]}))
    }

    fn run_web(page: fn(&Value) -> Value, contract: &Value) -> Value {
        let ws = Fake { program: unrunnable, files: Mutex::new(Map::new()), web: Some(page), mutate: None, server: None };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(check(&ws, contract, &[], None, None, &Value::Null, &s("state"))).unwrap()
    }

    fn clicks(steps: &Value) -> usize {
        py::list(steps).iter().filter(|s| s["target"] == "Aggiungi").count()
    }
    fn counter(steps: &Value) -> Value {
        json!({"ok": true, "reason": null, "text": format!("Contatore\nClic: {}", clicks(steps)), "console": [], "steps": []})
    }
    fn stuck(_: &Value) -> Value {
        json!({"ok": true, "reason": null, "text": "Contatore\nClic: 0", "console": [], "steps": []})
    }
    fn throwing(steps: &Value) -> Value {
        json!({"ok": false, "reason": "page_errors", "text": format!("Clic: {}", clicks(steps)),
               "console": [{"kind": "exception", "text": "ReferenceError: Can't find variable: add (line 3)"}], "missing": [], "steps": []})
    }
    fn missing_button(_: &Value) -> Value {
        json!({"ok": false, "reason": "step_failed", "text": "Contatore\nClic: 0", "console": [],
               "steps": [{"step": 1, "action": "click", "target": "Aggiungi", "ok": false, "error": "not_found", "detail": "Azzera"}]})
    }

    #[test]
    fn a_command_written_before_the_code_runs_the_program_delivered() {
        let sources = |names: &[&str]| names.iter().map(|n| n.to_string()).collect::<Vec<_>>();
        assert_eq!(resolve_command(&json!(["python3", "<file>.py", "17"]), &sources(&["main.py"])), json!(["python3", "main.py"]));
        assert_eq!(resolve_command(&json!(["node", "script.js", "Hello", "world"]), &sources(&["main.js", "package.json"])), json!(["node", "main.js"]));
        assert_eq!(resolve_command(&json!(["python3", "<file>.py"]), &sources(&["primi.py"])), json!(["python3", "primi.py"]));
        // Kept: the named script exists, or nothing delivered matches.
        assert_eq!(resolve_command(&json!(["python3", "conta.py"]), &sources(&["conta.py", "main.py"])), json!(["python3", "conta.py"]));
        assert_eq!(resolve_command(&json!(["python3", "x.py"]), &sources(&["a.py", "b.py"])), json!(["python3", "x.py"]));
        assert_eq!(resolve_command(&json!(["{program}", "17"]), &sources(&["src/main.rs"])), json!(["{program}"]));
        // collaudo-app, build 18: «cargo run -- test_string» with args «ciao» ran «test_string ciao». The
        // command stops at the program; the arguments come only from the checks.
        assert_eq!(resolve_command(&json!(["cargo", "run", "--", "test_string"]), &sources(&["src/main.rs", "Cargo.toml"])), json!(["cargo", "run", "--"]));
        assert_eq!(resolve_command(&json!(["python3", "main.py", "esempio.csv"]), &sources(&["main.py"])), json!(["python3", "main.py"]));
        assert_eq!(resolve_command(&json!(["npm", "start", "--", "x"]), &sources(&["main.js"])), json!(["npm", "start", "--"]));
        // Nothing to cut when the program is not recognisable.
        assert_eq!(resolve_command(&json!(["./conta"]), &sources(&["conta.c"])), json!(["./conta"]));
    }

    #[test]
    fn web_contract_needs_no_command_and_keeps_only_runnable_steps() {
        let contract = counter_contract();
        assert_eq!(contract["kind"], json!("web"));
        assert_eq!(contract["checks"][1]["given"]["steps"].as_array().unwrap().len(), 2);
        let bad = validate_contract(&json!({"kind": "web", "command": [], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [{"action": "swipe", "target": "x", "text": ""}]}, "sees": "x", "shows": []}]}));
        assert!(bad.is_null(), "{bad}");
        // Other kinds are unchanged: no steps key (the differential holds them equal to Python).
        assert!(sum_contract()["checks"][0]["given"].get("steps").is_none());
        assert!(contract_text(&contract).contains("clic su «Aggiungi»"), "{}", contract_text(&contract));
    }

    #[test]
    fn a_web_page_that_does_what_the_person_expects_is_verified() {
        let verdict = run_web(counter, &counter_contract());
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
    }

    #[test]
    fn a_web_page_that_ignores_its_clicks_is_reserved() {
        let verdict = run_web(stuck, &counter_contract());
        assert_eq!(verdict["state"], json!("reserved"));
        assert_eq!(verdict["reason"], json!("input_ignored"), "{verdict}");
    }

    #[test]
    fn a_page_error_or_a_missing_control_is_a_failed_program() {
        let verdict = run_web(throwing, &counter_contract());
        assert_eq!(verdict["reason"], json!("program_failed"), "{verdict}");
        assert!(verdict["detail"].as_str().unwrap().contains("ReferenceError"), "{verdict}");
        // A control the request names and the page lacks is the page's defect.
        let mut named = counter_contract();
        named["delivery_request"] = json!("Una pagina con un pulsante «Aggiungi» che conta i clic.");
        let verdict = run_web(missing_button, &named);
        assert_eq!(verdict["reason"], json!("program_failed"), "{verdict}");
        assert!(verdict["detail"].as_str().unwrap().contains("Aggiungi"), "{verdict}");
        // One the contract guessed (written before the page) is not: the check could not be done.
        let verdict = run_web(missing_button, &counter_contract());
        assert_eq!(verdict["reason"], json!("target_not_found"), "{verdict}");
        // A request names a control only as a whole word (collaudo-app, build 15: «1» matched «16 carte»).
        fn ambiguous_card(_: &Value) -> Value {
            json!({"ok": false, "reason": "step_failed", "text": "Mosse: 0", "console": [],
                   "steps": [{"step": 1, "action": "click", "target": "1", "ok": false, "error": "ambiguous", "detail": "1 | 10 | 11"}]})
        }
        let mut cards = counter_contract();
        cards["delivery_request"] = json!("Fammi il gioco della memoria con 16 carte in una pagina HTML.");
        assert_eq!(run_web(ambiguous_card, &cards)["reason"], json!("target_not_found"), "«1» is not named by «16 carte»");
        assert!(!blocking("target_not_found"));
    }

    // Live flight simulator, 2026-11-23 (Qwen3.6 35B coding Q4): «su» lowered the altitude and the
    // job was accepted. A step that names a value and its change is compared by the host.
    fn flight_contract() -> Value {
        let hold = |key: &str, change: &str| json!({"action": "hold", "target": "", "text": key, "seconds": 2, "watch": "Quota", "change": change});
        validate_contract(&json!({"kind": "web", "command": [], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [hold("ArrowUp", "increases")]}, "sees": "la quota sale", "shows": ["Quota"]},
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [hold("ArrowDown", "decreases")]}, "sees": "la quota scende", "shows": ["Quota"]}]}))
    }
    fn flight(steps: &Value, up: f64) -> Value {
        let key = steps[0]["text"].as_str().unwrap_or("");
        let after = if key == "ArrowUp" { 150.0 + up } else { 150.0 - up };
        json!({"ok": true, "reason": null, "text": format!("Velocità 200 km/h Quota {after} m"), "text_before": "Velocità 200 km/h Quota 150 m",
               "console": [], "frames": 120, "steps": [{"step": 1, "action": "hold", "ok": true, "page_text": format!("Velocità 200 km/h Quota {after} m")}]})
    }
    fn right_way(steps: &Value) -> Value { flight(steps, 12.0) }
    fn wrong_way(steps: &Value) -> Value { flight(steps, -13.0) }

    #[test]
    fn a_control_that_moves_its_value_the_wrong_way_does_not_pass() {
        let contract = flight_contract();
        assert_eq!(contract["checks"][0]["given"]["steps"][0]["change"], json!("increases"), "{contract}");
        let verdict = run_web(wrong_way, &contract);
        assert_eq!(verdict["state"], json!("reserved"), "{verdict}");
        assert_eq!(verdict["reason"], json!("not_matched"), "{verdict}");
        assert!(verdict["detail"].as_str().unwrap().contains("150"), "{verdict}");
        assert!(blocking("not_matched"));
        let verdict = run_web(right_way, &contract);
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
        assert!(contract_text(&contract).contains("tengo premuto ArrowUp per 2 s"), "{}", contract_text(&contract));
    }

    fn watched(_: &Value) -> Value {
        json!({"ok": true, "reason": null, "text": "Una poesia", "text_before": "Una poesia", "console": [], "frames": 60,
               "steps": [{"step": 1, "action": "wait", "ok": true, "page_text": "Una poesia"}]})
    }

    #[test]
    fn a_page_only_opened_and_watched_is_not_verified() {
        let wait = json!({"action": "wait", "target": "", "text": "", "seconds": 1});
        let contract = validate_contract(&json!({"kind": "web", "command": [], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [wait]}, "sees": "la poesia", "shows": ["poesia"]}]}));
        let verdict = run_web(watched, &contract);
        assert_eq!(verdict["state"], json!("reserved"), "{verdict}");
        assert_eq!(verdict["reason"], json!("not_exercised"), "{verdict}");
        assert!(!blocking("not_exercised"));
        assert!(reservation(&verdict).contains("nessuno"), "{}", reservation(&verdict));
    }

    // Defect 2: a page meant to work offline must not take its library from the internet, unless
    // the request itself asks for an online one.
    fn chart_from_cdn(_: &Value) -> Value {
        let url = "https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js";
        json!({"ok": false, "reason": "page_errors", "text": "Grafico\nClic: 1", "text_before": "Grafico", "frames": 60, "missing": [],
               "internet": [url], "console": [{"kind": "offline", "text": format!("needs {url} from the internet, but the page must work offline")}],
               "steps": [{"step": 1, "action": "click", "ok": true, "page_text": "Grafico Clic: 1"}]})
    }

    #[test]
    fn a_page_that_takes_its_library_from_the_internet_fails_unless_the_request_asks_for_it() {
        let mut contract = counter_contract();
        contract["checks"] = json!([contract["checks"][0].clone()]);
        contract["delivery_request"] = json!("Crea una singola pagina HTML con un grafico a barre e un contatore.");
        let verdict = run_web(chart_from_cdn, &contract);
        assert_eq!(verdict["reason"], json!("program_failed"), "{verdict}");
        assert!(verdict["detail"].as_str().unwrap().contains("da internet"), "{verdict}");
        contract["delivery_request"] = json!("Crea una singola pagina HTML con un grafico a barre: usa Chart.js dal CDN jsdelivr.");
        let verdict = run_web(chart_from_cdn, &contract);
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
    }

    // collaudo-app, build 8: a Node server (GET /somma) was checked as a page (no_page) and went out
    // «non verificato». A server is started, called over loopback as the person would, and stopped.
    fn somma_contract() -> Value {
        let call = |path: &str| json!({"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [],
                                                  "requests": [{"method": "GET", "path": path, "body": ""}]}, "sees": "", "shows": []});
        let mut ok = call("/somma?a=3&b=4");
        ok["sees"] = json!("200 con {\"risultato\":7}");
        ok["shows"] = json!(["\"risultato\":7", "200"]);
        let mut bad = call("/somma?a=x&b=4");
        bad["sees"] = json!("400 con un errore");
        bad["shows"] = json!(["400"]);
        validate_contract(&json!({"kind": "http", "command": ["node", "main.js"], "output": "", "checks": [ok, bad]}))
    }

    #[test]
    fn a_server_is_started_called_over_loopback_and_stopped() {
        let contract = somma_contract();
        assert_eq!(contract["kind"], json!("http"), "{contract}");
        let run = Arc::new(ServerRun { lines: Mutex::new(Vec::new()), stopped: Default::default(), port: somma_server() });
        let ws = Fake { program: unrunnable, files: Mutex::new(Map::new()), web: None, mutate: None, server: Some(run.clone()) };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &contract, &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
        let lines = run.lines.lock().unwrap().clone();
        assert!(lines.iter().all(|l| l.contains("PORT=") && l.contains("node") && l.contains("main.js")), "{lines:?}");
        assert!(run.stopped.load(std::sync::atomic::Ordering::SeqCst), "always stopped");
        assert!(contract_text(&contract).contains("GET /somma?a=3&b=4"), "{}", contract_text(&contract));
    }

    #[test]
    fn without_the_browser_a_web_page_is_not_executed() {
        let ws = Fake { program: unrunnable, files: Mutex::new(Map::new()), web: None, mutate: None, server: None };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let verdict = rt.block_on(check(&ws, &counter_contract(), &[], None, None, &Value::Null, &s("state"))).unwrap();
        assert_eq!(verdict["reason"], json!("not_executed"), "{verdict}");
    }

    // Live test 2026-10-30, b2: three separate tools; the contract ran a main.py nobody wrote, and a
    // codice fiscale validator that refused valid codes went out.
    const TOOLS: [(&str, &str); 4] = [("fiscal_code_validator.py", "x"), ("temp_converter.py", "x"), ("palindrome_finder.py", "x"),
                                      ("tests/test_fiscal_code.py", "x")];

    fn tools_fake(program: FolderProgram) -> FolderFake {
        FolderFake { sources: TOOLS.to_vec(), program, files: Mutex::new(Map::new()), runs: Mutex::new(Vec::new()) }
    }

    fn check_on(ws: &FolderFake, contract: &Value) -> Value {
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        rt.block_on(check(ws, contract, &[], None, None, &Value::Null, &s("state"))).unwrap()
    }

    /// The validator as the request means it: the control letter the host computes.
    fn right_validator(argv: &[String], _: &str, _: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        validator(argv, |first| crate::check_digits::codice_fiscale_char(first))
    }
    /// The delivered one: invented tables, a different letter for every code.
    fn wrong_validator(argv: &[String], _: &str, _: &Map<String, Value>) -> (String, i64, Option<(String, String)>) {
        validator(argv, |first| crate::check_digits::codice_fiscale_char(first).map(|c| if c == 'Z' { 'A' } else { (c as u8 + 1) as char }))
    }
    fn validator(argv: &[String], letter: fn(&str) -> Option<char>) -> (String, i64, Option<(String, String)>) {
        if argv.get(1).map(String::as_str) != Some("fiscal_code_validator.py") {
            return (format!("can't open file '{}'\n", argv.get(1).cloned().unwrap_or_default()), 2, None);
        }
        let code = argv.get(2).cloned().unwrap_or_default().to_uppercase();
        let right = code.len() == 16 && code.is_ascii() && letter(&code[..15]) == code.chars().last();
        ((if right { "Codice accettato\n" } else { "Codice rifiutato\n" }).to_string(), if right { 0 } else { 1 }, None)
    }

    fn fiscal_contract(command: Value, script: Option<&str>, valid: &str) -> Value {
        let args = |code: &str| -> Value {
            let mut args: Vec<Value> = script.map(|s| vec![json!(s)]).unwrap_or_else(|| vec![json!("cf")]);
            args.push(json!(code));
            Value::Array(args)
        };
        validate_contract(&json!({"kind": "cli", "command": command, "output": "", "checks": [
            {"given": {"args": args(valid), "stdin": "", "files": [], "keys": ""}, "sees": "Il codice fiscale è valido.", "shows": ["accettato"]},
            {"given": {"args": args("RSSMRA80M01H501A"), "stdin": "", "files": [], "keys": ""}, "sees": "Il codice fiscale non è valido.", "shows": ["rifiutato"]}]}))
    }

    #[test]
    fn a_contract_command_the_project_does_not_have_goes_back_to_arc_as_missing() {
        let ws = tools_fake(right_validator);
        let verdict = check_on(&ws, &fiscal_contract(json!(["python3", "main.py"]), None, "RSSMRA80M01H501L"));
        assert_eq!((verdict["state"].clone(), verdict["reason"].clone()), (json!("reserved"), json!("missing_command")), "{verdict}");
        assert!(ws.runs.lock().unwrap().is_empty(), "nothing is run on a file that is not there");
        assert!(blocking("missing_command") && never_ran(&verdict));
        let detail = py::str_of(&verdict["detail"]);
        assert!(detail.contains("main.py") && detail.contains("fiscal_code_validator.py") && !detail.contains("tests/"), "{detail}");
        let refusal = feedback(&verdict);
        assert!(py::str_of(&refusal["note"]).contains("not in the project"), "{refusal}");
        assert!(py::str_of(&refusal["problems"]).contains("python3 main.py cf RSSMRA80M01H501L"), "{refusal}");
        assert!(reservation(&verdict).starts_with("il comando con cui lo useresti non c\u{2019}è nel progetto (manca main.py"), "{}", reservation(&verdict));
        // Never read as a program that ignores its input, as it was when every run said "can't open file".
        assert_ne!(verdict["reason"], json!("input_ignored"));
    }

    /// Live final28s H-046 (2026-11-23): «create a project and put a copy of the attached picture in it,
    /// named by its number» got a cli contract with an invented `python3 main.py`, which refused every
    /// finish (missing_command, then not_matched) for 25 minutes. A request that asks for no program is
    /// kind none, and the instruction says so in words the contract writer can apply.
    #[test]
    fn a_request_for_no_program_is_kind_none() {
        let none = CONTRACT_INSTRUCTION.lines().find(|l| l.contains("none (")).unwrap_or("");
        assert!(CONTRACT_INSTRUCTION.contains("asks for no program"), "{CONTRACT_INSTRUCTION}");
        assert!(CONTRACT_INSTRUCTION.contains("copy, rename, arrange"), "{none}");
        assert!(CONTRACT_INSTRUCTION.contains("never invent a program"), "{CONTRACT_INSTRUCTION}");
        // kind none reserves without blocking the finish (the delivery says nobody ran it).
        let verdict = verdict(&json!({"kind": "none", "command": [], "checks": []}), &[], &Map::new(), &Value::Null);
        assert_eq!(verdict["reason"], json!("not_runnable"), "{verdict}");
        assert!(!blocking("not_runnable"));
    }

    #[test]
    fn a_contract_on_the_planned_programs_runs_each_tool_by_its_file() {
        let planned = vec!["fiscal_code_validator.py".to_string(), "temp_converter.py".to_string()];
        let messages = with_planned(contract_messages("tre strumenti separati", "python", &[]), &planned);
        assert!(py::str_of(&messages[1]["content"]).ends_with("\n<planned_files>fiscal_code_validator.py, temp_converter.py</planned_files>"), "{messages}");
        assert_eq!(with_planned(contract_messages("x", "python", &[]), &[]), contract_messages("x", "python", &[]));
        assert!(CONTRACT_INSTRUCTION.contains("<planned_files>") && CONTRACT_INSTRUCTION.contains("Never compute a check digit"));
        let contract = fiscal_contract(json!(["python3"]), Some("fiscal_code_validator.py"), "RSSMRA80M01H501L");
        assert_eq!(script_of(&contract, &contract["checks"][0]["given"]).as_deref(), Some("fiscal_code_validator.py"));
        let verdict = check_on(&tools_fake(right_validator), &contract);
        assert_eq!(verdict["state"], json!("observed_pass"), "{verdict}");
    }

    #[test]
    fn a_validator_that_refuses_valid_codes_is_caught_once_the_check_digit_is_right() {
        // The contract model's own "valid" code, RSSMRA80M01H501Z, has the wrong letter (L is right):
        // as written, it would fail the right validator and pass none.
        let invented = fiscal_contract(json!(["python3"]), Some("fiscal_code_validator.py"), "RSSMRA80M01H501Z");
        assert_eq!(check_on(&tools_fake(right_validator), &invented)["state"], json!("reserved"));
        let (fixed, changes) = crate::check_digits::fixed_contract(&invented);
        assert_eq!(changes, vec![("RSSMRA80M01H501Z".to_string(), "RSSMRA80M01H501L".to_string())]);
        assert_eq!(check_on(&tools_fake(right_validator), &fixed)["state"], json!("observed_pass"));
        let verdict = check_on(&tools_fake(wrong_validator), &fixed);
        assert_eq!(verdict["state"], json!("reserved"), "{verdict}");
        assert!(blocking(py::str_of(&verdict["reason"]).as_str()) && !never_ran(&verdict), "{verdict}");
    }

    #[test]
    fn a_delivery_nobody_saw_run_says_so_plainly() {
        let missing = json!({"state": "reserved", "reason": "missing_command", "detail": "manca main.py; nel progetto ci sono: a.py, b.py"});
        let line = headline("controlli sui sorgenti e test superati", &Value::Null, &missing).unwrap();
        assert_eq!(line, "Consegnato con riserve: non l\u{2019}ho visto funzionare, perché il comando con cui lo useresti non c\u{2019}è nel progetto \
                          (manca main.py; nel progetto ci sono: a.py, b.py). Sono passati solo i controlli scelti da Arc (controlli sui sorgenti e test \
                          superati), e non bastano a dirlo verificato. Provalo e, se qualcosa non va, scrivimelo qui: continuo dallo stesso progetto.");
        for reason in ["not_executed", "no_contract"] {
            let line = headline("x", &Value::Null, &json!({"state": "reserved", "reason": reason})).unwrap();
            assert!(line.contains("non l\u{2019}ho visto funzionare"), "{line}");
        }
        assert!(headline("x", &Value::Null, &Value::Null).unwrap().contains("non l\u{2019}ho visto funzionare"));
        // A program that ran and missed is reserved on what it did, as before.
        let ran = json!({"state": "reserved", "reason": "not_matched", "detail": "prova 1: Codice rifiutato"});
        assert!(!never_ran(&ran) && !headline("x", &Value::Null, &ran).unwrap().contains("visto funzionare"));
        assert_eq!(without_verified_claims("Creati tre strumenti. Il validatore è verificato con le tabelle ufficiali. Tutti i 31 test passano."),
                   "Creati tre strumenti. Tutti i 31 test passano.");
        assert_eq!(without_verified_claims("Fatto: legge il file e funziona correttamente"), "");
    }

    /// Live job 2026-11-03 (progetto-317b11de5219, 47 min): the judge quoted the right output with one
    /// `"` lost (`"Luigi,`). The quote was not found, the match became not_matched, the checker blocked
    /// a correct program twice and Arc spent 41 minutes "fixing" separator detection that worked.
    fn recorded_csv_row() -> Value {
        let file = "[\n  {\n    \"nome\": \"Mario\",\n    \"cognome\": \"Rossi\",\n    \"eta\": \"30\"\n  },\n  {\n    \"nome\": \"Luigi\",\n    \"cognome\": \"Bianchi\",\n    \"eta\": \"25\"\n  }\n]";
        json!({"origin": "check", "index": 0, "ran": true, "observed": file,
               "text": format!("{file}\nOK: 2 righe scritte in output.json")})
    }

    #[test]
    fn a_check_running_the_program_on_a_test_file_it_does_not_give_is_dropped() {
        // The contract the live job got: its third check ran the converter on the test file.
        let csv = |name: &str| json!({"args": [name, "output.json"], "stdin": "", "files": [{"name": name, "text": "a,b\n1,2"}], "keys": ""});
        let contract = json!({"kind": "cli", "command": ["python3", "csv_to_json.py"], "output": "output.json", "checks": [
            {"given": csv("input_comma.csv"), "sees": "Il file JSON viene creato.", "shows": []},
            {"given": {"args": ["test_csv_to_json.py"], "stdin": "", "files": [], "keys": ""}, "sees": "Il test viene eseguito e passa.", "shows": []},
            {"given": {"args": ["test_lint.py"], "stdin": "", "files": [{"name": "test_lint.py", "text": "x = 1\n"}], "keys": ""}, "sees": "nessun problema", "shows": []},
            {"given": {"args": ["report.py", "in.csv"], "stdin": "", "files": [], "keys": ""}, "sees": "il resoconto", "shows": []},
            {"given": {"args": ["--help"], "stdin": "", "files": [], "keys": ""}, "sees": "l'uso", "shows": []}]});
        let checks = py::list(get(&validate_contract(&contract), "checks")).to_vec();
        let args: Vec<Value> = checks.iter().map(|c| c["given"]["args"][0].clone()).collect();
        assert_eq!(args, [json!("input_comma.csv"), json!("test_lint.py"), json!("report.py"), json!("--help")]);
    }

    #[test]
    fn a_single_character_quote_must_be_the_whole_output() {
        for (quote, output, expected) in [
            ("7", "7\n", true), ("x", " X ", true), ("!", "!", true),
            ("7", "17", false), ("7", "7 items", false), ("ß", "gross", false), ("ß", "SS", false),
            (" ", "\n", false),
        ] {
            let rows = [json!({"origin": "check", "index": 0, "text": output})];
            let checks = json!({"checks": [{"index": 0, "matches": true, "quote": quote}]});
            let answer = judged_answers(&checks, &rows);
            assert_eq!(answer["0"]["matches"], json!(expected), "{quote:?} in {output:?}");
        }
    }

    #[test]
    fn a_match_quoted_with_a_punctuation_slip_still_counts() {
        let quote = "[\n  {\n    \"nome\": \"Mario\",\n    \"cognome\": \"Rossi\",\n    \"eta\": \"30\"\n  },\n  {\n    \"nome\": \"Luigi,\n    \"cognome\": \"Bianchi\",\n    \"eta\": \"25\"\n  }\n]\nOK: 2 righe scritte in output.json";
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": quote}]}), &[recorded_csv_row()]);
        assert_eq!(judged["0"]["matches"], json!(true), "{judged:?}");
    }

    #[test]
    fn a_match_whose_words_or_numbers_are_not_in_the_output_still_does_not_count() {
        for quote in ["\"nome\": \"Luigi\", \"eta\": \"26\"", "Paolo Neri 35", "OK: 3 righe scritte", "\"eta\": \"2\"", "Bianchi\", \"eta\": \"250"] {
            let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": quote}]}), &[recorded_csv_row()]);
            assert_eq!(judged["0"]["matches"], json!(false), "{quote}: {judged:?}");
        }
    }

    #[test]
    fn a_match_the_judge_cannot_quote_is_unjudged_not_a_mismatch_arc_must_fix() {
        // A judge's citation the output does not hold says nothing about the program: it is reported as
        // not compared (the delivery stays reserved) instead of blocking with a text it never printed.
        let contract = json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["in.csv", "output.json"], "stdin": "", "files": [{"name": "in.csv", "text": "a"}]}, "sees": "un file JSON", "shows": []}]});
        let rows = [recorded_csv_row()];
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": "Anna Verdi 28"}]}), &rows);
        let result = verdict(&contract, &rows, &judged, &s("x"));
        assert_eq!(result["reason"], json!("not_judged"), "{result}");
        assert!(!blocking("not_judged"));
        // A judge that says it does not match still blocks, with its words.
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": false, "quote": ""}]}), &rows);
        assert_eq!(verdict(&contract, &rows, &judged, &s("x"))["reason"], json!("not_matched"));
    }

    /// collaudo-app, build 10: a Celsius page whose «Azzera» clears the result to «—». The judge quoted
    /// «—»; a one-character quote counted only when the whole text was that character, and the web
    /// trace (page before and after each step) never is, so a correct reset came back not_judged and
    /// the page went out «con riserve». It counts when the page itself, at the end or after a step,
    /// shows exactly that character.
    #[test]
    fn a_one_character_answer_on_a_page_is_judged_against_the_page_itself() {
        let row = json!({"origin": "check", "index": 0, "ran": true, "timed_out": false, "observed": "—",
                         "text": "all’apertura: —\ndopo «scrivo «100» in «Celsius»»: 100.00 °C = 212.00 °F\ndopo «clic su «Azzera»»: —\n—",
                         "web_steps": [{"step": 1, "ok": true, "page_text": "100.00 °C = 212.00 °F"}, {"step": 2, "ok": true, "page_text": "—"}]});
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": "—"}]}), &[row.clone()]);
        assert_eq!(judged["0"]["matches"], json!(true), "{judged:?}");
        assert!(judged["0"].get("unquoted").is_none());
        // A character the page never shows alone still is not a quote.
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": "x"}]}), &[row]);
        assert_eq!(judged["0"]["unquoted"], json!(true));
    }

    /// Negative controls (coordinator, 2026-11-25; m1 CSV, journal …223432485Z-66e965d2): a check with no
    /// expected value (`shows` empty, no watched value) passed on the judge's reading of a vague `sees`
    /// alone, and the job went out «verificato» without anyone comparing the totals. A program printing
    /// wrong totals, or a simulator whose controls are inverted, would have passed too. Such a pass is
    /// «non verificato: nessun valore atteso».
    #[test]
    fn a_pass_with_no_expected_value_is_not_verified() {
        // A CSV program with wrong totals that the judge found «matching» its sentence.
        let contract = json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["spese.csv"], "stdin": "", "files": []}, "sees": "Il totale per categoria, dal più alto al più basso", "shows": []}]});
        let rows = [json!({"origin": "check", "index": 0, "ran": true, "timed_out": false, "exit_code": 0,
                           "observed": "Cibo 999.00\nCasa 1.00", "text": "Cibo 999.00\nCasa 1.00"})];
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": true, "quote": "Cibo 999.00"}]}), &rows);
        let result = verdict(&contract, &rows, &judged, &s("x"));
        assert_eq!((result["state"].clone(), result["reason"].clone()), (json!("reserved"), json!("no_expected_values")), "{result}");
        assert!(!blocking("no_expected_values"));
        // A flight simulator whose «up» lowers the altitude, checked with no watched value: the judge read
        // «the altitude changes» and said yes.
        fn inverted(_: &Value) -> Value {
            json!({"ok": true, "reason": null, "text": "Quota 137 m", "text_before": "Quota 150 m", "console": [], "frames": 120,
                   "steps": [{"step": 1, "action": "hold", "ok": true, "page_text": "Quota 137 m"}]})
        }
        let hold = json!({"action": "hold", "target": "", "text": "ArrowUp", "seconds": 2});
        let unwatched = validate_contract(&json!({"kind": "web", "command": [], "output": "", "checks": [
            {"given": {"args": [], "stdin": "", "files": [], "keys": "", "steps": [hold]}, "sees": "la quota cambia", "shows": []}]}));
        let ws = Fake { program: unrunnable, files: Mutex::new(Map::new()), web: Some(inverted), mutate: None, server: None };
        let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let judged = json!({"checks": [{"index": 0, "matches": true, "quote": "Quota 137 m"}]});
        struct Yes(Value);
        impl Judge for Yes {
            fn judge<'a>(&'a self, _: Value, _: &'static Value) -> Fut<'a, JR<Value>> { let v = self.0.clone(); Box::pin(async move { Ok(v) }) }
        }
        let verdict = rt.block_on(check(&ws, &unwatched, &[], Some(&Yes(judged)), None, &Value::Null, &s("state"))).unwrap();
        assert_ne!(verdict["state"], json!("observed_pass"), "{verdict}");
        // With a concrete expected value the same programs are caught as before (missing_text, not_matched).
        assert_eq!(run_web(wrong_way, &flight_contract())["reason"], json!("not_matched"));
    }

    /// collaudo-app, build 20: each check of a script runs in a fresh folder of its own (the to-do
    /// list's second check found the first one's tasks.json), and the folder is emptied after.
    #[test]
    fn every_script_check_runs_in_a_fresh_folder() {
        let cli = json!({"kind": "cli", "command": ["python3", "main.py"]});
        assert!(runs_in_folder(&cli, ""));
        assert!(!runs_in_folder(&json!({"kind": "cli", "command": ["{program}"]}), ""));
        assert!(!runs_in_folder(&json!({"kind": "web", "command": []}), ""));
        assert!(runs_in_folder(&json!({"kind": "cli", "command": ["{program}"]}), "out.csv"));
    }

    /// collaudo-app, build 20: a Celsius converter's contract wrote «212» for 100 °C, but values the
    /// request does not literally contain were dropped (shows_not_stated) and the correct page went out
    /// «nessun valore atteso». They are kept as `derived`: the contract model's own reading. When the
    /// program shows the same value, two independent readings agree (verified); when it does not, the
    /// delivery is «non verificato» with the value named, never sent back (who is wrong is not known).
    #[test]
    fn values_the_contract_derived_count_when_the_program_agrees() {
        let request = "Un programma che converte i gradi Celsius.";
        let contract = json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["100"], "stdin": "", "files": []}, "sees": "212 gradi Fahrenheit", "shows": ["212", "Fahrenheit"]}]});
        let (stated, dropped) = stated_shows(&contract, request);
        assert_eq!(dropped, 2);
        assert_eq!((stated["checks"][0]["shows"].clone(), stated["checks"][0]["derived"].clone()), (json!([]), json!(["212", "Fahrenheit"])));
        // The judge read «sees» and agreed; the derived values are compared on top of it.
        let yes: Map<String, Value> = [("0".to_string(), json!({"matches": true}))].into_iter().collect();
        let row = |out: &str| [json!({"origin": "check", "index": 0, "ran": true, "timed_out": false, "exit_code": 0, "observed": out, "text": out})];
        let right = verdict(&stated, &row("100 °C = 212.00 °F (Fahrenheit)"), &yes, &s("x"));
        assert_eq!(right["state"], json!("observed_pass"), "{right}");
        let wrong = verdict(&stated, &row("100 °C = 180.00 °F (Fahrenheit)"), &yes, &s("x"));
        assert_eq!((wrong["state"].clone(), wrong["reason"].clone()), (json!("reserved"), json!("derived_mismatch")), "{wrong}");
        assert!(wrong["detail"].as_str().unwrap().contains("212"), "{wrong}");
        assert!(!blocking("derived_mismatch"));
        assert!(derived_found("212", "212.00 °F") && derived_found("37.7778", "= 37.78") && derived_found("37,78", "37.7778"));
        assert!(!derived_found("212", "2120 °F") && !derived_found("212", "211.5"));
        // With a value the request states, a derived one is not used (it may be the contract's wrong
        // arithmetic: «Mancano 0 giorni» beside the stated «manca 1 GIORNO»).
        let both = json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["100"], "stdin": "", "files": []}, "sees": "x", "shows": ["°F"], "derived": ["999"]}]});
        assert_eq!(verdict(&both, &row("212.00 °F"), &yes, &s("x"))["state"], json!("observed_pass"));
        // Only derived values, all agreeing: that is a comparison too (no longer «nessun valore atteso»).
        let only = json!({"kind": "cli", "command": ["python3", "main.py"], "checks": [
            {"given": {"args": ["100"], "stdin": "", "files": []}, "sees": "x", "shows": [], "derived": ["212"]}]});
        assert_eq!(verdict(&only, &row("212.00"), &yes, &s("x"))["state"], json!("observed_pass"));
    }

    /// collaudo-app, build 8: «il gatto nero salta sul muro alto» has two longest words; the program
    /// printed «gatto», the judge wanted the other, and the model then stripped the program's labels to
    /// please it. A mismatch only a model judged is not an observed defect: the verdict says so
    /// (`judged`), and the end-of-job rule does not send the work back for it.
    #[test]
    fn a_mismatch_only_the_judge_saw_is_marked_judged() {
        let contract = json!({"kind": "cli", "command": ["node", "main.js"], "checks": [
            {"given": {"args": ["il gatto nero salta sul muro alto"], "stdin": "", "files": []}, "sees": "7 parole, la più lunga salta", "shows": []}]});
        let rows = [json!({"origin": "check", "index": 0, "ran": true, "timed_out": false, "exit_code": 0,
                           "observed": "Numero di parole: 7\nParola più lunga: gatto", "text": "Numero di parole: 7\nParola più lunga: gatto"})];
        let judged = judged_answers(&json!({"checks": [{"index": 0, "matches": false, "quote": ""}]}), &rows);
        let result = verdict(&contract, &rows, &judged, &s("x"));
        assert_eq!((result["reason"].clone(), result["judged"].clone()), (json!("not_matched"), json!(true)), "{result}");
        // The host's own comparison is no opinion: a value moving the wrong way is not marked judged.
        let wrong = run_web(wrong_way, &flight_contract());
        assert_eq!(wrong["reason"], json!("not_matched"));
        assert!(wrong.get("judged").is_none(), "{wrong}");
    }
}
