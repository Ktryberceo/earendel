//! Port of the module part of `scripts/developer_tools.py`: the tool table and instruction the
//! actor reads, the argument contracts, and the helpers that shape tool results and the live view.
//!
//! The model works through small Ollama /api/chat tool calls instead of one whole JSON plan per
//! round. Every call goes through the guarded writer and the sandboxed check profiles
//! DeveloperJob already uses: tool arguments never name commands, environments or absolute
//! paths. finish only requests the inherited mandatory checks, static review, packaging and
//! export. `ToolLoopJob` itself is `tool_loop.rs`.

use crate::jobs_host::JR;
use crate::jobs_py::{self as py, get, s};
use pycompat::pyre;
use pycompat::text;
use serde_json::{json, Map, Value};
use std::sync::OnceLock;

pub const MAX_TURNS: i64 = 80;
pub const MAX_CALLS_PER_TURN: usize = 4;
pub const TURN_OUTPUT_TOKENS: i64 = 8192;
/// The actor reasons before acting, with the model card's own sampling (the Modelfile defaults):
/// temperature 0 is what the Qwen cards warn against (repetition, endless loops), and a model run
/// without thinking loses most of its published coding ability (2026-10-20, M1.9).
pub const ACTOR_THINK: bool = true;
pub const ACTOR_OUTPUT_TOKENS: i64 = 16384;
pub const ACTOR_NUM_CTX: i64 = 65536;
/// Then deliver with the concerns written in the message.
pub const REVIEW_BLOCKS_PER_JOB: i64 = 2;
/// Acceptance by execution likewise: a stated example can be unreliable (cluster numbers in another order,
/// a file the spec could not describe) and once took all 80 turns of a correct program (2026-10-25 bench).
pub const ACCEPTANCE_BLOCKS_PER_JOB: i64 = 3;
/// Failures of the review model itself (not of the program): the job delivers with a concern instead of failing.
pub const REVIEW_BREAKDOWNS: [&str; 8] = [
    "local_model_failed",
    "local_model_invalid",
    "local_model_truncated",
    "local_model_incomplete",
    "model_output_too_large",
    "review_output_limit",
    "review_invalid_json",
    "review_invalid_answer",
];
/// ~4k tokens; p99 of real turns is 14 KB, runaways went to 60 KB (M1.15).
pub const ACTOR_THINK_BUDGET_BYTES: i64 = 16 * 1024;
/// The model and its prompt cache outlive a person trying the program (M1.15).
pub const KEEP_ALIVE: &str = "30m";
pub const STREAM_LIMIT_BYTES: usize = 48 * 1024 * 1024;
/// A reasoning turn on the dense Medium model runs at ~8-10 tokens/s: ACTOR_OUTPUT_TOKENS at
/// 8 tokens/s is the longest legitimate turn (2026-10-20: a 16-minute first turn was cut).
pub const ACTOR_TURN_LIMIT_S: i64 = ACTOR_OUTPUT_TOKENS / 8 + 120;
/// After the first turn the limit follows the speed this model actually shows here, so a fast
/// model cannot spend 15 minutes in one runaway turn (2026-10-20, Heavy at 18-40 tokens/s).
pub const ACTOR_TURN_FLOOR_S: i64 = 300;
pub const TOOL_CONTEXT_BYTES: usize = 144 * 1024;
pub const ELIDE_TARGET: f64 = 0.6;
pub const KEEP_RECENT_EXCHANGES: usize = 6;
pub const READ_LIMIT_BYTES: usize = 32 * 1024;
pub const OUTPUT_EXCERPT_BYTES: usize = 3072;
pub const NO_TOOL_STREAK_LIMIT: i64 = 3;
pub const TOOL_PROFILES: [&str; 6] = ["node_check", "node_test", "python_check", "python_test", "rust_build", "rust_test"];
pub const FAILURE_FOCUS_BYTES: usize = 6144;
/// A continued turn (0.2.18 native round): the program's earlier output on the person's file,
/// and what an edit changed in it. A correction must not lose lines the person did not ask to
/// change.
pub const PREVIOUS_OUTPUT_CHARS: usize = 8000;
pub const CHANGE_LINES: usize = 15;
pub const CHANGE_WORDS: usize = 40;
/// `developer_workspace.COMMAND_TOOLS`: the allowlisted programs.
pub const COMMAND_TOOLS: [&str; 6] = ["python3", "python", "node", "rustc", "ffmpeg", "ffprobe"];
pub const SHELL_ARGV: [&str; 2] = ["/bin/sh", "-c"];

pub const TOOL_INSTRUCTION: &str = include_str!("jobs_texts/tools_tool_instruction.txt");
/// The same instruction for jobs without the shell (bench/run.py --no-shell), as before 2026-10-24.
pub const NO_SHELL_INSTRUCTION: &str = include_str!("jobs_texts/tools_no_shell_instruction.txt");
pub const ACCEPTANCE_NOTE: &str = include_str!("jobs_texts/tools_acceptance_note.txt");
pub const REAL_INPUT_REQUIRED_NOTE: &str = include_str!("jobs_texts/tools_real_input_required_note.txt");
pub const OUTPUT_CHANGED_NOTE: &str = include_str!("jobs_texts/tools_output_changed_note.txt");
pub const REAL_INPUT_NOTE: &str = include_str!("jobs_texts/tools_real_input_note.txt");

/// `TOOLS`: the tool table the actor receives.
pub fn tools() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| serde_json::from_str(include_str!("jobs_texts/tools_tools.json")).expect("tools"))
}

/// `NO_SHELL_TOOLS`: run_command of jobs without the shell (bench/run.py --no-shell): one
/// allowlisted program, no shell, exactly as before 2026-10-24.
pub fn no_shell_tools() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| serde_json::from_str(include_str!("jobs_texts/tools_no_shell_tools.json")).expect("tools"))
}

/// Exact argument contract per tool: (required, optional).
pub const TOOL_ARGUMENTS: [(&str, &[&str], &[&str]); 12] = [
    ("list_files", &[], &[]),
    ("read_file", &["path"], &[]),
    ("write_file", &["path", "content"], &[]),
    ("apply_edit", &["path", "old", "new"], &[]),
    ("run_check", &["profile"], &["path"]),
    ("run_command", &["command"], &["stdin"]),
    ("try_input_variants", &["command", "input"], &["how"]),
    ("install_package", &["name"], &["ecosystem"]),
    ("observe_app", &[], &["seconds", "keys", "screen", "screen_after"]),
    ("update_plan", &["steps"], &[]),
    ("read_skill", &["name"], &[]),
    ("finish", &["summary"], &["memory"]),
];

pub fn tool_contract(name: &str) -> Option<(&'static [&'static str], &'static [&'static str])> {
    TOOL_ARGUMENTS.iter().find(|(n, _, _)| *n == name).map(|(_, r, o)| (*r, *o))
}

pub fn tool_names() -> Value {
    Value::Array(TOOL_ARGUMENTS.iter().map(|(n, _, _)| s(n)).collect())
}

/// Module constants of developer_tools the job reads at call time.
#[derive(Debug, Clone)]
pub struct ToolsConfig {
    pub max_calls_per_turn: usize,
    pub actor_think: bool,
    pub actor_output_tokens: i64,
    pub actor_num_ctx: i64,
    pub review_blocks_per_job: i64,
    pub acceptance_blocks_per_job: i64,
    pub actor_think_budget_bytes: i64,
    pub actor_turn_limit_s: i64,
    pub actor_turn_floor_s: i64,
    pub tool_context_bytes: usize,
    pub elide_target: f64,
    pub keep_recent_exchanges: usize,
    pub read_limit_bytes: usize,
    pub output_excerpt_bytes: usize,
    pub no_tool_streak_limit: i64,
    pub previous_output_chars: usize,
    pub change_lines: usize,
    pub change_words: usize,
    /// `developer_jobs.MAX_PLAN_BYTES` as developer_tools imported it.
    pub max_plan_bytes: usize,
}

impl Default for ToolsConfig {
    fn default() -> Self {
        ToolsConfig {
            max_calls_per_turn: MAX_CALLS_PER_TURN,
            actor_think: ACTOR_THINK,
            actor_output_tokens: ACTOR_OUTPUT_TOKENS,
            actor_num_ctx: ACTOR_NUM_CTX,
            review_blocks_per_job: REVIEW_BLOCKS_PER_JOB,
            acceptance_blocks_per_job: ACCEPTANCE_BLOCKS_PER_JOB,
            actor_think_budget_bytes: ACTOR_THINK_BUDGET_BYTES,
            actor_turn_limit_s: ACTOR_TURN_LIMIT_S,
            actor_turn_floor_s: ACTOR_TURN_FLOOR_S,
            tool_context_bytes: TOOL_CONTEXT_BYTES,
            elide_target: ELIDE_TARGET,
            keep_recent_exchanges: KEEP_RECENT_EXCHANGES,
            read_limit_bytes: READ_LIMIT_BYTES,
            output_excerpt_bytes: OUTPUT_EXCERPT_BYTES,
            no_tool_streak_limit: NO_TOOL_STREAK_LIMIT,
            previous_output_chars: PREVIOUS_OUTPUT_CHARS,
            change_lines: CHANGE_LINES,
            change_words: CHANGE_WORDS,
            max_plan_bytes: crate::developer_jobs::MAX_PLAN_BYTES,
        }
    }
}

/// `turn_limit_for(tokens_per_second)`.
pub fn turn_limit_for(tokens_per_second: Option<f64>, cfg: &ToolsConfig) -> i64 {
    let Some(tps) = tokens_per_second else { return cfg.actor_turn_limit_s };
    if tps == 0.0 || tps <= 0.0 {
        return cfg.actor_turn_limit_s;
    }
    let raw = cfg.actor_output_tokens as f64 / tps * 1.25 + 90.0;
    // min(LIMIT, raw) and max(FLOOR, ...) keep their first argument unless the other compares
    // strictly smaller / larger (so NaN gives LIMIT), as Python's min and max do.
    let limit = cfg.actor_turn_limit_s as f64;
    let lowered = if raw < limit { raw } else { limit };
    let floor = cfg.actor_turn_floor_s as f64;
    let raised = if lowered > floor { lowered } else { floor };
    raised.trunc() as i64
}

/// Head and tail of real output, with the omitted byte count.
pub fn excerpt(text_value: &str, cap: usize) -> String {
    let raw = text_value.as_bytes();
    if raw.len() <= cap {
        return text_value.to_string();
    }
    let half = cap / 2;
    format!(
        "{}\n[... {} bytes omitted ...]\n{}",
        py::decode_replace(&raw[..half]),
        raw.len() - cap,
        py::decode_replace(&raw[raw.len() - half..])
    )
}

/// Failed check output for the model: passing-test lines and runtime-internal stack frames
/// removed, so the assertion messages survive the cap (2026-10-20: head+tail excerpts showed
/// 1 failure of 17 and hid the rest).
pub fn failure_focus(text_value: &str) -> String {
    let passing = pyre!("^\\s*(test \\S+ \\.\\.\\. ok|ok \\d+ - |\u{2714} |# (pass|tests|suites|skipped|todo|cancelled|duration_ms) )|\\.\\.\\. ok$");
    let runtime = pyre!(r"^\s+at .*\((node:internal|node:)");
    let lines = py::splitlines(text_value);
    let kept: Vec<&str> = lines.iter().copied().filter(|line| !passing.is_search(line) && !runtime.is_match(line)).collect();
    let dropped = lines.len() - kept.len();
    let mut focused = kept.join("\n");
    if dropped > 0 {
        focused.push_str(&format!("\n[{dropped} passing-test or runtime-internal lines removed]"));
    }
    excerpt(&focused, FAILURE_FOCUS_BYTES)
}

/// A check failure caused by this Mac's setup, not by the project's code.
pub fn host_problem(reason: &Value) -> bool {
    let reason = py::str_or_empty(reason);
    let tools = ["python", "node", "rustc", "cargo", "clang", "ffmpeg", "ffprobe", "sandbox-exec"];
    reason.ends_with("_requires_isolation_none")
        || tools.iter().any(|t| reason == format!("missing_{t}"))
        || ["sandbox_unavailable", "sandbox_probe_failed", "project_prerequisite_missing"].contains(&reason.as_str())
}

/// `round(x, 1)`.
fn round1(x: f64) -> f64 {
    format!("{x:.1}").parse().unwrap_or(x)
}

/// What a person would have seen: per sampled frame, the texts and the small filled rectangles
/// (swatches) with their colors, deduplicated when nothing changed.
pub fn frame_timeline(frames: &[Value], samples: usize) -> JR<Vec<Value>> {
    if frames.is_empty() {
        return Ok(Vec::new());
    }
    let step = (frames.len() / samples).max(1);
    let mut picked: Vec<&Value> = frames.iter().step_by(step).take(samples).collect();
    if !(frames.len() - 1).is_multiple_of(step) {
        picked.push(&frames[frames.len() - 1]);
    }
    let mut rows = Vec::new();
    let mut last: Option<(Vec<String>, usize, Vec<String>)> = None;
    for frame in picked {
        let items = py::list(get(frame, "items")).to_vec();
        let texts: Vec<String> = items
            .iter()
            .filter(|item| py::is_dict(item) && py::has(item, "text"))
            .map(|item| text::head(&py::str_of(get(item, "text")), 120).to_string())
            .take(12)
            .collect();
        let mut swatches = Vec::new();
        for item in &items {
            let rect = if py::is_dict(item) { get(item, "rect") } else { &py::NONE };
            let Some(r) = rect.as_array() else { continue };
            let dim = |v: &Value| py::num(v).is_some_and(|n| (4.0..=120.0).contains(&n));
            if r.len() == 4 && dim(&r[2]) && dim(&r[3]) {
                let color = get(item, "color");
                let color: Vec<Value> = if py::truthy(color) { py::list(color).to_vec() } else { vec![json!(0), json!(0), json!(0)] };
                let channels: Vec<i64> = color
                    .iter()
                    .take(3)
                    .map(|c| ((py::num(c).unwrap_or(0.0) * 255.0).round_ties_even() as i64).clamp(0, 255))
                    .collect();
                swatches.push(format!("#{}", channels.iter().map(|c| format!("{c:02x}")).collect::<String>()));
            }
        }
        let mut distinct: Vec<String> = swatches.clone();
        distinct.sort();
        distinct.dedup();
        let sample: Vec<String> = distinct.iter().take(12).cloned().collect();
        let t = if py::has(frame, "t") { py::num(get(frame, "t")).unwrap_or(0.0) } else { 0.0 };
        let row = py::dict(vec![
            ("t", py::float(round1(t))),
            ("texts", json!(texts)),
            ("swatches", json!(swatches.len())),
            ("distinct_swatch_colors", json!(distinct.len())),
            ("sample_colors", json!(sample)),
        ]);
        let key = (texts.clone(), swatches.len(), sample.clone());
        if last.as_ref() != Some(&key) {
            rows.push(row);
        }
        last = Some(key);
    }
    Ok(rows)
}

/// An argument as one line of inline code: a multi-line command once turned a comment into a
/// heading.
pub fn code(value: &Value, limit: usize) -> String {
    let joined = text::split_ws(&py::str_of(value).replace('`', "'")).join(" ");
    if text::len(&joined) > limit {
        format!("`{}\u{2026}`", text::head(&joined, limit))
    } else {
        format!("`{joined}`")
    }
}

/// One line a person can read: what Arc did and how it went.
pub fn step_text(name: &str, arguments: &Value, result: &Value) -> String {
    let ok = if py::truthy(get(result, "ok")) { "\u{2713}" } else { "\u{2717}" };
    let arg = |key: &str| if py::has(arguments, key) { get(arguments, key).clone() } else { s("") };
    let what = match name {
        "list_files" => "guarda i file del progetto".to_string(),
        "read_file" => format!("legge {}", code(&arg("path"), 80)),
        "write_file" => format!("scrive {}", code(&arg("path"), 80)),
        "apply_edit" => format!("modifica {}", code(&arg("path"), 80)),
        "run_check" => format!("controlla: {}", py::str_of(&arg("profile"))),
        "run_command" => format!("esegue: {}", code(&arg("command"), 80)),
        "try_input_variants" => format!("prova il programma su varianti di {}", code(&arg("input"), 80)),
        "observe_app" => "apre l\u{2019}app e osserva la finestra".to_string(),
        "update_plan" => "aggiorna il piano".to_string(),
        "read_skill" => format!("consulta la guida {}", code(&arg("name"), 80)),
        "install_package" => "chiede un pacchetto".to_string(),
        "finish" => "chiede la verifica finale".to_string(),
        other => other.to_string(),
    };
    let reason = get(result, "reason");
    let mut detail = if py::truthy(reason) {
        py::fstr(reason)
    } else if py::truthy(get(result, "ok")) {
        String::new()
    } else {
        "non riuscito".to_string()
    };
    if name == "update_plan" {
        if let Some(steps) = get(arguments, "steps").as_array() {
            let doing: Vec<Value> = steps
                .iter()
                .filter(|x| py::is_dict(x) && get(x, "status").as_str() == Some("doing"))
                .map(|x| get(x, "step").clone())
                .collect();
            detail = match doing.first() {
                Some(first) => format!("ora: {}", text::head(&py::str_of(first), 80)),
                None => String::new(),
            };
        }
    }
    if detail.is_empty() {
        format!("{ok} {what}")
    } else {
        format!("{ok} {what} ({detail})")
    }
}

/// `re.compile(r'\[\d+ bytes elided\]')`.
pub fn elided_marker(text_value: &str) -> bool {
    pyre!(r"\[\d+ bytes elided\]").is_search(text_value)
}

/// Text only a shell interprets: pipes, redirects, lists, substitutions, globs, comments.
pub fn shell_syntax(command: &str) -> bool {
    pyre!(r"[|&;<>()$`*?\[\]{}~#\n]").is_search(command)
}

/// A recorded run as the model wrote it: the shell line itself, or the quoted program and
/// arguments.
pub fn shown(argv: &[Value]) -> String {
    if argv.len() == 3 && argv[0].as_str() == Some(SHELL_ARGV[0]) && argv[1].as_str() == Some(SHELL_ARGV[1]) {
        return py::str_of(&argv[2]);
    }
    let parts: Vec<String> = argv.iter().map(py::str_of).collect();
    pycompat::shlex::join(&parts)
}

/// `_FILE_WORDS.search(request)`: a request about the person's data files.
pub fn file_words(request: &str) -> bool {
    pyre!(
        r"\b(csv|tsv|excel|xlsx?|file|export\w*|esport\w*|log|registro|estratt\w*|tabell\w*|rubrica|misure|dati|data\s*set|dataset)\b",
        pycompat::re::I
    )
    .is_search(request)
}

/// The file lines most similar to a failed edit's `old` (Aider's "did you mean"), so the model
/// copies the real text instead of retrying the same wrong fragment.
pub fn closest_fragment(text_value: &str, old: &str, context: usize) -> String {
    let lines = py::splitlines(text_value);
    let trimmed = text::strip_chars(old, "\n");
    let want = py::splitlines(trimmed);
    if lines.is_empty() || want.is_empty() {
        return String::new();
    }
    let size = want.len();
    let wanted = want.join("\n");
    let (mut best, mut at) = (0.0f64, 0usize);
    let end = if lines.len() + 1 > size { lines.len() - size + 1 } else { 0 }.max(1);
    for start in 0..end {
        let stop = (start + size).min(lines.len());
        let window = lines[start.min(lines.len())..stop].join("\n");
        let ratio = pycompat::difflib::quick_ratio(&window, &wanted);
        if ratio > best {
            best = ratio;
            at = start;
        }
    }
    let found = lines[at..(at + size).min(lines.len())].join("\n");
    if pycompat::difflib::ratio(&found, &wanted) < 0.6 {
        return String::new();
    }
    let from = at.saturating_sub(context);
    let to = (at + size + context).min(lines.len());
    text::head(&lines[from..to].join("\n"), 3000).to_string()
}

/// `len(json.dumps(messages, ensure_ascii=False).encode())`.
pub fn size(messages: &Value) -> JR<usize> {
    py::dumps_len_utf8(messages)
}

/// `ToolLoopJob.elided_call(call)`.
pub fn elided_call(call: &Value) -> JR<Value> {
    let function = get(call, "function");
    let mut function: Map<String, Value> = if py::has(call, "function") {
        match py::plain_dict(function) {
            Some(m) => m.clone(),
            None => return Err(crate::jobs_host::JobError::value("dictionary update sequence element #0 has length 1; 2 is required")),
        }
    } else {
        Map::new()
    };
    if let Some(arguments) = function.get("arguments").and_then(py::plain_dict) {
        let shortened: Map<String, Value> = arguments
            .iter()
            .map(|(key, value)| {
                let short = match value.as_str() {
                    Some(t) if text::len(t) > 160 => s(&format!("[{} bytes elided]", t.len())),
                    _ => value.clone(),
                };
                (key.clone(), short)
            })
            .collect();
        function.insert("arguments".into(), Value::Object(shortened));
    }
    let mut out = py::plain_dict(call).cloned().unwrap_or_default();
    out.insert("function".into(), Value::Object(function));
    Ok(Value::Object(out))
}
