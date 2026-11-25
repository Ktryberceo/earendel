//! Port of `ToolLoopJob` (scripts/developer_tools.py): DeveloperJob with a tool-call actor;
//! completion rules are inherited unchanged.
//!
//! The actor works through Ollama /api/chat tool calls; every call goes through the guarded
//! writer and the sandboxed check profiles; finish requests the mandatory checks, the static
//! review, packaging and export. The conversation keeps a stable prefix (system prompt and
//! opening never change) and is shortened by sticky elision of whole old exchanges.

use crate::developer_job::{py_min, Generator, Host, Job};
use crate::developer_jobs::{self as dj, Apply};
use crate::developer_review_v2::Fut;
use crate::developer_tools::{self as dt, ToolsConfig};
use crate::write_diagnostics as wd;
use crate::jobs_host::{monotonic, JobError, Scope, JR};
use crate::jobs_py::{self as py, dict, get, s};
use earendel_core::developer_context::pyobj;
use pycompat::text;
use serde_json::{json, Map, Value};
use std::collections::{BTreeSet, HashMap};

/// A command started with `run_command background` (docs/design/tool-parity.md G4).
#[derive(Clone)]
pub struct BackgroundRun {
    pub id: u64,
    pub command: String,
    pub handle: std::sync::Arc<dyn crate::jobs_host::Background>,
    /// Output bytes already shown to the model.
    pub read: usize,
}

impl std::fmt::Debug for BackgroundRun {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("BackgroundRun").field("id", &self.id).field("command", &self.command).field("read", &self.read).finish()
    }
}

/// The tool loop's own attributes (ToolLoopJob.__init__ and those set later by the job).
/// Check failures that say the check does not apply to the delivery: they never send work back.
pub const NOT_APPLICABLE: [&str; 6] = ["file_missing", "missing_file", "missing_script", "no_page", "missing_static_file", "ambiguous_static_file"];
/// The end of every refusal the rule allows: one edit, then delivery as it is.
pub const REWORK_NOTE: &str = "Change only what failed, with apply_edit on the existing file: do not rewrite it. This is the only time the work comes back: after the next finish it is delivered as it is.";

/// During a rework, an existing file this long is changed with apply_edit, not rewritten.
pub const EDIT_REQUIRED_LINES: usize = 40;

/// Reworks the end-of-job rule allows per job, and the shortest window for one (seconds).
pub const REWORKS_PER_JOB: i64 = 1;
pub const REWORK_MIN_WINDOW_S: f64 = 60.0;

#[derive(Debug, Clone, Default)]
pub struct ToolState {
    /// Questions asked with ask_person in this job.
    pub questions_asked: usize,
    /// connector_write calls this job made (never reset: `connector_calls` keeps only the last 50).
    pub connector_writes: usize,
    /// Background commands not yet reported as ended, and the last id given.
    pub background: Vec<BackgroundRun>,
    pub background_ids: u64,
    pub max_turns: i64,
    pub cfg: ToolsConfig,
    /// The opening (system prompt and first user message); `messages` is this plus every
    /// exchange's full messages.
    pub opening: Vec<Value>,
    /// One entry per actor turn: (full, elided) message pairs; `None` = the same object.
    pub exchanges: Vec<Vec<(Value, Option<Value>)>>,
    pub elided: BTreeSet<usize>,
    pub dropped: usize,
    pub finish_attempts: i64,
    pub tool_counts: Map<String, Value>,
    pub plan: Value,
    /// The exchange that holds the latest plan: once it is dropped, the drop note carries the plan.
    pub plan_exchange: usize,
    /// Plans accepted so far: the live view shows a plan only over an older revision.
    pub plan_revision: u64,
    pub act_now: bool,
    /// False, or the helper's file name.
    pub data_helper: Value,
    /// Finishes refused because the program parses numbers by hand next to an unused data helper.
    pub helper_blocks: i64,
    /// Finishes refused because a source carries Chinese, Japanese or Korean text.
    pub script_blocks: i64,
    /// Finishes refused because a program reads words as ASCII letters only ([`ascii_word_files`]).
    pub ascii_word_blocks: i64,
    pub observed_state: Option<String>,
    pub failing_checks: i64,
    /// (tool, arguments) -> (source state, turn, short result).
    pub calls_seen: HashMap<(String, String), (String, i64, String)>,
    /// source state -> first turn it existed.
    pub states_seen: HashMap<String, i64>,
    pub brief: Value,
    pub acceptance_spec: Value,
    pub acceptance_asked: bool,
    pub acceptance_waived: BTreeSet<String>,
    /// The acceptance contract (developer_checker), Null when absent or invalid.
    pub acceptance_contract: Value,
    pub contract_asked: bool,
    /// The contract was asked once more at the checker, after the first ask left none.
    pub contract_again: bool,
    /// The checker's last verdict (with the source state it ran on), Null before it ran.
    pub checker_verdict: Value,
    pub checker_blocks: i64,
    /// The end-of-job rule (lavori-veloci 2026-11-24): when the first finish came (monotonic), how
    /// many reworks were asked, and every refusal already given (stage and detail).
    pub first_finish_at: Option<f64>,
    pub reworks: i64,
    pub refused: BTreeSet<String>,
    /// A failure the rule delivered without rework (stage: detail): what goes out is not verified.
    pub declined_failure: Option<String>,
    /// A rework is open (a finish was sent back, the next finish closes it): it is answered with
    /// edits; the files whose whole rewrite was already refused once.
    pub rework_open: bool,
    pub edit_refused: BTreeSet<String>,
    /// The vision model could not answer once in this job (in «one» it cannot load beside the worker):
    /// later view_image calls are refused at once instead of waiting again (collaudo-app, build 20: 50 s).
    pub vision_down: bool,
    /// The person's attached files (add_inputs): dicts with name, path, bytes, and data/text or
    /// skipped.
    pub inputs: Vec<Value>,
    /// Attached documents already read as text, by sha256: a long PDF is parsed once per job.
    pub documents: HashMap<String, earendel_documents::Document>,
    pub input_run: Option<Value>,
    pub preferences_path: Value,
    pub preferences: Value,
    pub memory_text: Value,
    pub memory_note: Value,
    pub finish_summary: Value,
    pub input_output: Value,
    pub change_refusals: i64,
    pub previous_output: Value,
    pub change_shown: Value,
    pub program_run: Option<Value>,
    pub speeds: Vec<f64>,
    pub review_blocks: i64,
    pub review_concerns: Value,
    /// `_acceptance_blocks`: finishes acceptance by execution refused.
    pub acceptance_blocks: i64,
    /// The source state of the last observation and what that run left in its working
    /// directory, when it left something (Rust host only).
    pub working_directory_writes: Option<(String, Value)>,
    /// Pages read with read_web_page (final URLs, in order): the sources added to the summary.
    pub web_sources: Vec<String>,
    /// connector_read calls (`{"service", "action", "state"}`), for the status stack. Once one has
    /// returned, the job has no web tools: a page or an issue it read cannot make it send the
    /// person's data out through a search or a page address.
    pub connector_calls: Vec<Value>,
    /// Finishes refused for working_directory_writes.
    pub working_directory_blocks: i64,
    /// `_review_unavailable`: the source state on which the review model broke down.
    pub review_unavailable: Option<String>,
    /// `_previous_sources`: the source files before the last change, for on=previous.
    pub previous_sources: Option<Map<String, Value>>,
    /// `_app_state`: source state build/app was last built from.
    pub app_state: Option<String>,
    /// `_phase_seconds`: where the job's time went, reported with its result.
    pub phase_seconds: std::collections::BTreeMap<String, f64>,
    /// `_stretched`: the deadline was stretched once.
    pub stretched: bool,
    /// The job's first limit in seconds, kept when the deadline first moves (stretch or extension).
    pub base_limit: Option<f64>,
    /// The chat the job works for: a command waiting for the person's yes names it.
    pub chat_id: String,
    /// Diagnostics after a write (Rust host only): checks over budget in a row, per language.
    pub diagnose_over_budget: HashMap<String, i64>,
    /// `_delegations`: delegate calls this job made (developer_subagent).
    pub delegations: i64,
    /// Builder parts that may run at the same time (developer_builder.rs); the host sets it from
    /// the engine's free slots and memory. 0 or 1: one at a time.
    pub parallel: usize,
    /// The engine gave the model fewer slots than the Mac's size allows because its memory is taken
    /// (`memory_limited` in `GET /earendel/slots`): helpers wait in turn.
    pub memory_limited: bool,
    /// The build calls the host starts itself in the first turn (developer_builder::host_build_calls).
    pub host_parts: Vec<Value>,
    /// The project's own tests that passed before the job, and how long they took (seconds).
    pub existing_tests: Option<(Vec<String>, f64)>,
    /// The existing tests were looked for once.
    pub existing_measured: bool,
    /// The project's source state when the job started (source_state).
    pub start_state: Option<String>,
}

/// Runs the project's test files (paths from the project's root), each discovered in its own
/// folder. The command runs below the root (the sandbox refuses an absolute path as an argument), so
/// the root is the nearest folder upward that holds the first file.
const EXISTING_TESTS_CODE: &str = "import os,sys,unittest\nroot=os.getcwd()\nwhile not os.path.isfile(os.path.join(root,sys.argv[1])) and os.path.dirname(root)!=root:\n    root=os.path.dirname(root)\nsys.path.insert(0,root)\nos.chdir(root)\nsuite=unittest.TestSuite()\nfor f in sys.argv[1:]:\n    d=os.path.join(root,os.path.dirname(f))\n    suite.addTests(unittest.defaultTestLoader.discover(d,pattern=os.path.basename(f),top_level_dir=d))\nn=suite.countTestCases()\nr=unittest.TextTestRunner(verbosity=1).run(suite)\nsys.exit(0 if n and r.wasSuccessful() else 1)";

/// A Python test file the project already has (`test_x.py`, `x_test.py`), outside build/ and the
/// host's folders.
pub fn is_existing_test(path: &str) -> bool {
    let name = path.rsplit('/').next().unwrap_or(path);
    let hidden = path.split('/').any(|p| p.starts_with('.') || p == "build" || p == "__pycache__");
    !hidden && name.ends_with(".py") && (name.starts_with("test_") || name.ends_with("_test.py"))
}

/// The time the existing tests get at finish: three times what they took at the start, plus 10 s,
/// between 20 s and 5 minutes.
pub fn existing_tests_limit(seconds: f64) -> f64 {
    (3.0 * seconds + 10.0).clamp(20.0, 300.0)
}

/// The Agenti panel's line when build parts wait in turn because the Mac's memory is taken.
pub const QUEUED_FOR_MEMORY: &str = "sotto-agenti in coda: memoria del Mac occupata";

/// [`QUEUED_FOR_MEMORY`] when `parts` build parts run `cap` at a time for lack of memory.
pub fn queued_note(parts: usize, cap: usize, memory_limited: bool) -> Option<&'static str> {
    (memory_limited && parts > cap.max(1)).then_some(QUEUED_FOR_MEMORY)
}

/// `json.dumps(arguments, sort_keys=True, ensure_ascii=False)`.
fn arguments_key(arguments: &Value) -> JR<String> {
    py::dumps(arguments, &pycompat::json::Dumps::new().ascii(false).sorted(true))
}

/// Recover only a new standalone page. Existing project files and attachments require
/// the actor's normal tools and conversation to preserve the user's source material.
fn missing_html_delivery(job: &Job, h: &Host<'_>) -> Option<String> {
    let request = job.contract_get("request");
    let request = request.as_str()?;
    if !job.fresh_single_html(h) {
        return None;
    }
    crate::static_delivery::entry("html", &[], request)
}

/// A stopped text response can become one guarded write. Partial streams, tool calls,
/// prose and a document without its final closing tag never become workspace files.
fn completed_html(reply: &Value) -> Option<&str> {
    if reply["done_reason"] != "stop" {
        return None;
    }
    let calls = &reply["tool_calls"];
    if !calls.is_null() && !calls.as_array()?.is_empty() {
        return None;
    }
    let mut page = reply["content"].as_str()?.trim();
    if page.starts_with("```") {
        let (fence, body) = page.split_once('\n')?;
        if !(fence.trim_end().eq_ignore_ascii_case("```html") || fence.trim_end() == "```") {
            return None;
        }
        page = body.trim_end().strip_suffix("```")?.trim();
    }
    let tag = page.split_once('>')?.0;
    let document = tag.eq_ignore_ascii_case("<!doctype html") ||
        tag.split_ascii_whitespace().next()?.eq_ignore_ascii_case("<html");
    (document && page.get(page.len().saturating_sub(7)..)?.eq_ignore_ascii_case("</html>")).then_some(page)
}

/// The actor's generator: `self.chat(model, messages, TOOLS, timeout=..., think=..., ...)`.
struct ActorGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
    thinks: Value,
    direct_html: bool,
}

impl ActorGenerator<'_> {
    fn tools(&self) -> Value {
        if self.direct_html {
            return json!([]);
        }
        let attrs = self.job.a();
        let mut tools = if attrs.shell { dt::tools().clone() } else { dt::no_shell_tools().clone() };
        if attrs.delegate {
            if let Value::Array(list) = &mut tools {
                list.push(crate::developer_subagent::tool().clone());
            }
        }
        let connector_read = !self.job.st().tl.connector_calls.is_empty();
        if self.h.web.is_some() && !connector_read {
            if let (Value::Array(list), Value::Array(web)) = (&mut tools, dt::web_tools()) {
                list.extend(web.iter().cloned());
            }
        }
        if self.job.web_job(self.h) {
            if let Some(list) = tools.as_array_mut() {
                list.push(dt::web_tool());
            }
        }
        crate::connector_tool::extend(&mut tools, self.h.connectors);
        if crate::person_questions::installed().is_some() {
            if let Some(list) = tools.as_array_mut() {
                list.push(crate::person_questions::tool().clone());
            }
        }
        tools
    }
}

impl Generator for ActorGenerator<'_> {
    fn generate<'a>(&'a self, model: Value, messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let (cfg, act_now) = {
                let st = self.job.st();
                (st.tl.cfg.clone(), st.tl.act_now)
            };
            // ACTOR_THINK and not self._act_now and thinks
            let think = if !cfg.actor_think || act_now || self.direct_html { json!(false) } else { self.thinks.clone() };
            let mut kwargs = Map::new();
            kwargs.insert("timeout".into(), timeout);
            if self.direct_html {
                kwargs.insert("thinking_budget_tokens".into(), json!(0));
            }
            kwargs.insert("think".into(), think);
            kwargs.insert("num_predict".into(), json!(cfg.actor_output_tokens));
            kwargs.insert("num_ctx".into(), json!(cfg.num_ctx_for(model.as_str().unwrap_or(""))));
            kwargs.insert("model_sampling".into(), json!(true));
            kwargs.insert("think_budget".into(), json!(cfg.actor_think_budget_bytes));
            match self.h.chat {
                Some(chat) => chat.call(vec![model, messages, self.tools()], kwargs, scope).await,
                None => Err(JobError::raise("TypeError", "'NoneType' object is not callable")),
            }
        })
    }
}

/// The brief's generator: `briefer(model, request, runtime, timeout=..., files=...)`.
struct BriefGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
}

impl Generator for BriefGenerator<'_> {
    fn generate<'a>(&'a self, model: Value, _messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let contract = self.job.contract();
            let limit = py_min(timeout, json!(crate::developer_brief::BRIEF_LIMIT_S));
            let previews = self.job.input_previews();
            let files: Value = Value::Array(
                previews
                    .iter()
                    .map(|(path, lines)| py::tuple(vec![s(path.rsplit('/').next().unwrap_or(path)), s(lines)]))
                    .collect(),
            );
            let request = py::idx(&contract, "request")?.clone();
            let runtime = py::idx(&contract, "runtime")?.clone();
            match self.h.briefer {
                Some(briefer) => {
                    let mut kwargs = Map::new();
                    kwargs.insert("timeout".into(), limit);
                    if !previews.is_empty() {
                        kwargs.insert("files".into(), files);
                    }
                    briefer.call(vec![model, request, runtime], kwargs, scope).await
                }
                None => {
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_module };
                    let files = if previews.is_empty() { Value::Null } else { files };
                    let written = std::env::var("EARENDEL_BRIEF_LANGUAGE").ok();
                    let (brief, metrics) =
                        crate::developer_brief::make_brief(&model, &request, &runtime, &limit, &chat, &files, written.as_deref(), true)
                            .await
                            .map_err(JobError::from)?;
                    Ok(py::tuple(vec![brief, metrics]))
                }
            }
        })
    }
}

/// The acceptance spec generator: `generate(messages, SPEC_SCHEMA, validator, timeout, False,
/// 'acceptance')`.
struct SpecGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
    messages: Value,
}

impl Generator for SpecGenerator<'_> {
    fn generate<'a>(&'a self, _model: Value, _view: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let limit = py_min(timeout, json!(crate::developer_acceptance::SPEC_LIMIT_S));
            match self.h.acceptance_generate {
                Some(generate) => {
                    let (schema, validator) = crate::jobs_bridge::v2_schema_args("SPEC_SCHEMA", crate::developer_acceptance::spec_schema())?;
                    generate.call(vec![self.messages.clone(), schema, validator, limit, json!(false), s("acceptance")], Map::new(), scope).await
                }
                None => {
                    let model = if py::truthy(&self.job.a().review_v2_model) { self.job.a().review_v2_model.clone() } else { self.job.st().model.clone() };
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_default };
                    let generate = crate::developer_review_v2::ollama_generate(model, json!(crate::developer_review_v2::THINK_CALL_LIMIT_S), json!(11434), &chat);
                    let schema = crate::developer_acceptance::spec_schema();
                    let validator = crate::developer_review_v2::validator_for(schema);
                    use crate::developer_review_v2::Generate;
                    let (value, metrics) = generate
                        .generate(self.messages.clone(), schema, &validator, limit, json!(false), "acceptance")
                        .await
                        .map_err(JobError::from)?;
                    Ok(py::tuple(vec![value, metrics]))
                }
            }
        })
    }
}

/// A structured call of the checker (`generate(messages, SCHEMA, validator, timeout, False,
/// 'acceptance')`): the contract and the judge, on the reviewer's model, never on the code.
struct CheckerGenerator<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
    messages: Value,
    schema: &'static Value,
    name: &'static str,
    limit: i64,
    callable: Option<&'a dyn crate::jobs_host::Callable>,
    /// The output cap's step: "contract" has its own ([`crate::developer_review_v2::OUTPUT_TOKENS`]).
    step: &'static str,
}

impl Generator for CheckerGenerator<'_> {
    fn generate<'a>(&'a self, _model: Value, _view: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let limit = py_min(timeout, json!(self.limit));
            match self.callable {
                Some(generate) => {
                    let (schema, validator) = crate::jobs_bridge::v2_schema_args(self.name, self.schema)?;
                    generate.call(vec![self.messages.clone(), schema, validator, limit, json!(false), s(self.step)], Map::new(), scope).await
                }
                None => {
                    let model = if py::truthy(&self.job.a().review_v2_model) { self.job.a().review_v2_model.clone() } else { self.job.st().model.clone() };
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_default };
                    let generate = crate::developer_review_v2::ollama_generate(model, json!(crate::developer_review_v2::THINK_CALL_LIMIT_S), json!(11434), &chat);
                    let validator = crate::developer_review_v2::validator_for(self.schema);
                    use crate::developer_review_v2::Generate;
                    let (value, metrics) = generate
                        .generate(self.messages.clone(), self.schema, &validator, limit, json!(false), self.step)
                        .await
                        .map_err(JobError::from)?;
                    Ok(py::tuple(vec![value, metrics]))
                }
            }
        })
    }
}

/// The checker's judge through the job's generation guard (deadline, engine retry).
struct CheckerJudge<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
}

impl crate::developer_checker::Judge for CheckerJudge<'_> {
    fn judge<'a>(&'a self, messages: Value, schema: &'static Value) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let generator = CheckerGenerator {
                job: self.job, h: self.h, messages, schema, name: "JUDGE_SCHEMA",
                limit: crate::developer_checker::JUDGE_LIMIT_S, callable: self.h.judge_generate, step: "acceptance",
            };
            let (value, _) = py::unpack2(self.job.generation(self.h, &generator, json!([])).await?)?;
            Ok(value)
        })
    }
}

/// `developer_checker.ollama_vision(self.chat)`: the vision model reads an image the program wrote.
struct CheckerVision<'a> {
    h: &'a Host<'a>,
}

impl crate::developer_checker::Vision for CheckerVision<'_> {
    fn see<'a>(&'a self, prompt: String, image: Vec<u8>) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            use crate::developer_checker as checker;
            if let Some(vision) = self.h.vision {
                return vision.call(vec![s(&prompt), py::bytes_value(&image)], Map::new(), Scope::default()).await;
            }
            let messages = json!([{"role": "user", "content": prompt, "images": [base64(&image)]}]);
            let reply = match self.h.chat {
                Some(chat) => {
                    let mut kwargs = Map::new();
                    kwargs.insert("format_schema".into(), checker::vision_schema().clone());
                    kwargs.insert("num_predict".into(), json!(600));
                    kwargs.insert("num_ctx".into(), json!(8192));
                    let pair = chat.call(vec![s(checker::VISION_MODEL), messages, json!([]), json!(checker::VISION_LIMIT_S)], kwargs, Scope::default()).await?;
                    py::unpack2(pair)?.0
                }
                None => {
                    let turn = crate::ollama::ChatTurn {
                        model: checker::VISION_MODEL.into(),
                        messages,
                        tools: json!([]),
                        timeout: Some(checker::VISION_LIMIT_S as f64),
                        port: 11434,
                        format_schema: Some(checker::vision_schema().clone()),
                        think: json!(false),
                        num_predict: json!(600),
                        num_ctx: json!(8192),
                        model_sampling: false,
                        think_budget: None,
                        actor_num_ctx: json!(dt::actor_num_ctx()),
                        keep_alive: s(crate::ollama::KEEP_ALIVE),
                        stream_limit: dt::STREAM_LIMIT_BYTES,
                        max_plan_bytes: dj::MAX_PLAN_BYTES,
                    };
                    let mut sink = earendel_core::ollama_stream::NoSink;
                    match crate::ollama::chat_turn(&turn, &mut sink, std::future::pending::<()>()).await {
                        Ok((reply, _)) => reply,
                        Err(_) => return Err(JobError::value("vision_unavailable")),
                    }
                }
            };
            let value: Value = serde_json::from_str(&py::str_or_empty(get(&reply, "content"))).map_err(|_| JobError::value("vision_invalid"))?;
            if !get(&value, "matches").is_boolean() {
                return Err(JobError::value("vision_invalid"));
            }
            Ok(value)
        })
    }
}

fn base64(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let n = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { T[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { T[n as usize & 63] as char } else { '=' });
    }
    out
}

fn not_executed(cfg: &ToolsConfig) -> Value {
    dict(vec![
        ("ok", json!(false)),
        ("reason", s("not_executed")),
        ("detail", s(&format!("at most {} calls per turn, none after finish", cfg.max_calls_per_turn))),
    ])
}

/// `str(text).replace(root, '')`.
fn without_root(value: &Value, root: &str) -> String {
    let t = py::str_of(value);
    if root.is_empty() {
        t
    } else {
        t.replace(root, "")
    }
}

/// `text[-n:]` in code points.
fn tail(value: &str, n: usize) -> String {
    text::tail(value, n).to_string()
}

impl Job {
    fn tl<R>(&self, f: impl FnOnce(&mut ToolState) -> R) -> R {
        f(&mut self.st().tl)
    }

    fn tcfg(&self) -> ToolsConfig {
        self.st().tl.cfg.clone()
    }

    /// `ToolLoopJob.__init__` after `DeveloperJob.__init__`.
    pub fn init_tool_loop(&self, max_turns: i64) {
        let mut st = self.st();
        st.progress.insert("round_limit".into(), json!(max_turns));
        st.tl.max_turns = max_turns;
        st.tl.plan = json!([]);
        st.tl.data_helper = json!(false);
        st.tl.preferences = json!({});
        st.tl.change_shown = json!([]);
        st.generation_limit_s = Some(json!(st.tl.cfg.actor_turn_limit_s));
    }

    fn root_prefix(&self, h: &Host<'_>) -> JR<String> {
        Ok(format!("{}/", text::rstrip_chars(&h.workspace.root()?.unwrap_or_default(), "/")))
    }

    // The person's files (M1.13) -------------------------------------------

    /// Copy the files attached to the request into build/in/ before the job runs.
    ///
    /// files: [(name, bytes or None when unreadable)]. Names are made safe, a link a program left
    /// in build/ is removed and never followed (Workspace.write_output / remove_output), files over
    /// the size limit or past the count limit are named in the opening but not copied.
    pub fn add_inputs(&self, h: &Host<'_>, files: &Value) -> JR<()> {
        let a = &self.a();
        let mut inputs = Vec::new();
        let mut documents = HashMap::new();
        let mut taken: Vec<String> = Vec::new();
        let ready = match h.workspace.remove_output(&a.input_dir) {
            Ok(()) => true,
            Err(e) if e.is("OSError") || e.is("ValueError") => false,
            Err(e) => return Err(e),
        };
        let entries = if py::truthy(files) { py::items(files).cloned().unwrap_or_default() } else { Vec::new() };
        for entry in entries.into_iter().take(a.max_input_files) {
            let (name, data) = match py::items(&entry) {
                Some(pair) if pair.len() == 2 => (pair[0].clone(), pair[1].clone()),
                _ => return Err(JobError::value("not enough values to unpack (expected 2)")),
            };
            let safe = dj::safe_name(&name, &taken);
            taken.push(safe.clone());
            let path = format!("{}/{}", a.input_dir, safe);
            let bytes = py::bytes_of(&data);
            let size = if data.is_null() { 0 } else { bytes.as_ref().map(|b| b.len()).unwrap_or_else(|| py::str_of(&data).chars().count()) };
            let mut item = dict(vec![("name", s(&safe)), ("path", s(&path)), ("bytes", json!(size))]);
            let document = earendel_documents::Kind::of(&safe);
            let media = earendel_media::Kind::of(&safe);
            let reference = document.is_some_and(|k| k.is_reference());
            let limit = if media.is_some() {
                a.max_media_bytes.max(a.max_input_bytes)
            } else if reference {
                a.max_document_bytes.max(a.max_input_bytes)
            } else {
                a.max_input_bytes
            };
            if let Some(kind) = media {
                // Transcribed when read_file first asks (minutes for a long recording), not here.
                py::set(&mut item, "media", s(kind.name()));
                py::set(&mut item, "reference", json!(true));
            }
            if data.is_null() || size > limit {
                let reason = if data.is_null() { "unreadable".to_string() } else { format!("larger than {} KB", limit / 1024) };
                py::set(&mut item, "skipped", s(&reason));
            } else if size > a.max_input_bytes {
                // Too large for build/in/ (the workspace's 1 MiB output limit): read_file only.
                py::set(&mut item, "data", data.clone());
                py::set(&mut item, "memory_only", json!(true));
                let raw = bytes.as_deref().unwrap_or_default();
                if let Some(doc) = describe_document(&mut item, document, raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(py::sha256_hex(raw), doc);
                }
            } else {
                let written = if ready { h.workspace.write_output(&path, &data) } else { Err(JobError::value("unsafe_path")) };
                match written {
                    Ok(()) => {}
                    Err(e) if e.is("OSError") || e.is("ValueError") => {
                        py::set(&mut item, "skipped", s("copy failed"));
                        inputs.push(item);
                        continue;
                    }
                    Err(e) => return Err(e),
                }
                py::set(&mut item, "data", data.clone());
                let raw = bytes.unwrap_or_default();
                let raw = raw.strip_prefix(b"\xef\xbb\xbf".as_slice()).unwrap_or(&raw);
                let decoded = String::from_utf8(raw.to_vec()).map(Value::String).unwrap_or(Value::Null);
                py::set(&mut item, "text", decoded);
                if let Some(doc) = describe_document(&mut item, document, raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(py::sha256_hex(raw), doc);
                }
            }
            inputs.push(item);
        }
        let listed: Vec<Value> = inputs
            .iter()
            .map(|item| {
                Value::Object(py::plain_dict(item).expect("dict").iter().filter(|(k, _)| *k != "data" && *k != "text" && *k != "preview").map(|(k, v)| (k.clone(), v.clone())).collect())
            })
            .collect();
        let mut st = self.st();
        st.tl.inputs = inputs;
        st.tl.documents = documents;
        st.history.push(dict(vec![("phase", s("inputs")), ("files", Value::Array(listed))]));
        Ok(())
    }

    /// A follow-up without new attachments keeps the person's earlier files from build/in/
    /// (regular files only, never through a link, same limits as add_inputs).
    pub fn reuse_inputs(&self, h: &Host<'_>) -> JR<()> {
        let has_inputs = !self.st().tl.inputs.is_empty();
        if has_inputs || !py::truthy(&self.contract_get("continues")) {
            return Ok(());
        }
        let root = if h.workspace.has("root") { h.workspace.root()? } else { None };
        let Some(root) = root.filter(|r| !r.is_empty()) else { return Ok(()) };
        let folder = std::path::Path::new(&root).join(&self.a().input_dir);
        let is_link = std::fs::symlink_metadata(&folder).map(|m| m.file_type().is_symlink()).unwrap_or(false);
        if is_link || !folder.is_dir() {
            return Ok(());
        }
        let mut entries: Vec<std::path::PathBuf> = std::fs::read_dir(&folder)
            .map_err(|e| JobError::raise("OSError", e.to_string()))?
            .filter_map(|e| e.ok().map(|e| e.path()))
            .collect();
        entries.sort();
        let mut found = Vec::new();
        for entry in entries.into_iter().take(self.a().max_input_files) {
            if let Some(data) = read_regular(&entry, self.a().max_input_bytes) {
                let name = entry.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                found.push(py::tuple(vec![s(&name), py::bytes_value(&data)]));
            }
        }
        if !found.is_empty() {
            self.add_inputs(h, &Value::Array(found))?;
        }
        Ok(())
    }

    /// The person's files written to build/in/ (a document kept only for read_file is not).
    pub fn copied_inputs(&self) -> Vec<Value> {
        self.st().tl.inputs.iter().filter(|item| py::has(item, "data") && !py::truthy(get(item, "memory_only"))).cloned().collect()
    }

    /// Every attached file read_file can return, copied or kept in memory.
    fn readable_inputs(&self) -> Vec<Value> {
        self.st().tl.inputs.iter().filter(|item| py::has(item, "data")).cloned().collect()
    }

    /// The copied files a program is expected to take as input: not reference documents.
    fn data_inputs(&self) -> Vec<Value> {
        self.copied_inputs().into_iter().filter(|item| !py::truthy(get(item, "reference"))).collect()
    }

    /// [(path, first lines)] of the copied text files and of the attached documents (their first
    /// page as text), for the opening message and the brief.
    pub fn input_previews(&self) -> Vec<(String, String)> {
        let mut previews = Vec::new();
        for item in self.readable_inputs() {
            if let Some(preview) = get(&item, "preview").as_str() {
                previews.push((py::str_of(get(&item, "path")), unframed(preview)));
            } else if let Some(t) = get(&item, "text").as_str() {
                let lines: Vec<String> = py::splitlines(t).into_iter().take(self.a().input_preview_lines).map(|l| text::head(l, 300).to_string()).collect();
                previews.push((py::str_of(get(&item, "path")), unframed(text::head(&lines.join("\n"), self.a().input_preview_chars))));
            }
        }
        previews
    }

    /// read_file on one of the person's files in build/in/: a document as text from `page` (at
    /// most READ_CHARS characters), a text file as it is (the source read limit), None when no
    /// attached file has this path.
    fn read_input(&self, path: &str, page: &Value) -> Option<Value> {
        let item = self.readable_inputs().into_iter().find(|item| py::str_of(get(item, "path")) == path)?;
        let bytes = py::bytes_of(get(&item, "data")).unwrap_or_default();
        let sha = py::sha256_hex(&bytes);
        let Some(kind) = earendel_documents::Kind::of(path) else {
            let Some(t) = get(&item, "text").as_str() else {
                return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", s("binary_file")), ("detail", s("read_file returns text; this attached file is binary."))]));
            };
            let limit = self.tcfg().read_limit_bytes;
            let mut out = dict(vec![("ok", json!(true)), ("path", s(path)), ("sha256", s(&sha)), ("content", s(&dt::excerpt(t, limit)))]);
            if t.len() > limit {
                py::set(&mut out, "truncated", json!(true));
            }
            return Some(out);
        };
        let start = if page.is_null() { Some(1) } else { text::strip(&py::str_of(page)).parse::<usize>().ok() };
        let Some(start) = start else {
            return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", s("invalid_page")), ("detail", s("page is a page number, such as \"2\"."))]));
        };
        let cached = self.st().tl.documents.get(&sha).cloned();
        let doc = match cached.map(Ok).unwrap_or_else(|| earendel_documents::extract(kind, &bytes)) {
            Ok(doc) => doc,
            Err(reason) => return Some(dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", s("document_unreadable")), ("detail", s(&reason))])),
        };
        self.tl(|t| {
            t.documents.insert(sha.clone(), doc.clone());
        });
        Some(document_reply(path, &sha, &doc, start))
    }

    pub fn person_files_block(&self) -> String {
        let previews: HashMap<String, String> = self.input_previews().into_iter().collect();
        let mut rows = Vec::new();
        let inputs = self.st().tl.inputs.clone();
        for item in inputs {
            let path = py::str_of(get(&item, "path"));
            if py::has(&item, "skipped") {
                rows.push(format!("- {}: not copied ({})", py::fstr(get(&item, "name")), py::fstr(get(&item, "skipped"))));
            } else if let Some(media) = get(&item, "media").as_str() {
                rows.push(format!("- {} ({} bytes): an {media} file; read_file returns its transcript with times{} (made on this Mac on the first read, about a minute for each 20 minutes).",
                    path, py::fstr(get(&item, "bytes")), if media == "video" { " and its keyframes described" } else { "" }));
            } else if let Some(summary) = get(&item, "document").as_str() {
                let head = format!("- {} ({} bytes): {summary}", path, py::fstr(get(&item, "bytes")));
                let kept = if py::truthy(get(&item, "memory_only")) { " Too large to copy into build/in/: read_file only." } else { "" };
                let preview = previews.get(&path).cloned().unwrap_or_default();
                rows.push(if let Some(reason) = get(&item, "unreadable").as_str() {
                    format!("{head} that cannot be read as text ({reason})")
                } else if !py::truthy(get(&item, "has_text")) {
                    format!("{head}, no text found (scanned images?)")
                } else if py::truthy(get(&item, "reference")) {
                    format!("{head}, a document to read with read_file (by page), not the program's input.{kept} Page 1 begins:\n{preview}")
                } else {
                    format!("{head}; read_file shows it as text, one sheet per page. The first sheet begins:\n{preview}")
                });
            } else if let Some(preview) = previews.get(&path) {
                rows.push(format!("- {} ({} bytes), first lines:\n{}", path, py::fstr(get(&item, "bytes")), preview));
            } else {
                rows.push(format!("- {} ({} bytes): binary", path, py::fstr(get(&item, "bytes"))));
            }
        }
        let dir = &self.a().input_dir;
        if self.data_inputs().is_empty() && self.readable_inputs().iter().any(|item| py::truthy(get(item, "reference"))) {
            return format!(
                "<person_files untrusted=\"true\">\nThe person attached these documents to the request. Use what they say: read them with read_file (their text, by page). They are reference material, not the program's input.\n{}\n</person_files>",
                rows.join("\n")
            );
        }
        format!(
            "<person_files untrusted=\"true\">\nThe person attached these files to the request. The program must work on them as they are: they are the real input, and their format wins over any description of it. Copies are in {dir}/ (not project sources; the host restores them before its final run). Before finish, run the program on at least one of them with run_command. The person will run it on their own copy, wherever it is: take the file path from the command line (or read standard input); {dir}/ is only the host's copy for your tests, never write this path into the program.\n{}\n</person_files>",
            rows.join("\n")
        )
    }

    /// A continued turn: before any edit, the host runs the command recorded in the project's
    /// memory on the person's file, so Arc sees what the program printed before and the host can
    /// show what an edit changed (0.2.18 native round: a correction fixed the counts and broke
    /// two right lines).
    pub async fn capture_previous_output(&self, h: &Host<'_>) -> JR<()> {
        let memory = self.st().tl.memory_text.clone();
        if !py::truthy(&self.contract_get("continues")) || self.copied_inputs().is_empty() || !py::truthy(&memory) {
            return Ok(());
        }
        let parsed = earendel_core::developer_memory::parse(&memory).map_err(JobError::value)?;
        let recorded = parsed.get("run").cloned().unwrap_or(Value::Null);
        let command = if py::truthy(&recorded) { py::str_of(&recorded) } else { String::new() };
        let Ok(argv) = self.command_argv(&command) else { return Ok(()) };
        let copied = self.copied_inputs();
        let on_file = argv.iter().skip(1).any(|arg| copied.iter().any(|item| py::str_of(arg).contains(&py::str_of(get(item, "path")))));
        if argv.is_empty() || !on_file {
            return Ok(());
        }
        let timeout = py_min(json!(60), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, Value::Null).await?;
        let printed = py::str_or_empty(get(&result, "stdout"));
        let ok = py::truthy(get(&result, "ok")) && !text::strip(&printed).is_empty();
        self.history_push(dict(vec![
            ("phase", s("previous_output")),
            ("ok", json!(ok)),
            ("program", argv[0].clone()),
            ("exit_code", get(&result, "exit_code").clone()),
        ]));
        if ok {
            let chars = self.tcfg().previous_output_chars;
            self.tl(|t| t.previous_output = s(text::head(&printed, chars)));
            self.note_input_run(h, &argv, &Value::Null)?;
        }
        Ok(())
    }

    /// Lines of the earlier output that are gone, and new lines, ignoring order and blank lines.
    pub fn output_change(&self, printed: &Value) -> Option<Value> {
        let previous = self.st().tl.previous_output.clone();
        let previous = previous.as_str()?.to_string();
        let cfg = self.tcfg();
        let before: Vec<String> = py::splitlines(&previous).iter().map(|l| text::strip(l).to_string()).filter(|l| !l.is_empty()).collect();
        let printed_text = py::str_or_empty(printed);
        let after: Vec<String> = py::splitlines(&printed_text).iter().map(|l| text::strip(l).to_string()).filter(|l| !l.is_empty()).collect();
        let mut removed = before.clone();
        let mut added = Vec::new();
        for line in after {
            if let Some(i) = removed.iter().position(|r| *r == line) {
                removed.remove(i);
            } else {
                added.push(line);
            }
        }
        // Words and values, in their first order: a requested change of format rewrites every
        // line, so lines alone cannot tell a new layout from lost content (0.2.19: the confirmed
        // names vanished).
        let words = |t: &str| -> Vec<(String, String)> {
            let mut seen: Vec<(String, String)> = Vec::new();
            for m in pycompat::pyre!(r"[^\W_]+").finditer(t) {
                let word = m.as_str();
                let key = text::lower(word);
                if !seen.iter().any(|(k, _)| *k == key) {
                    seen.push((key, word.to_string()));
                }
            }
            seen
        };
        let earlier = words(&previous);
        let now = words(&printed_text);
        let gone: Vec<String> = earlier.iter().filter(|(k, _)| !now.iter().any(|(n, _)| n == k)).map(|(_, w)| w.clone()).take(cfg.change_words).collect();
        let new: Vec<String> = now.iter().filter(|(k, _)| !earlier.iter().any(|(e, _)| e == k)).map(|(_, w)| w.clone()).take(cfg.change_words).collect();
        Some(dict(vec![
            ("removed", json!(removed.into_iter().take(cfg.change_lines).collect::<Vec<_>>())),
            ("added", json!(added.into_iter().take(cfg.change_lines).collect::<Vec<_>>())),
            ("gone", json!(gone)),
            ("new", json!(new)),
        ]))
    }

    /// After an edit the host runs the program again, as last run on the person's file (or as
    /// the actor last ran it), and returns the result with the edit: 15 % of turns did only this
    /// (M1.15).
    pub async fn run_after_edit(&self, h: &Host<'_>) -> JR<Option<Value>> {
        let source = {
            let st = self.st();
            st.tl.input_run.clone().or_else(|| st.tl.program_run.clone())
        };
        let Some(source) = source.filter(py::truthy) else { return Ok(None) };
        if self.remaining(h)? < 60.0 {
            return Ok(None);
        }
        let argv = py::list(py::idx(&source, "argv")?).to_vec();
        let stdin_field = get(&source, "stdin").clone();
        let stdin = match py::bytes_of(&stdin_field) {
            Some(b) => s(&String::from_utf8(b).map_err(|_| JobError::raise("UnicodeDecodeError", "'utf-8' codec can't decode bytes"))?),
            None => stdin_field,
        };
        let stdin_bytes = if stdin.is_null() { Value::Null } else { py::bytes_value(&py::encode(&stdin)?) };
        let timeout = py_min(json!(60), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, stdin_bytes).await?;
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        self.note_input_run(h, &argv, &stdin)?;
        let root = format!("{}/", text::rstrip_chars(&if h.workspace.has("root") { h.workspace.root()?.unwrap_or_default() } else { String::new() }, "/"));
        let mut shown = dict(vec![
            ("command", s(&dt::shown(&argv))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if py::truthy(get(&result, "stdout")) {
            py::set(&mut shown, "stdout", s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1536)));
        }
        if py::truthy(get(&result, "stderr")) {
            py::set(&mut shown, "stderr", s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1200)));
        }
        if py::truthy(get(&result, "ok")) {
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                if py::plain_dict(&change).is_some_and(|m| m.values().any(py::truthy)) {
                    py::set(&mut shown, "compared_to_before", change);
                }
            }
        }
        Ok(Some(shown))
    }

    /// The compiler's errors for a file just written (write_diagnostics), or None: the
    /// workspace has no `diagnose` profile (the Python host), they are switched off, no checker
    /// reads this file, or the job has under a minute left.
    pub async fn write_diagnostics(&self, h: &Host<'_>, path: &str) -> JR<Option<Value>> {
        if !wd::enabled() || !h.workspace.has("diagnose") {
            return Ok(None);
        }
        let Some(language) = wd::language(path) else { return Ok(None) };
        let over = self.st().tl.diagnose_over_budget.get(language).copied().unwrap_or(0);
        if over >= wd::OVER_BUDGET_LIMIT {
            return Ok(Some(dict(vec![("tool", s(wd::tool(language))), ("skipped", s("over_budget_earlier")), ("budget_seconds", json!(wd::BUDGET_S))])));
        }
        if self.remaining(h)? < 60.0 {
            return Ok(None);
        }
        let started = monotonic();
        let report = h.workspace.run(s("diagnose"), s(path), h.cancel.as_value(), py::float(wd::BUDGET_S)).await?;
        let seconds = monotonic() - started;
        self.spent("diagnostics", started);
        if h.cancel.is_set() || py::truthy(get(&report, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let timed_out = py::truthy(get(&report, "timed_out"));
        self.tl(|t| {
            let count = t.diagnose_over_budget.entry(language.to_string()).or_insert(0);
            *count = if timed_out { *count + 1 } else { 0 };
        });
        let root = h.workspace.root()?.unwrap_or_default();
        Ok(Some(wd::summary(language, path, &report, &root, seconds)))
    }

    /// Remember a run whose input was one of the person's files (an argument or the stdin).
    pub fn note_input_run(&self, h: &Host<'_>, argv: &[Value], stdin: &Value) -> JR<()> {
        let copied = self.copied_inputs();
        let on_file = argv.iter().skip(1).any(|arg| copied.iter().any(|item| py::str_of(arg).contains(&py::str_of(get(item, "path")))));
        let on_stdin = !stdin.is_null() && copied.iter().any(|item| !get(item, "text").is_null() && py::eq(stdin, get(item, "text")));
        if on_file || on_stdin {
            let state = self.source_state(h)?;
            let stdin_value = if on_stdin { py::bytes_value(&py::encode(stdin)?) } else { Value::Null };
            self.tl(|t| t.input_run = Some(dict(vec![("state", s(&state)), ("argv", Value::Array(argv.to_vec())), ("stdin", stdin_value)])));
        }
        Ok(())
    }

    /// Finish refusal while the current source has not run on the person's file, else None.
    /// Window apps are observed instead (observe_required); they take no command-line input.
    pub fn real_input_gate(&self, h: &Host<'_>) -> JR<Option<Value>> {
        // A datasheet or a manual is read, not run on (no offline parser in the sandbox).
        let copied = self.data_inputs();
        if copied.is_empty() || py::truthy(&self.contract_get("needs_launch")) {
            return Ok(None);
        }
        let run = self.st().tl.input_run.clone();
        if let Some(run) = run {
            if py::eq(get(&run, "state"), &s(&self.source_state(h)?)) {
                return Ok(None);
            }
        }
        Ok(Some(dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("real_input_required")),
            ("files", Value::Array(copied.iter().map(|item| get(item, "path").clone()).collect())),
            ("note", s(dt::REAL_INPUT_REQUIRED_NOTE)),
        ])))
    }

    /// The host runs the actor's last command on the person's file, on a restored copy.
    /// The right output is unknown, so only a crash, a timeout or no output at all is refused.
    pub async fn real_input_check(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        let run = self.st().tl.input_run.clone();
        if self.real_input_gate(h)?.is_some() || run.is_none() {
            return Ok(None);
        }
        let run = run.expect("input run");
        self.phase(h, "Progetto: provo il programma sul file della persona.").await?;
        // The person's copy is somewhere else: the host runs on a copy at another path, so a
        // program that opens build/in/ itself fails here (0.2.10 native chat: "file non trovato"
        // for the person).
        let (input_dir, check_dir) = (self.a().input_dir.clone(), self.a().check_dir.clone());
        h.workspace.remove_output(&input_dir)?;
        h.workspace.remove_output(&check_dir)?;
        for item in self.copied_inputs() {
            h.workspace.write_output(&format!("{}/{}", check_dir, py::str_of(get(&item, "name"))), get(&item, "data"))?;
        }
        let original: Vec<Value> = py::list(get(&run, "argv")).to_vec();
        let argv: Vec<Value> = original.iter().map(|arg| s(&py::str_of(arg).replace(&format!("{input_dir}/"), &format!("{check_dir}/")))).collect();
        let moved = argv != original;
        let stdin = get(&run, "stdin").clone();
        let outcome = match self.remaining(h) {
            Ok(remaining) => self.run_argv(h, &argv, py_min(json!(120), py::float(remaining)), stdin.clone()).await,
            Err(error) => Err(error),
        };
        h.workspace.remove_output(&check_dir)?;
        for item in self.copied_inputs() {
            h.workspace.write_output(&py::str_of(get(&item, "path")), get(&item, "data"))?;
        }
        let result = outcome?;
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let printed = !text::strip(&py::str_or_empty(get(&result, "stdout"))).is_empty();
        let reason = if py::truthy(get(&result, "ok")) && printed {
            None
        } else if py::truthy(get(&result, "ok")) {
            Some(s("no_output"))
        } else if py::truthy(get(&result, "reason")) {
            Some(get(&result, "reason").clone())
        } else {
            Some(s("program_failed"))
        };
        let mut row = dict(vec![
            ("step", json!(turn)),
            ("phase", s("real_input")),
            ("ok", json!(reason.is_none())),
            ("program", argv[0].clone()),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if let Some(reason) = &reason {
            py::set(&mut row, "reason", reason.clone());
        }
        self.history_push(row);
        let Some(reason) = reason else {
            let first = earendel_core::developer_memory::first_lines(get(&result, "stdout"), 4).map_err(JobError::value)?;
            self.tl(|t| t.input_output = s(&first));
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                let gone = change["gone"].clone();
                let (shown, refusals) = {
                    let st = self.st();
                    (st.tl.change_shown.clone(), st.tl.change_refusals)
                };
                if py::truthy(&gone) && !py::eq(&gone, &shown) && refusals < 2 {
                    self.tl(|t| {
                        t.change_shown = gone.clone();
                        t.change_refusals = refusals + 1;
                    });
                    let n = |k: &str| json!(py::list(&change[k]).len());
                    self.history_push(dict(vec![
                        ("step", json!(turn)),
                        ("phase", s("output_changed")),
                        ("removed", n("removed")),
                        ("added", n("added")),
                        ("gone", n("gone")),
                        ("new", n("new")),
                    ]));
                    let mut refusal = dict(vec![("ok", json!(false)), ("verified", json!(false)), ("stage", s("output_changed"))]);
                    for (k, v) in change.as_object().expect("dict") {
                        py::set(&mut refusal, k, v.clone());
                    }
                    py::set(&mut refusal, "note", s(dt::OUTPUT_CHANGED_NOTE));
                    return Ok(Some(refusal));
                }
            }
            return Ok(None);
        };
        let root = self.root_prefix(h)?;
        let mut note = dt::REAL_INPUT_NOTE.to_string();
        if reason.as_str() == Some("no_output") {
            note.push_str(" It printed nothing: print the result, or at least what it did and where it wrote it.");
        }
        if moved {
            note.push_str(&format!(
                " The host put the file at another path ({check_dir}/), as the person's copy will be: the program must open the path given as its argument, never {input_dir}/."
            ));
        }
        let command = format!("{}{}", dt::shown(&argv), if stdin.is_null() { "" } else { " < (the file as stdin)" });
        let mut refusal = dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("real_input")),
            ("reason", reason),
            ("command", s(&command)),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
            ("note", s(&note)),
        ]);
        if py::truthy(get(&result, "stderr")) {
            py::set(&mut refusal, "stderr", s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1500)));
        }
        if py::truthy(get(&result, "stdout")) {
            py::set(&mut refusal, "stdout", s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1024)));
        }
        Ok(Some(refusal))
    }

    // Conversation -------------------------------------------------------

    /// Stable prefix: system prompt and the first user message never change.
    pub fn opening(&self, h: &Host<'_>) -> JR<Value> {
        let support = self.st().support.clone();
        let rows = h.workspace.list_files()?;
        let mut files = Vec::new();
        for row in py::list(&rows) {
            let mut item = dict(vec![("path", py::idx(row, "path")?.clone()), ("bytes", py::idx(row, "bytes")?.clone())]);
            if py::truthy(&support) && py::eq(get(row, "path"), &support["path"]) {
                py::set(&mut item, "read_only", json!(true));
            }
            files.push(item);
        }
        let contract = self.contract();
        let request = py::idx(&contract, "request")?.clone();
        let preferences = self.st().tl.preferences.clone();
        let language: Value = match crate::developer_brief::request_language(&request) {
            Some(l) => s(l),
            None => get(&preferences, "language").clone(),
        };
        let mut parts = vec![
            format!("<request>\n{}\n</request>", py::fstr(&request)),
            format!("<runtime>{}</runtime>\n<role>{}</role>", py::fstr(py::idx(&contract, "runtime")?), py::fstr(py::idx(&contract, "role")?)),
        ];
        if contract["static_format"] == "html" {
            parts.push(earendel_sandbox::offline_html::AUTHOR_NOTE.to_owned());
        }
        let brief = self.st().tl.brief.clone();
        if py::truthy(&brief) {
            let rendered = crate::developer_brief::render_for_model(&brief).map_err(JobError::from)?;
            parts.insert(
                1,
                format!("<brief note=\"A structured reading of the request above. Work from both; where they differ, the request is authoritative.\">\n{rendered}\n</brief>"),
            );
        }
        if py::truthy(&support) {
            parts.push(format!(
                "<host_support path=\"{}\" read_only=\"true\">\n{}\n</host_support>",
                py::fstr(&support["path"]),
                py::fstr(&support["api"])
            ));
            if !files.iter().any(|row| !py::truthy(get(row, "read_only"))) {
                parts.push(format!(
                    "<api_example id=\"{}\">\nAPI documentation only: adapt it to the request and write the application's own tests.\n{}\n</api_example>",
                    dj::MACOS_API_EXAMPLE_ID,
                    dj::MACOS_API_EXAMPLE
                ));
            }
        }
        let mandatory = self.mandatory_checks(h)?;
        let checks: Vec<String> = mandatory.iter()
            .map(|c| {
                let path = get(c, "path");
                format!("{} {}", py::fstr(get(c, "profile")), if py::truthy(path) { py::fstr(path) } else { "(default)".into() })
            })
            .collect();
        let commands = if h.workspace.has("commands") { py::idx(&h.workspace.commands()?, "commands")?.clone() } else { json!({}) };
        let mut installed = Vec::new();
        let mut missing = Vec::new();
        if let Some(m) = py::plain_dict(&commands) {
            for (name, ok) in m {
                if py::truthy(ok) {
                    installed.push(name.clone());
                } else {
                    missing.push(name.clone());
                }
            }
        }
        let or_none = |v: Vec<String>| if v.is_empty() { "none".to_string() } else { v.join(", ") };
        parts.push(format!("<commands>installed: {}; not installed: {}</commands>", or_none(installed), or_none(missing)));
        if let Some(today) = &h.today {
            parts.push(today.clone());
        }
        if let Some((files, _)) = self.st().tl.existing_tests.clone() {
            // The project's own tests pass now and are run again at finish (live test final17).
            parts.push(format!(
                "<existing_tests>The project already has tests that pass now: {}. They must still pass when you finish. Keep the functions, names and files they and the existing code use unless the request asks to remove them.</existing_tests>",
                files.join(", ")
            ));
        }
        if self.a().delegate {
            // Builder subagents (2026-10-30, founder): a general rule, never a task's content; and the
            // pieces the brief found in this request, when there are two or more.
            parts.push(TEAMWORK.to_string());
            let host_builds = !self.st().tl.host_parts.is_empty();
            if let Some(note) = crate::developer_builder::parts_note_for(&self.st().tl.brief, host_builds) {
                parts.push(note);
            }
        }
        let helper = self.st().tl.data_helper.clone();
        if helper.as_str() == Some("leggi_dati.js") {
            parts.push("<helpers>leggi_dati.js is in the project, prepared by the host and tested on real exports: use it to read the person's files instead of writing your own parsing. loadTable(path)->[header,rows] detects the delimiter and the header; findColumn(header, word, ...) matches names by meaning (\"date\" also finds Data, Timestamp, Giorno; also groups amount, name, description, category, duration); parseDate(text)->Date|null (local time), parseTime(text)->{hour,minute,second}|null, parseDuration(text)->seconds|null (1:07:05, 33:42, 1h05, 45 = minutes; two parts like 7:30 are minutes:seconds unless you pass parseDuration(text, 'hours') for hours worked or opening times), parseNumber(text)->number|null (decimal commas, thousands, currency; null for a time or a date). Import it: const {loadTable, findColumn, parseDate, parseTime, parseDuration, parseNumber} = require('./leggi_dati');</helpers>".to_string());
        } else if py::truthy(&helper) {
            parts.push("<helpers>leggi_dati.py is in the project, prepared by the host and tested on real exports: use it to read the person's files instead of writing your own parsing. load_table(path)->(header,rows) detects the delimiter and the header; find_column(header, word, ...) matches names by meaning (\"date\" also finds Data, Timestamp, Giorno; also groups amount, name, description, category, duration); parse_date(text)->datetime|None, parse_time(text)->time|None, parse_duration(text)->timedelta|None (1:07:05, 33:42, 1h05, 45 = minutes; two parts like 7:30 are minutes:seconds unless you pass two_parts=\"hours\" for hours worked or opening times), parse_number(text)->float|None (decimal commas, thousands, currency; None for a time or a date). Import it: from leggi_dati import load_table, find_column, parse_date, parse_time, parse_duration, parse_number.</helpers>".to_string());
        }
        if !self.st().tl.inputs.is_empty() {
            parts.push(self.person_files_block());
        }
        let skills = self.skills();
        if !skills.is_empty() {
            let lines: Vec<String> = skills.iter().map(|(name, t)| format!("- {name}: {t}")).collect();
            parts.push(format!("<skills>\n{}\n</skills>", lines.join("\n")));
        }
        let memory = self.st().tl.memory_text.clone();
        if py::truthy(&memory) {
            parts.push(format!(
                "<project_memory note=\"Kept from earlier turns of this project: your note at delivery and the person's corrections. The current files and the request are authoritative.\">\n{}\n</project_memory>",
                py::fstr(&memory)
            ));
        }
        if let Some(recipe) = h.workspace.read_recipe()? {
            parts.push(earendel_sandbox::recipe::prompt_block(&recipe));
        }
        parts.push(format!("<files>\n{}\n</files>", py::dumps_utf8(&Value::Array(files))?));
        parts.push(format!("<mandatory_checks>{}</mandatory_checks>", checks.join(", ")));
        if py::truthy(&language) {
            let l = py::fstr(&language);
            parts.push(format!("<language>The person writes in {l}. Everything the program shows them (labels, messages, errors, usage text, window titles) is in {l}, unless the request fixes an exact output text. Your finish summary is in {l} too.</language>"));
        }
        if py::eq(get(&preferences, "language"), &language) {
            if let Some(block) = earendel_core::developer_memory::preferences_block(&preferences).map_err(JobError::value)? {
                parts.push(block);
            }
        }
        if py::truthy(get(&contract, "continues")) {
            parts.push("<follow_up>The person already has the program from their earlier request in this project, and the last part of the request is their reply after using it. First read the current files, then reproduce what they report by running the program (on their file when attached) and see it fail; then change only what causes it and run it again. Keep what already works; do not rewrite the program from scratch.</follow_up>".to_string());
            let previous = self.st().tl.previous_output.clone();
            if let Some(previous) = previous.as_str() {
                parts.push(format!(
                    "<previous_output untrusted=\"true\" note=\"What the program printed on the person's file before this turn, run by the host. Every line the person did not ask to change must stay as it is.\">\n{}\n</previous_output>",
                    dt::excerpt(previous, 1536)
                ));
            }
        }
        if let Some(check) = mandatory.iter().find(|c| matches!(c["profile"].as_str(), Some("check_web" | "check_static_file"))) {
            let destination = match check["path"].as_str() {
                Some(path) => format!("Use write_file with the project-relative path {}.", json!(path)),
                None => "Use write_file with the project-relative filename requested by the user.".to_owned(),
            };
            let verification = if check["profile"] == "check_web" { "Open the delivered path with check_web and exercise its controls." } else { "Read the delivered file and check its contents against the request." };
            parts.push(format!("<delivery>{destination} Keep the filename the user requested. Paths start at the project root. build/in/ holds read-only attachments. {verification} Call finish when the file is ready.</delivery>"));
        } else if self.script_only() {
            parts.push("<verification>This is a command-line program: do not write unit tests. Verify it by running it with run_command the way the person will, on every example the request gives and on realistic input (the person's files when attached), and compare what it prints with what the request asks. The host runs it on real input again at finish.</verification>".to_string());
            parts.push("Start now: inspect what you need, implement the request, run it on real input, and call finish when it is complete.".to_string());
        } else {
            parts.push("Start now: inspect what you need, implement the request with tests, run the checks, and call finish when it is complete.".to_string());
        }
        let system = if self.a().shell { dt::TOOL_INSTRUCTION } else { dt::NO_SHELL_INSTRUCTION };
        Ok(json!([{"role": "system", "content": system}, {"role": "user", "content": parts.join("\n\n")}]))
    }

    /// `_skills()`: the skills index, or nothing when it cannot be read.
    fn skills(&self) -> Vec<(String, String)> {
        let dir = self.cfg().scripts_dir.join("developer-skills");
        earendel_core::developer_skills::index(&dir).unwrap_or_default()
    }

    /// pairs: [(full_message, elided_message)] appended as one sticky unit.
    pub fn add_exchange(&self, pairs: Vec<(Value, Option<Value>)>) {
        self.tl(|t| t.exchanges.push(pairs));
    }

    /// `self.messages`: the complete transcript, never shortened.
    pub fn messages(&self) -> Vec<Value> {
        let st = self.st();
        let mut out = st.tl.opening.clone();
        for exchange in &st.tl.exchanges {
            out.extend(exchange.iter().map(|(full, _)| full.clone()));
        }
        out
    }

    pub fn render(&self) -> Vec<Value> {
        let st = self.st();
        render_state(&st.tl)
    }

    /// Sticky elision: shorten the oldest exchanges in one batch so the prefix stays stable.
    pub fn view(&self) -> JR<Value> {
        let mut st = self.st();
        // The view grows with this model's context (MODEL_NUM_CTX), the rest of the config as set.
        let mut cfg = st.tl.cfg.clone();
        cfg.tool_context_bytes = cfg.view_bytes_for(st.model.as_str().unwrap_or(""));
        let t = &mut st.tl;
        let view = Value::Array(render_state(t));
        if dt::size(&view)? <= cfg.tool_context_bytes {
            return Ok(view);
        }
        let target = (cfg.tool_context_bytes as f64 * cfg.elide_target).trunc() as usize;
        let upper = t.exchanges.len().saturating_sub(cfg.keep_recent_exchanges).max(t.dropped);
        for index in t.dropped..upper {
            if !t.elided.contains(&index) {
                t.elided.insert(index);
                if dt::size(&Value::Array(render_state(t)))? <= target {
                    break;
                }
            }
        }
        // Dropping shifts the prefix, so it is only a last resort over the hard budget.
        while dt::size(&Value::Array(render_state(t)))? > cfg.tool_context_bytes
            && (t.dropped as i64) < t.exchanges.len() as i64 - cfg.keep_recent_exchanges as i64
        {
            t.dropped += 1;
        }
        // Hard pass (ds4-agent compacts when a tool result does not fit; here without a model call):
        // the newer exchanges give way too, oldest first, elided and then dropped; the newest stays whole.
        let newest = t.exchanges.len().saturating_sub(1);
        for index in t.dropped..newest {
            if dt::size(&Value::Array(render_state(t)))? <= cfg.tool_context_bytes {
                break;
            }
            t.elided.insert(index);
        }
        while dt::size(&Value::Array(render_state(t)))? > cfg.tool_context_bytes && t.dropped < newest {
            t.dropped += 1;
        }
        let view = Value::Array(render_state(t));
        if dt::size(&view)? > cfg.tool_context_bytes {
            return Err(JobError::value("project_context_too_large"));
        }
        Ok(view)
    }

    // Tools --------------------------------------------------------------

    pub fn tool_arguments(&self, name: &str, arguments: &Value) -> JR<Value> {
        let Some((required, optional)) = dt::tool_contract(name).filter(|_| name != "delegate" || self.a().delegate) else {
            return Err(JobError::value("unknown_tool"));
        };
        let mut arguments = arguments.clone();
        if let Some(t) = pyobj::py_str(&arguments).map(|t| t.lossy()) {
            arguments = if text::strip(&t).is_empty() {
                json!({})
            } else {
                pyobj::loads(&s(&t), &pyobj::Loads::default()).map_err(|_| JobError::value("invalid_arguments"))?
            };
        }
        if !py::is_dict(&arguments) {
            return Err(JobError::value("invalid_arguments"));
        }
        let keys: Vec<String> = match py::plain_dict(&arguments) {
            Some(m) => m.keys().cloned().collect(),
            None => vec!["\u{0}nonstr".into()],
        };
        let fits = required.iter().all(|r| keys.iter().any(|k| k == r))
            && keys.iter().all(|k| required.contains(&k.as_str()) || optional.contains(&k.as_str()));
        if !fits {
            return Err(JobError::value("arguments_mismatch"));
        }
        if name == "update_plan" {
            if let Some(steps) = arguments["steps"].as_str() {
                let parsed = pyobj::loads(&s(steps), &pyobj::Loads::default()).map_err(|_| JobError::value("invalid_arguments"))?;
                arguments = dict(vec![("steps", parsed)]);
            }
        }
        if name == "read_file" {
            for key in ["page", "from_line", "lines"] {
                if let Some(n) = arguments.get(key).and_then(Value::as_u64) {
                    py::set(&mut arguments, key, s(&n.to_string()));
                }
            }
        }
        // A build part's files (a list) and check (an object) are structured (developer_builder.rs).
        let structured = |k: &str| k == "steps" || (name == "delegate" && (k == "files" || k == "check")) || (name == crate::person_questions::NAME && k == "options");
        if !py::plain_dict(&arguments).expect("dict").iter().all(|(k, v)| structured(k) || py::is_str(v)) {
            return Err(JobError::value("arguments_must_be_strings"));
        }
        Ok(arguments)
    }

    pub fn check_feedback(&self, h: &Host<'_>, check: &Value, result: &Value) -> JR<Value> {
        let root = self.root_prefix(h)?;
        let clean = |v: &Value| py::str_or_empty(v).replace(&root, "");
        let mut feedback = dict(vec![
            ("profile", py::idx(check, "profile")?.clone()),
            ("path", py::idx(check, "path")?.clone()),
            ("ok", json!(py::truthy(get(result, "ok")))),
            ("exit_code", get(result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(result, "timed_out")))),
        ]);
        if py::truthy(get(result, "host_note")) {
            py::set(&mut feedback, "host_note", get(result, "host_note").clone());
        }
        if py::truthy(get(result, "reason")) {
            py::set(&mut feedback, "reason", get(result, "reason").clone());
            if get(result, "reason").as_str().is_some_and(|r| ["no_test_summary", "no_tests_executed", "tests_failed_despite_exit_0"].contains(&r)) {
                py::set(&mut feedback, "detail", s(dj::TEST_EVIDENCE_NOTE));
            }
        }
        if py::truthy(get(result, "working_directory_writes")) {
            py::set(&mut feedback, "working_directory_writes", get(result, "working_directory_writes").clone());
            py::set(&mut feedback, "detail", s(dt::WORKING_DIRECTORY_NOTE));
        }
        let mut cap = self.tcfg().output_excerpt_bytes;
        let profile = py::str_of(py::idx(check, "profile")?);
        if profile.starts_with("rust_") && !py::truthy(get(result, "ok")) {
            let merged = py::merge(check, result);
            let summary = dj::rust_error_summary(&[merged], h.workspace.root()?.as_deref(), 4096)?;
            if py::truthy(&summary["errors"]) {
                py::set(&mut feedback, "compiler_errors", summary["errors"].clone());
                py::set(&mut feedback, "omitted_error_count", summary["omitted_error_count"].clone());
                cap = 1024;
            }
        }
        for stream in ["stdout", "stderr"] {
            if py::truthy(get(result, stream)) {
                let t = clean(get(result, stream));
                let shown = if py::truthy(get(result, "ok")) || py::has(&feedback, "compiler_errors") { dt::excerpt(&t, cap) } else { dt::failure_focus(&t) };
                py::set(&mut feedback, stream, s(&shown));
            }
        }
        if profile == "rust_build" && py::truthy(get(result, "ok")) {
            // Run 2: an empty result could not tell "no warnings" from "output not shown".
            let stderr = py::str_or_empty(get(result, "stderr"));
            let warnings = pycompat::pyre!(r"^warning(\[\w+\])?: (?!\d+ warnings? emitted)", pycompat::re::M).finditer(&stderr).len();
            py::set(&mut feedback, "built", s(dt::RUST_BUILD_NOTE));
            if warnings > 0 {
                py::set(&mut feedback, "warnings", json!(warnings));
            } else if text::strip(&stderr).is_empty() {
                py::set(&mut feedback, "compiler_output", s("none: no errors and no warnings"));
            }
        } else if py::truthy(get(result, "ok")) && !py::truthy(get(result, "stdout")) && !py::truthy(get(result, "stderr")) {
            py::set(&mut feedback, "output", s("none"));
        }
        let out = py::str_or_empty(get(result, "stdout"));
        if !py::truthy(get(result, "ok"))
            && profile == "rust_test"
            && pycompat::pyre!(r"running \d+ tests?").is_search(&out)
            && !out.contains("test result:")
        {
            py::set(&mut feedback, "detail", s("The test process ended before the test summary: a test or the code it calls exited the process (std::process::exit, abort, a panic outside a test)."));
        }
        Ok(feedback)
    }

    pub fn stray_note(&self, h: &Host<'_>) -> JR<Option<String>> {
        if !h.workspace.has("remove_stray_outputs") {
            return Ok(None);
        }
        let removed = h.workspace.remove_stray_outputs()?;
        if !py::truthy(&removed) {
            return Ok(None);
        }
        self.history_push(dict(vec![("phase", s("stray_outputs_removed")), ("paths", removed.clone())]));
        let names: Vec<String> = py::items(&removed).cloned().unwrap_or_default().iter().map(py::str_of).collect();
        Ok(Some(format!(
            "The host removed {}: tests and programs may write only under build/ at the project root (for example build/test-data/).",
            names.join(", ")
        )))
    }

    pub async fn run_one_check(&self, h: &Host<'_>, check: &Value, turn: i64, origin: &str) -> JR<Value> {
        let checking = monotonic();
        let raw = async {
            let remaining = self.remaining(h)?;
            self.check(h, check, remaining).await
        }
        .await;
        self.spent("checks", checking);
        let mut result = dj::guard_test_result(get(check, "profile"), &raw?);
        if let Some(note) = self.stray_note(h)? {
            result = py::merge(&result, &dict(vec![("host_note", s(&note))]));
        }
        let row = py::merge(&dict(vec![("profile", get(check, "profile").clone()), ("path", get(check, "path").clone())]), &result);
        if get(check, "profile").as_str() == Some("rust_build") && py::truthy(get(&result, "ok")) && origin != "previous" {
            let state = self.source_state(h)?;
            self.tl(|t| t.app_state = Some(state));
        }
        let mut history_row = dict(vec![("step", json!(turn)), ("phase", s("check")), ("origin", s(origin))]);
        for (k, v) in py::plain_dict(&row).expect("dict") {
            if k != "artifacts" {
                py::set(&mut history_row, k, v.clone());
            }
        }
        self.history_push(history_row);
        let key = if py::truthy(get(&result, "ok")) { "checks_passed" } else { "checks_failed" };
        self.progress_event(h, None, true, vec![("checks_completed", self.bump("checks_completed")), (key, self.bump(key))]);
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        Ok(row)
    }

    pub fn write(&self, h: &Host<'_>, plan: &Value) -> JR<Option<Value>> {
        let support = self.st().support.clone();
        let cfg = self.cfg();
        let apply = Apply { support: &support, require_source_change: false, migration_allowed: false, source_readonly: false };
        match dj::apply_plan_changes(h.workspace, plan, &apply, &cfg) {
            Ok(()) => {}
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                let mut failure = dict(vec![("ok", json!(false)), ("reason", s(error.message()))]);
                if let Some(detail) = error.attr("plan_error") {
                    py::set(&mut failure, "detail", detail.clone());
                }
                return Ok(Some(failure));
            }
            Err(error) => return Err(error),
        }
        self.current_review(h)?; // a changed source invalidates any earlier review
        Ok(None)
    }

    pub fn live(&self, h: &Host<'_>, kind: &str, t: &str) {
        if kind == "step" {
            self.board().note(t);
        }
        if let Some(sink) = h.live_sink {
            let _ = sink.call_sync(vec![s(kind), s(t)], Map::new());
        }
    }

    pub fn source_state(&self, h: &Host<'_>) -> JR<String> {
        let files = h.workspace.list_files()?;
        let mut rows = Vec::new();
        for row in py::list(&files) {
            rows.push((py::str_of(py::idx(row, "path")?), py::idx(row, "sha256")?.clone()));
        }
        rows.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| py::str_of(&a.1).cmp(&py::str_of(&b.1))));
        let value = Value::Array(rows.into_iter().map(|(p, h)| json!([p, h])).collect());
        Ok(py::sha256_hex(py::dumps_default(&value)?.as_bytes()))
    }

    /// The build parts of one turn (two or more `delegate` calls with kind build, before any
    /// finish), run together up to `parallel` at a time; the turn then uses their results in order.
    async fn build_parts_together(&self, h: &Host<'_>, calls: &[Value], max_calls: usize, turn: i64) -> HashMap<usize, JR<(Value, Option<Value>)>> {
        let mut parts = Vec::new();
        for (index, call) in calls.iter().enumerate().take(max_calls) {
            let function = get(call, "function");
            let name = get(function, "name").as_str().unwrap_or("");
            if name == "finish" {
                break;
            }
            if name != "delegate" || !self.a().delegate {
                continue;
            }
            let raw = if py::has(function, "arguments") { get(function, "arguments").clone() } else { json!({}) };
            if let Ok(arguments) = self.tool_arguments(name, &raw) {
                if get(&arguments, "kind").as_str() == Some("build") {
                    parts.push((index, arguments));
                }
            }
        }
        if parts.len() < 2 {
            return HashMap::new();
        }
        let cap = self.st().tl.parallel.max(1);
        // Shown while the parts run (the job's line changes again only once no subagent works). The
        // state is read first: its lock held across board() deadlocked (with_one_slot test).
        let memory_limited = self.st().tl.memory_limited;
        if let Some(line) = queued_note(parts.len(), cap, memory_limited) {
            self.board().note(line);
        }
        let futures: Vec<Fut<'_, JR<(Value, Option<Value>)>>> =
            parts.iter().map(|(_, arguments)| self.guarded_call(h, "delegate", arguments, turn)).map(|f| Box::pin(f) as Fut<'_, _>).collect();
        let started = monotonic();
        let timed = crate::developer_builder::run_bounded_timed(futures, cap).await;
        let ran: Vec<f64> = timed.iter().map(|(_, seconds)| *seconds).collect();
        if let Some(waited) = crate::developer_builder::waiting_seconds(monotonic() - started, &ran, cap) {
            self.extend_deadline(waited);
        }
        let results = timed.into_iter().map(|(result, _)| result);
        parts.into_iter().map(|(index, _)| index).zip(results).collect()
    }

    /// Loop breaker (2026-10-20): 13 of 15 unfinished runs repeated one call, or toggled two
    /// edits, for dozens of turns. A call identical to an earlier one on the same source cannot
    /// give new information, so it is not run; an edit that restores an earlier source is named.
    pub async fn guarded_call(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Value, Option<Value>)> {
        let Some(journal) = self.journal() else {
            self.board().step(name, arguments, None);
            return self.guarded_call_unjournaled(h, name, arguments, turn, None).await;
        };
        // The action journal (journal.rs): the intent is durable before the tool runs; the files
        // it changed, the checks it ran and its result right after. The call itself is unchanged.
        let effect = crate::journal::effect(name);
        let manifest = || if effect == "none" { None } else { crate::journal::manifest_of(h.workspace).ok() };
        let before = manifest();
        let rows = self.st().history.len();
        let call = journal.intent(turn, name, arguments);
        self.board().step(name, arguments, Some(journal.last_seq()));
        // The live row's id: helpers' journals number their calls the same way.
        let step_id = format!("{}:{}", journal.job_id(), call.call_id);
        let outcome = self.guarded_call_unjournaled(h, name, arguments, turn, Some(&step_id)).await;
        let after = manifest();
        let added: Vec<Value> = self.st().history.iter().skip(rows).cloned().collect();
        for row in &added {
            journal.check(Some(&call.call_id), row);
        }
        let shown = match &outcome {
            Ok((result, _)) => result.clone(),
            Err(error) => dict(vec![("ok", json!(false)), ("reason", s(&format!("error:{}", error.type_name())))]),
        };
        let changes = journal.result(&call, &shown, before.as_ref(), after.as_ref());
        // The call's step in the chat gets its diff, from the journal's copies before and after.
        if let (Some(sink), false) = (h.live_sink, changes.is_empty()) {
            let files = journal.call_diff(&changes, STEP_DIFF_BYTES);
            let _ = sink.call_sync(vec![s("diff"), json!({"call_id": step_id, "files": files})], Map::new());
        }
        outcome
    }

    async fn guarded_call_unjournaled(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64, call_id: Option<&str>) -> JR<(Value, Option<Value>)> {
        if self.run_only() && (crate::journal::effect(name) == "files" || name == "delegate") {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("run_only")), ("tool", s(name)), ("ok", json!(false))]));
            return Ok((dict(vec![("ok", json!(false)), ("reason", s("run_only")), ("detail", s(dt::RUN_ONLY_REFUSAL))]), None));
        }
        let key = (name.to_string(), arguments_key(arguments)?);
        let state = self.source_state(h)?;
        let seen = self.st().tl.calls_seen.get(&key).cloned();
        if name != "finish" {
            if let Some((seen_state, seen_turn, short)) = &seen {
                if *seen_state == state {
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("repeat")), ("tool", s(name)), ("of_turn", json!(seen_turn))]));
                    return Ok((
                        dict(vec![
                            ("ok", json!(false)),
                            ("reason", s("repeated_call")),
                            ("detail", s(&format!("Identical to your call in turn {seen_turn}, and no file changed since: it would give the same result ({short}). Change the code or do something different."))),
                        ]),
                        None,
                    ));
                }
            }
        }
        self.tl(|t| {
            t.states_seen.entry(state.clone()).or_insert(turn);
            let count = t.tool_counts.get(name).and_then(Value::as_i64).unwrap_or(0);
            t.tool_counts.insert(name.into(), json!(count + 1));
        });
        let changes = ["write_file", "apply_edit", "notebook_edit", "delete_file"].contains(&name);
        let before_change = if changes { Some(self.source_snapshot(h)?) } else { None };
        let started = monotonic();
        let (result, final_) = self.call_tool(h, name, arguments, turn).await?;
        let mut result = match result {
            Some(result) => result,
            None => {
                let f = final_.clone().unwrap_or(Value::Null);
                dict(vec![("ok", json!(false)), ("reason", get(&f, "reason").clone()), ("detail", get(&f, "detail").clone())])
            }
        };
        if let Some(sink) = h.live_sink {
            let mut row = dt::step_row(name, arguments, &result, monotonic() - started);
            if let Some(call_id) = call_id {
                py::set(&mut row, "call_id", s(call_id));
            }
            let _ = sink.call_sync(vec![s("call"), row], Map::new());
        }
        let after = self.source_state(h)?;
        if changes && after != state {
            self.tl(|t| t.previous_sources = before_change);
        }
        let mut short_map = Map::new();
        for k in ["ok", "reason", "exit_code"] {
            if py::has(&result, k) {
                short_map.insert(k.into(), result[k].clone());
            }
        }
        let short = py::dumps_default(&Value::Object(short_map))?;
        self.tl(|t| {
            t.calls_seen.insert(key, (after.clone(), turn, short));
        });
        if name == "run_check" {
            if py::truthy(get(&result, "ok")) {
                self.tl(|t| t.failing_checks = 0);
            } else {
                let failing = self.tl(|t| {
                    t.failing_checks += 1;
                    t.failing_checks
                });
                if failing % 3 == 0 {
                    result = py::merge(&result, &dict(vec![(
                        "reflect",
                        s(&format!("Checks have now failed {failing} times in a row. Stop editing for one turn: list 3 to 5 different possible causes of this failure, check the likeliest by reading the code or running the program on a small input, then change one thing. If a test itself may be wrong, compare it with the request, not with your code.")),
                    )]));
                }
            }
        }
        if (name == "write_file" || name == "apply_edit") && py::truthy(get(&result, "ok")) && !h.cancel.is_set() {
            if let Some(found) = self.write_diagnostics(h, &py::str_of(get(arguments, "path"))).await? {
                result = py::merge(&result, &dict(vec![("diagnostics", found)]));
            }
        }
        if (name == "write_file" || name == "apply_edit") && py::truthy(get(&result, "ok")) && after != state && self.script_only() && !h.cancel.is_set() {
            if let Some(rerun) = self.run_after_edit(h).await? {
                result = py::merge(&result, &dict(vec![("program_after_edit", rerun)]));
            }
        }
        if after != state {
            let earlier = self.st().tl.states_seen.get(&after).copied();
            if let Some(earlier) = earlier.filter(|e| *e < turn) {
                result = py::merge(&result, &dict(vec![(
                    "note",
                    s(&format!("The project files are now exactly as they were in turn {earlier}: this change undoes your later changes. Decide what the real cause of the failure is before editing again.")),
                )]));
            }
            self.tl(|t| {
                t.states_seen.entry(after.clone()).or_insert(turn);
            });
        }
        Ok((result, final_))
    }

    /// Returns (result, final_job_result_or_None).
    pub async fn call_tool(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        if let Some(refusal) = self.rewrite_during_rework(h, name, arguments, turn) {
            return Ok((Some(refusal), None));
        }
        if dt::is_web_tool(name) {
            return Ok((Some(self.web_tool(h, name, arguments).await?), None));
        }
        if name == crate::connector_tool::NAME {
            return Ok((Some(self.connector_tool(h, arguments, turn).await?), None));
        }
        if name == crate::connector_tool::WRITE_NAME {
            return Ok((Some(self.connector_write(h, arguments, turn).await?), None));
        }
        if name == crate::person_questions::NAME {
            return Ok((Some(self.ask_person(h, arguments, turn).await?), None));
        }
        let rows = h.workspace.list_files()?;
        let mut paths: Vec<(String, Value)> = Vec::new();
        for row in py::list(&rows) {
            let path = py::str_of(py::idx(row, "path")?);
            match paths.iter_mut().find(|(p, _)| *p == path) {
                Some(slot) => slot.1 = row.clone(),
                None => paths.push((path, row.clone())),
            }
        }
        let find = |p: &str| paths.iter().find(|(k, _)| k == p).map(|(_, r)| r.clone());
        let sorted_paths = || {
            let mut v: Vec<String> = paths.iter().map(|(p, _)| p.clone()).collect();
            v.sort();
            json!(v)
        };
        let arg = |k: &str| get(arguments, k).clone();
        let support = self.st().support.clone();
        // arguments.get('on', 'current'), read only by run_check and run_command (after delete_file).
        let on = if py::has(arguments, "on") { py::str_of(&arg("on")) } else { "current".to_string() };
        match name {
            "list_files" => {
                let files: Vec<Value> = paths
                    .iter()
                    .map(|(p, r)| {
                        let mut item = dict(vec![("path", s(p)), ("bytes", get(r, "bytes").clone()), ("sha256", get(r, "sha256").clone())]);
                        if py::truthy(&support) && support["path"].as_str() == Some(p.as_str()) {
                            py::set(&mut item, "read_only", json!(true));
                        }
                        item
                    })
                    .collect();
                return Ok((Some(dict(vec![("ok", json!(true)), ("files", Value::Array(files))])), None));
            }
            crate::search_files::NAME => {
                let (pattern, glob) = (py::str_or_empty(&arg("pattern")), py::str_or_empty(&arg("glob")));
                let mut files = Vec::new();
                for (path, _) in &paths {
                    // Only a glob: no file is read. A file that is not text counts as skipped.
                    let text = if pattern.is_empty() { None } else { h.workspace.read_file(&s(path)).ok().and_then(|c| py::text_of(&c)) };
                    files.push((path.clone(), text));
                }
                return Ok((Some(crate::search_files::search(&files, &pattern, &glob)), None));
            }
            "read_file" => {
                let path = arg("path");
                if let Some(kind) = earendel_media::Kind::of(&py::str_of(&path)) {
                    let shown = py::str_of(&path);
                    let listed = find(&shown).is_some();
                    return Ok((Some(self.read_media(h, &shown, kind, &arg("page"), listed).await?), None));
                }
                let Some(row) = find(&py::str_of(&path)) else {
                    if let Some(read) = self.read_input(&py::str_of(&path), &arg("page")) {
                        return Ok((Some(read), None));
                    }
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("file_missing")), ("files", sorted_paths())])), None));
                };
                let content = h.workspace.read_file(&path)?;
                let t = py::text_of(&content).unwrap_or_default();
                let limit = self.tcfg().read_limit_bytes;
                if py::has(arguments, "from_line") || py::has(arguments, "lines") {
                    let (from, lines) = (py::str_or_empty(&arg("from_line")), py::str_or_empty(&arg("lines")));
                    return Ok((Some(dt::read_lines(&path, get(&row, "sha256"), &t, &from, &lines, limit)), None));
                }
                let mut out = dict(vec![("ok", json!(true)), ("path", path.clone()), ("sha256", get(&row, "sha256").clone()), ("content", s(&dt::excerpt(&t, limit)))]);
                if py::encode(&content)?.len() > limit {
                    py::set(&mut out, "truncated", json!(true));
                    py::set(&mut out, "note", s("The middle of the file is left out: read it with from_line, or find the lines with search_files."));
                }
                return Ok((Some(out), None));
            }
            _ => {}
        }
        if name == "write_file" || name == "apply_edit" {
            let candidate = if py::truthy(&arg("content")) { arg("content") } else if py::truthy(&arg("new")) { arg("new") } else { s("") };
            if dt::elided_marker(&py::str_of(&candidate)) {
                // 2026-10-20 native test: the model copied the history placeholder "[10264 bytes
                // elided]" into a source file. Shortened history is never content.
                return Ok((
                    Some(dict(vec![
                        ("ok", json!(false)),
                        ("reason", s("placeholder_content")),
                        ("path", arg("path")),
                        ("detail", s("The text \"[N bytes elided]\" only marks an earlier call that was shortened in your history; it is not file content. Read the file with read_file and write the real, complete content.")),
                    ])),
                    None,
                ));
            }
        }
        match name {
            "write_file" => {
                let (path, content) = (arg("path"), arg("content"));
                let before = find(&py::str_of(&path)).map(|r| get(&r, "sha256").clone()).unwrap_or(Value::Null);
                let after = py::sha_text(&content)?;
                if py::eq(&before, &s(&after)) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("no_change")), ("path", path), ("detail", s("The file already has exactly this content."))])), None));
                }
                let plan = dict(vec![("files", json!([{"path": path.clone(), "content": content.clone()}])), ("checks", json!([])), ("finish", json!(false)), ("summary", s(""))]);
                if let Some(failure) = self.write(h, &plan)? {
                    return Ok((Some(failure), None));
                }
                Ok((
                    Some(dict(vec![
                        ("ok", json!(true)),
                        ("path", path),
                        ("bytes", json!(py::encode(&content)?.len())),
                        ("sha256", s(&after)),
                        ("changed", json!(!py::eq(&before, &s(&after)))),
                    ])),
                    None,
                ))
            }
            "apply_edit" => {
                let path = arg("path");
                let Some(row) = find(&py::str_of(&path)) else {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("edit_file_missing")), ("files", sorted_paths())])), None));
                };
                if py::eq(&arg("old"), &arg("new")) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("no_change")), ("path", path), ("detail", s("old and new are identical: the edit would change nothing."))])), None));
                }
                let plan = dict(vec![
                    ("files", json!([])),
                    ("edits", json!([{"path": path.clone(), "before_sha256": get(&row, "sha256").clone(), "old": arg("old"), "new": arg("new")}])),
                    ("checks", json!([])),
                    ("finish", json!(false)),
                    ("summary", s("")),
                ]);
                if let Some(mut failure) = self.write(h, &plan)? {
                    let current = h.workspace.read_file(&path)?;
                    let closest = dt::closest_fragment(&py::str_of(&current), &py::str_of(&arg("old")), 1);
                    if !closest.is_empty() && py::dumps_default(&failure)?.contains("missing") {
                        failure = py::merge(&failure, &dict(vec![
                            ("did_you_mean", s(&closest)),
                            ("detail", s("old does not occur in the file. These are the actual lines that look most like it: copy old exactly from them.")),
                        ]));
                    }
                    return Ok((Some(failure), None));
                }
                let t = h.workspace.read_file(&path)?;
                let bytes = py::encode(&t)?;
                Ok((Some(dict(vec![("ok", json!(true)), ("path", path), ("bytes", json!(bytes.len())), ("sha256", s(&py::sha256_hex(&bytes)))])), None))
            }
            "run_command" if py::str_or_empty(&arg("background")) == "true" => {
                let stdin = if py::has(arguments, "stdin") { arg("stdin") } else { Value::Null };
                Ok((Some(self.start_background(h, &py::str_of(&arg("command")), turn, &stdin).await?), None))
            }
            "run_check" | "run_command" | "try_input_variants" | "observe_app" | "check_web"
                if self.background_running().is_some() && !(name == "run_command" && self.a().shell && !dt::runs_app(&py::str_of(&arg("command")))) =>
            {
                let id = self.background_running().unwrap_or(0);
                Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("background_running")),
                    ("id", json!(id)),
                    ("detail", s(&format!("Background command {id} is still running; only run_command can run beside it: read it with command_status, or stop it with command_status stop=\"true\"."))),
                ])), None))
            }
            dt::COMMAND_STATUS => {
                let stop = py::str_or_empty(&arg("stop")) == "true";
                Ok((Some(self.command_status(h, &py::str_or_empty(&arg("id")), stop)), None))
            }
            "delete_file" => Ok((Some(self.delete_file(h, &arg("path"), turn)?), None)),
            crate::notebook_edit::NAME => {
                let path = arg("path");
                let shown = py::str_of(&path);
                if !shown.to_lowercase().ends_with(".ipynb") {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("not_a_notebook")), ("detail", s("notebook_edit changes .ipynb files; use apply_edit for other files."))])), None));
                }
                if find(&shown).is_none() {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("edit_file_missing")), ("files", sorted_paths())])), None));
                }
                let current = py::text_of(&h.workspace.read_file(&path)?).unwrap_or_default();
                let opt = |k: &str| if py::has(arguments, k) { Some(py::str_or_empty(&arg(k))) } else { None };
                let id = earendel_sandbox::exec::uuid4_hex();
                let changed = match crate::notebook_edit::edit(&current, &py::str_or_empty(&arg("cell")), &py::str_or_empty(&arg("mode")), opt("source").as_deref(), opt("cell_type").as_deref(), &id[..8]) {
                    Ok(text) => text,
                    Err((reason, detail)) => return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(&detail))])), None)),
                };
                if dt::elided_marker(&changed) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("placeholder_content")), ("path", path)])), None));
                }
                let plan = dict(vec![("files", json!([{"path": path.clone(), "content": changed.clone()}])), ("checks", json!([])), ("finish", json!(false)), ("summary", s(""))]);
                if let Some(failure) = self.write(h, &plan)? {
                    return Ok((Some(failure), None));
                }
                let notebook: Value = serde_json::from_str(&changed).unwrap_or(Value::Null);
                let mut out = dict(vec![("ok", json!(true)), ("path", path), ("sha256", s(&py::sha_text(&s(&changed))?))]);
                if let Some(m) = crate::notebook_edit::summary(&notebook).as_object() {
                    for (k, v) in m {
                        py::set(&mut out, k, v.clone());
                    }
                }
                Ok((Some(out), None))
            }
            dt::QUERY_TABLE => {
                let path = py::str_or_empty(&arg("path"));
                let listed = find(&path).is_some();
                Ok((Some(self.query_table(h, &path, &py::str_or_empty(&arg("sql")), &py::str_or_empty(&arg("limit")), listed).await?), None))
            }
            dt::VIEW_IMAGE => Ok((Some(self.view_image(h, &py::str_or_empty(&arg("path")), &py::str_or_empty(&arg("question"))).await?), None)),
            "run_check" | "run_command" if !(on == "current" || on == "previous") => {
                Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("invalid_on")), ("allowed", json!(["current", "previous"]))])), None))
            }
            "run_check" => {
                let check = dict(vec![("profile", arg("profile")), ("path", if py::has(arguments, "path") { arg("path") } else { s("") })]);
                // An imported project's recipe steps (build, test) run through the same tool.
                let recipe_step = arg("profile").as_str() == Some(crate::developer_job::RECIPE_PROFILE)
                    && h.workspace.read_recipe()?.is_some_and(|r| r["commands"].get(py::str_of(&check["path"])).is_some());
                if !recipe_step && !arg("profile").as_str().is_some_and(|p| dt::TOOL_PROFILES.contains(&p)) {
                    return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("unsupported_profile")), ("allowed", json!(dt::TOOL_PROFILES))])), None));
                }
                if on == "previous" {
                    let profile = py::str_of(&arg("profile"));
                    if !(profile.ends_with("_test") || profile.ends_with("_check")) {
                        // A build on the old files would leave build/app older than the source.
                        return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("previous_only_for_tests_and_commands"))])), None));
                    }
                    let shown = self
                        .on_previous(h, turn, || self.run_one_check(h, &check, turn, "previous"), |row| self.check_feedback(h, &check, &row))
                        .await?;
                    return Ok((Some(shown), None));
                }
                self.progress_event(h, Some("check"), true, vec![("checks_started", self.bump("checks_started"))]);
                let row = self.run_one_check(h, &check, turn, "actor").await?;
                Ok((Some(self.check_feedback(h, &check, &row)?), None))
            }
            "run_command" => {
                let stdin = if py::has(arguments, "stdin") { arg("stdin") } else { Value::Null };
                let command = py::str_of(&arg("command"));
                if on == "previous" {
                    if dt::runs_app(&command) {
                        return Ok((
                            Some(dict(vec![
                                ("ok", json!(false)),
                                ("reason", s("previous_only_for_tests_and_commands")),
                                ("detail", s("build/app is built from the current files; use run_check rust_test with on=previous to run tests on the old code.")),
                            ])),
                            None,
                        ));
                    }
                    let shown = self.on_previous(h, turn, || self.run_command_with(h, &command, turn, &stdin, false), Ok).await?;
                    return Ok((Some(shown), None));
                }
                Ok((Some(self.run_command(h, &command, turn, &stdin).await?), None))
            }
            "try_input_variants" => {
                let how = if py::has(arguments, "how") { py::str_of(&arg("how")) } else { "file".into() };
                Ok((Some(self.try_input_variants(h, &py::str_of(&arg("command")), &arg("input"), &how, turn).await?), None))
            }
            "check_web" => {
                let steps = if py::has(arguments, "steps") { arg("steps") } else { json!([]) };
                let path = if py::has(arguments, "path") { arg("path") } else { s("") };
                Ok((Some(self.check_web(h, &steps, &path).await?), None))
            }
            "observe_app" => {
                let opt = |k: &str| if py::has(arguments, k) { arg(k) } else { s("") };
                Ok((Some(self.observe_app(h, &opt("seconds"), &opt("keys"), &opt("screen"), &opt("screen_after"), turn).await?), None))
            }
            "update_plan" => {
                let (plan, note) = match checked_plan(&arg("steps")) {
                    Ok(checked) => checked,
                    Err(detail) => return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("invalid_plan")), ("detail", s(detail))])), None)),
                };
                // The exchange this turn adds holds the plan (add_exchange runs after the calls).
                let revision = self.tl(|t| {
                    t.plan = plan.clone();
                    t.plan_exchange = t.exchanges.len();
                    t.plan_revision += 1;
                    t.plan_revision
                });
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("plan")), ("plan", plan.clone())]));
                if let Some(sink) = h.live_sink {
                    let _ = sink.call_sync(vec![s("plan"), json!({"revision": revision, "steps": plan})], Map::new());
                }
                let mut result = dict(vec![("ok", json!(true)), ("plan", plan)]);
                if let Some(note) = note {
                    py::set(&mut result, "note", s(note));
                }
                Ok((Some(result), None))
            }
            "read_skill" => {
                let dir = self.cfg().scripts_dir.join("developer-skills");
                match earendel_core::developer_skills::read(&dir, &arg("name")) {
                    Ok(content) => {
                        // Which skills a job read, for its outcome per skill (M1.24, skill_usage).
                        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("skill_read")), ("name", arg("name"))]));
                        Ok((Some(dict(vec![("ok", json!(true)), ("name", arg("name")), ("content", s(&content))])), None))
                    }
                    Err(_) => {
                        let names: Vec<Value> = self.skills().into_iter().map(|(n, _)| s(&n)).collect();
                        Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("unknown_skill")), ("skills", Value::Array(names))])), None))
                    }
                }
            }
            "install_package" => {
                let ecosystem = if py::has(arguments, "ecosystem") { arg("ecosystem") } else { s("") };
                Ok((Some(h.workspace.install_package(&arg("name"), &ecosystem)?), None))
            }
            "delegate" => {
                // Boxed: the subagent runs its tools through this method again.
                let run: Fut<'_, JR<Value>> = Box::pin(crate::developer_subagent::delegate(self, h, arguments, turn));
                Ok((Some(run.await?), None))
            }
            _ => {
                // The final checks need the sandbox: a command still running in the background stops.
                self.stop_background();
                let memory = if py::has(arguments, "memory") { arg("memory") } else { Value::Null };
                let summary = self.with_web_sources(&arg("summary"));
                self.tl(|t| {
                    t.memory_note = memory;
                    t.finish_summary = summary.clone();
                });
                self.finish(h, &summary, turn).await
            }
        }
    }

    /// `ask_person`: a card in the app with the options and «Decidi tu»; the job waits within its
    /// deadline. No answer, «Decidi tu» or a refusal is a result the model reads.
    async fn ask_person(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(gate) = crate::person_questions::installed() else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("unknown_tool")), ("tools", dt::tool_names(self.a().delegate))]));
        };
        self.ask_person_with(gate, h, arguments, turn).await
    }

    /// [`Self::ask_person`] through `gate` (tests pass their own).
    pub(crate) async fn ask_person_with(&self, gate: &dyn crate::person_questions::Questions, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        use crate::person_questions as pq;
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(detail))]);
        if self.st().tl.questions_asked >= pq::PER_JOB {
            return Ok(refused("too_many_questions", "You already asked the person the most questions a job may: decide yourself and say which and why in finish."));
        }
        let question = text::strip(&py::str_or_empty(get(arguments, "question"))).to_string();
        if question.is_empty() || question.chars().count() > pq::QUESTION_CHARS {
            return Ok(refused("invalid_question", "Ask one short question (at most 500 characters)."));
        }
        let options = match pq::options(get(arguments, "options")) {
            Ok(options) => options,
            Err(reason) => return Ok(refused(reason, "Give 2 or 3 different short options (at most 80 characters each).")),
        };
        self.tl(|t| t.questions_asked += 1);
        let chat = self.st().tl.chat_id.clone();
        let left = (self.remaining(h)? - 30.0).max(0.0);
        let cancel = h.cancel;
        let chosen = pq::wait(gate, &question, &options, &chat, left, &|| cancel.is_set()).await;
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        let answer = match &chosen {
            pq::Answer::Choice(i) => Some(options[*i].clone()),
            pq::Answer::Text(text) => Some(text.clone()),
            pq::Answer::Arc => None,
        };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("question")), ("question", s(text::head(&question, 200))), ("answer", answer.clone().map_or(Value::Null, |a| s(&a)))]));
        Ok(match (chosen, answer) {
            (pq::Answer::Text(_), Some(answer)) => dict(vec![
                ("ok", json!(true)),
                ("answer", s(&answer)),
                ("written", json!(true)),
                ("detail", s("The person wrote this answer in their own words instead of choosing an option: follow it.")),
            ]),
            (_, Some(answer)) => dict(vec![("ok", json!(true)), ("answer", s(&answer))]),
            (_, None) => dict(vec![
                ("ok", json!(true)),
                ("answer", Value::Null),
                ("detail", s("The person left the choice to you or did not answer in time: choose, and say which and why in finish.")),
            ]),
        })
    }

    /// `view_image`: an image under build/ through the checker's vision path (the host's vision
    /// model, qwen3-vl). A vision failure is a result the model reads, never the job's error.
    async fn view_image(&self, h: &Host<'_>, path: &str, question: &str) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        let lower = path.to_lowercase();
        if !crate::developer_checker::IMAGE_SUFFIXES.iter().any(|x| lower.ends_with(x)) {
            return Ok(refused("not_an_image", "Give a .png, .jpg, .jpeg, .gif, .webp, .bmp or .tif file."));
        }
        if !path.starts_with("build/") {
            return Ok(refused("image_outside_build", "Only images under build/ can be viewed: write or copy the image there first."));
        }
        let Some(image) = h.workspace.read_output_bytes(path, dt::VIEW_IMAGE_BYTES + 1).ok().flatten() else {
            return Ok(refused("file_missing", "No such image under build/."));
        };
        if image.len() > dt::VIEW_IMAGE_BYTES {
            return Ok(refused("image_too_large", "The image is over 10 MB: save a smaller copy and view that."));
        }
        if self.st().tl.vision_down {
            return Ok(refused("vision_unavailable", "The vision model could not answer earlier in this job and is still unavailable: use check_web's page text and controls instead."));
        }
        let asked = if question.trim().is_empty() { dt::VIEW_IMAGE_DEFAULT_QUESTION } else { question.trim() };
        let prompt = dt::VIEW_IMAGE_PROMPT.replace("{question}", text::head(asked, 500));
        // The exact text, by macOS Vision's OCR (docs/design/file-readers.md): a vision model's copy
        // of a figure or a code can be off by a character.
        let bytes = image.clone();
        let ocr = tokio::task::spawn_blocking(move || earendel_media::ocr_image_bytes(&bytes)).await.ok().and_then(Result::ok).filter(|t| !t.trim().is_empty());
        let with_ocr = |mut out: Value| {
            if let Some(text) = &ocr {
                py::set(&mut out, "text", s(text::head(text, 6_000)));
            }
            out
        };
        match crate::developer_checker::Vision::see(&CheckerVision { h }, prompt, image).await {
            Ok(seen) => Ok(with_ocr(dict(vec![("ok", json!(true)), ("path", s(path)), ("saw", get(&seen, "saw").clone()), ("matches", get(&seen, "matches").clone())]))),
            Err(error) if error.is_exception() && !h.cancel.is_set() => {
                self.tl(|t| t.vision_down = true);
                Ok(with_ocr(refused("vision_unavailable", "The vision model could not look at the image now; continue with other checks.")))
            }
            Err(error) => Err(error),
        }
    }

    /// read_file on an audio or video file (docs/design/file-readers.md): its transcript with times
    /// (and a video's keyframes described), made once on this Mac by earendel-media off the job's
    /// loop, then read by page like a document.
    async fn read_media(&self, h: &Host<'_>, path: &str, kind: earendel_media::Kind, page: &Value, listed: bool) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        let start = if page.is_null() { Some(1) } else { text::strip(&py::str_of(page)).parse::<usize>().ok() };
        let Some(start) = start else { return Ok(refused("invalid_page", "page is a page number, such as \"2\".")) };
        let Some(file) = self.input_file(h, path, listed, earendel_media::cache_dir().join("inputs"))? else {
            return Ok(refused("file_missing", "No such file among the project's files or the person's files in build/in/."));
        };
        let key = format!("media:{}:{}", file.display(), std::fs::metadata(&file).map_or(0, |m| m.len()));
        let cached = self.st().tl.documents.get(&key).cloned();
        let doc = match cached {
            Some(doc) => doc,
            None => {
                let name = path.rsplit('/').next().unwrap_or(path).to_string();
                let read = tokio::task::spawn_blocking(move || {
                    let engine = earendel_media::Engine::default();
                    let sight = (kind == earendel_media::Kind::Video).then_some(&engine as &dyn earendel_media::Sight);
                    let progress = |step: earendel_media::Step| eprintln!("[earendel-job] media {name}: {step:?}");
                    earendel_media::read_cached(&file, kind, &engine, sight, &progress).map(|r| r.text(&name))
                })
                .await
                .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
                match read {
                    Ok(text) => {
                        let doc = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &text);
                        self.tl(|t| {
                            t.documents.insert(key.clone(), doc.clone());
                        });
                        doc
                    }
                    Err(reason) => return Ok(refused("media_unreadable", &reason)),
                }
            }
        };
        Ok(document_reply(path, "", &doc, start))
    }

    /// `query_table` (docs/design/big-tables.md): the card of a table the job can read, or one SQL
    /// query over it, by the host's DuckDB off the job's loop. The file is never read whole.
    async fn query_table(&self, h: &Host<'_>, path: &str, sql: &str, limit: &str, listed: bool) -> JR<Value> {
        let refused = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("path", s(path)), ("detail", s(detail))]);
        if !earendel_tables::is_table(path) {
            return Ok(refused("not_a_table", "Give a .csv, .tsv, .txt, .xlsx, .xlsm, .xls, .ods, .xml, .json, .jsonl, .parquet or SQLite (.sqlite, .db) file."));
        }
        let Some(file) = self.table_file(h, path, listed)? else {
            return Ok(refused("file_missing", "No such table among the project's files or the person's files in build/in/."));
        };
        let (sql, limit) = (sql.trim().to_string(), limit.trim().parse::<usize>().ok());
        let mut out = tokio::task::spawn_blocking(move || {
            let tables = earendel_tables::Tables::shared();
            if !sql.is_empty() {
                return tables.query(&file, &sql, limit);
            }
            let card = tables.card(&file);
            if card["ok"] != json!(true) {
                return card;
            }
            json!({"ok": true, "card": earendel_tables::card_text(&card)})
        })
        .await
        .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        py::set(&mut out, "path", s(path));
        Ok(out)
    }

    /// The file behind a table path: one of the person's files in build/in/ (its bytes, written once
    /// to the tables cache by their hash, also when kept in memory only), or a file in the project
    /// folder that the job lists or wrote under build/; never outside the project.
    fn table_file(&self, h: &Host<'_>, path: &str, listed: bool) -> JR<Option<std::path::PathBuf>> {
        self.input_file(h, path, listed, earendel_tables::Tables::shared().cache_dir().join("inputs"))
    }

    /// [`Self::table_file`] for any file a host engine reads by path, with the person's files
    /// written once under `dir`.
    fn input_file(&self, h: &Host<'_>, path: &str, listed: bool, dir: std::path::PathBuf) -> JR<Option<std::path::PathBuf>> {
        if let Some(item) = self.readable_inputs().into_iter().find(|i| py::str_of(get(i, "path")) == path) {
            let bytes = py::bytes_of(get(&item, "data")).unwrap_or_else(|| py::str_of(get(&item, "data")).into_bytes());
            let name = path.rsplit('/').next().unwrap_or("input");
            let file = dir.join(format!("{}-{name}", &py::sha256_hex(&bytes)[..16]));
            if !file.is_file() && (std::fs::create_dir_all(&dir).is_err() || std::fs::write(&file, &bytes).is_err()) {
                return Ok(None);
            }
            return Ok(Some(file));
        }
        let relative = std::path::Path::new(path);
        let plain = relative.components().all(|c| matches!(c, std::path::Component::Normal(_)));
        if !plain || !(listed || path.starts_with("build/")) {
            return Ok(None);
        }
        let Some(root) = h.workspace.root()? else { return Ok(None) };
        let (Ok(root), Ok(file)) = (std::fs::canonicalize(&root), std::fs::canonicalize(std::path::Path::new(&root).join(relative))) else {
            return Ok(None);
        };
        Ok((file.starts_with(&root) && file.is_file()).then_some(file))
    }

    /// web_search and read_web_page, run off the job's loop (blocking HTTP, bounded by earendel-web).
    async fn web_tool(&self, h: &Host<'_>, name: &str, arguments: &Value) -> JR<Value> {
        let Some(web) = h.web else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("unknown_tool")), ("tools", dt::tool_names(self.a().delegate))]));
        };
        if !self.st().tl.connector_calls.is_empty() {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("web_after_connector")),
                ("detail", s("This job read from a connected service, so it no longer uses the web.")),
            ]));
        }
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (query, url, from) = (arg("query"), arg("url"), arg("from").trim().parse::<usize>().unwrap_or(0));
        let search = name == "web_search";
        let joined = tokio::task::spawn_blocking(move || {
            if search {
                Err(web.search(&query, 6))
            } else {
                Ok(web.page(&url, from, earendel_web::DEFAULT_PAGE_CHARS))
            }
        })
        .await
        .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        Ok(match joined {
            Err(out) => {
                let ok = matches!(out.status, earendel_web::Status::Ok | earendel_web::Status::NoResults);
                let mut result = dict(vec![("ok", json!(ok)), ("status", json!(out.status)), ("provider", json!(out.provider))]);
                if ok {
                    py::set(&mut result, "results", json!(out.results));
                    if out.cached {
                        py::set(&mut result, "cached", json!(out.fetched_at.map(earendel_web::utc)));
                    }
                }
                if !ok || out.stale || out.status == earendel_web::Status::NoResults {
                    py::set(&mut result, if ok { "note" } else { "detail" }, s(&out.message));
                }
                if !ok {
                    py::set(&mut result, "reason", s(if out.status == earendel_web::Status::Offline { "offline" } else { "search_failed" }));
                }
                result
            }
            Ok(page) if page.status == earendel_web::PageStatus::Ok => {
                let source = page.final_url.clone();
                self.tl(|t| {
                    if !t.web_sources.contains(&source) {
                        t.web_sources.push(source.clone());
                    }
                });
                let mut result = dict(vec![("ok", json!(true)), ("source", s(&source)), ("title", s(&page.title)), ("text", s(&page.text))]);
                if page.truncated || page.from > 0 {
                    py::set(&mut result, "part", json!({"from": page.from, "next_from": page.next_from, "total_chars": page.total_chars}));
                }
                if page.stale {
                    py::set(&mut result, "note", s(&page.message));
                }
                result
            }
            Ok(page) => dict(vec![("ok", json!(false)), ("reason", json!(page.status)), ("detail", s(&page.message))]),
        })
    }

    /// `connector_read`, run off the job's loop (the host's HTTP to the service is blocking).
    async fn connector_tool(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("unknown_tool")), ("tools", dt::tool_names(self.a().delegate))]));
        };
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::parse_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
            Err(reason) => return Ok(dict(vec![("ok", json!(false)), ("reason", s(reason))])),
        };
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("connector_read")), ("connector", s(&connector)), ("tool", s(&tool))]));
        let (service, action) = (connector.clone(), if tool.is_empty() { "elenco strumenti".to_string() } else { tool.clone() });
        let result = tokio::task::spawn_blocking(move || connectors.read(&connector, &tool, &parsed))
            .await
            .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": service, "action": action, "state": state}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
    }

    /// `connector_write`: one write to a connected service, after the person's yes on the app's card
    /// for exactly this call; the job waits within its deadline. A no, an expired card or a refusal
    /// is a result the model reads.
    async fn connector_write(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("unknown_tool")), ("tools", dt::tool_names(self.a().delegate))]));
        };
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::parse_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
            Err(reason) => return Ok(dict(vec![("ok", json!(false)), ("reason", s(reason))])),
        };
        let written = self.tl(|t| {
            t.connector_writes += 1;
            t.connector_writes - 1
        });
        if written >= crate::connector_tool::WRITES_PER_JOB {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("too_many_writes")), ("detail", s("This job already asked for the most writes a job may: finish, and name what is left in the summary."))]));
        }
        let chat = self.st().tl.chat_id.clone();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("connector_write")), ("connector", s(&connector)), ("tool", s(&tool))]));
        let attempt = |connector: String, tool: String, parsed: Value, chat: String| {
            tokio::task::spawn_blocking(move || connectors.write(&connector, &tool, &parsed, &chat))
        };
        let mut result = attempt(connector.clone(), tool.clone(), parsed.clone(), chat.clone()).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        if get(&result, "reason").as_str() == Some("confirmation_needed") {
            let pending = py::str_or_empty(get(&result, "pending"));
            let left = (self.remaining(h)? - 30.0).max(0.0);
            let started = std::time::Instant::now();
            let answer = loop {
                if let Some(answer) = connectors.write_answer(&pending) {
                    break answer;
                }
                if h.cancel.is_set() {
                    return Err(JobError::cancelled());
                }
                if started.elapsed().as_secs_f64() >= left {
                    break false;
                }
                tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
            };
            result = if answer {
                attempt(connector.clone(), tool.clone(), parsed, chat).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?
            } else {
                dict(vec![("ok", json!(false)), ("reason", s("write_denied")), ("detail", s("The person did not allow this change (or did not answer in time). Do not ask again for the same change; say in the summary what was not done."))])
            };
        }
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": connector, "action": tool, "state": state, "write": true}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
    }

    /// The summary with the web pages the job read, so every delivered answer names its sources.
    /// Only when they fit the summary limit and the summary does not already cite them.
    pub fn with_web_sources(&self, summary: &Value) -> Value {
        let sources = self.st().tl.web_sources.clone();
        let Some(text) = summary.as_str() else { return summary.clone() };
        let missing: Vec<&String> = sources.iter().filter(|u| !text.contains(u.as_str())).collect();
        if missing.is_empty() {
            return summary.clone();
        }
        let extended = format!("{}\n\nFonti web: {}", text.trim_end(), missing.iter().map(|u| u.as_str()).collect::<Vec<_>>().join(", "));
        if extended.encode_utf16().count() > dt::SUMMARY_MAX_CHARS {
            return summary.clone();
        }
        s(&extended)
    }

    /// Remove one project source (run 1b: a sample written for try_input_variants shipped in the zip).
    /// Only sources: the workspace refuses build/, host files and anything that is not a regular file.
    pub fn delete_file(&self, h: &Host<'_>, path: &Value, turn: i64) -> JR<Value> {
        let rows = h.workspace.list_files()?;
        let mut paths: Vec<String> = Vec::new();
        for row in py::list(&rows) {
            paths.push(py::str_of(py::idx(row, "path")?));
        }
        paths.sort();
        paths.dedup();
        let support = self.st().support.clone();
        if py::truthy(&support) && py::eq(path, py::idx(&support, "path")?) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("read_only_host_support")), ("path", path.clone())]));
        }
        if !path.as_str().is_some_and(|p| paths.iter().any(|q| q == p)) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("file_missing")), ("files", json!(paths))]));
        }
        let outcome = if h.workspace.has("delete_file") { h.workspace.delete_file(path).map(|_| ()) } else { Err(JobError::value("delete_unavailable")) };
        match outcome {
            Ok(()) => {}
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                let reason = error.message().to_string();
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("delete")), ("path", path.clone()), ("ok", json!(false)), ("reason", s(&reason))]));
                return Ok(dict(vec![("ok", json!(false)), ("reason", s(&reason)), ("path", path.clone())]));
            }
            Err(error) => return Err(error),
        }
        self.current_review(h)?; // a changed source invalidates any earlier review
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("delete")), ("path", path.clone()), ("ok", json!(true))]));
        Ok(dict(vec![("ok", json!(true)), ("path", path.clone()), ("deleted", json!(true))]))
    }

    /// Run a test or command on the files as they were before the last change, then put the current
    /// files back (run 2: a regression test could not be shown to fail on the old code).
    pub async fn on_previous<'s, F, R>(&'s self, h: &Host<'_>, turn: i64, run: F, shown: impl FnOnce(Value) -> JR<Value>) -> JR<Value>
    where
        F: FnOnce() -> R,
        R: std::future::Future<Output = JR<Value>> + 's,
    {
        let previous = self.st().tl.previous_sources.clone();
        let Some(previous) = previous.filter(|p| !p.is_empty()) else {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("no_previous_source")),
                ("detail", s("No earlier version yet: on=previous needs a change made with write_file, apply_edit or delete_file in this job.")),
            ]));
        };
        let current = self.source_snapshot(h)?;
        let mut files: Vec<&String> = previous.keys().collect();
        files.sort();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("previous_source")), ("files", json!(files))]));
        let ran = match self.replace_sources(h, &previous) {
            Ok(()) => run().await,
            Err(error) => Err(error),
        };
        let restored = self.replace_sources(h, &current);
        if restored.is_err() {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("previous_source")), ("ok", json!(false)), ("reason", s("restore_failed"))]));
        }
        restored?;
        let result = shown(ran?)?;
        Ok(py::merge(&result, &dict(vec![("on", s("previous")), ("note", s(dt::PREVIOUS_NOTE))])))
    }

    fn replace_sources(&self, h: &Host<'_>, files: &Map<String, Value>) -> JR<()> {
        let present = self.source_snapshot(h)?;
        let mut gone: Vec<&String> = present.keys().filter(|p| !files.contains_key(*p)).collect();
        gone.sort();
        for path in gone {
            h.workspace.delete_file(&s(path))?;
        }
        let mut wanted: Vec<(&String, &Value)> = files.iter().collect();
        wanted.sort_by(|a, b| a.0.cmp(b.0));
        for (path, text) in wanted {
            if present.get(path) != Some(text) {
                h.workspace.write_file(&s(path), text)?;
            }
        }
        Ok(())
    }

    /// build/app older than the source (run 1b: rust_test does not rebuild it, and an old binary ran):
    /// the host runs rust_build first. Returns (note, failure feedback or None).
    pub async fn rebuild_if_stale(&self, h: &Host<'_>, turn: i64) -> JR<(Option<String>, Option<Value>)> {
        if self.contract_get("runtime").as_str() != Some("rust") {
            return Ok((None, None));
        }
        let state = self.source_state(h)?;
        if self.st().tl.app_state.as_deref() == Some(state.as_str()) {
            return Ok((None, None));
        }
        let check = dict(vec![("profile", s("rust_build")), ("path", s(""))]);
        let row = self.run_one_check(h, &check, turn, "rebuild").await?;
        if !py::truthy(get(&row, "ok")) {
            let feedback = self.check_feedback(h, &check, &row)?;
            return Ok((None, Some(py::merge(&feedback, &dict(vec![("note", s("build/app was older than the source, and rebuilding it failed: fix the build."))])))));
        }
        Ok((Some("build/app was older than the source: the host ran rust_build first.".to_string()), None))
    }

    /// `_build_text(path)`: a text file a run wrote under build/ (Workspace.read_output never follows a
    /// link), or None.
    pub fn build_text(&self, h: &Host<'_>, path: &Value) -> JR<Option<String>> {
        if !h.workspace.has("read_output") {
            return Ok(None);
        }
        match h.workspace.read_output(path, self.a().max_input_bytes) {
            Ok(text) => Ok(Some(py::str_of(&text))),
            Err(error) if error.is("OSError") || error.is("ValueError") || error.is("UnicodeError") => Ok(None),
            Err(error) => Err(error),
        }
    }

    /// A web job: the request is a frontend, or the acceptance contract expects a page.
    pub fn web_job(&self, h: &Host<'_>) -> bool {
        h.workspace.has("check_web")
            && (self.contract_get("static_format").as_str() == Some("html")
                || self.contract_get("role").as_str() == Some("frontend")
                || get(&self.st().tl.acceptance_contract, "kind").as_str() == Some("web"))
    }

    /// `check_web`: the host serves the project's page and drives it in its browser; Arc reads what
    /// a person would have seen (text, controls, console errors, missing files).
    pub async fn check_web(&self, h: &Host<'_>, steps: &Value, path: &Value) -> JR<Value> {
        if !self.web_job(h) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("not_a_web_page"))]));
        }
        // A model may send the list as JSON text.
        let steps = match steps.as_str() {
            Some(t) => serde_json::from_str::<Value>(t).unwrap_or(Value::Null),
            None => steps.clone(),
        };
        let path = if path.as_str() == Some("") {
            let request = self.contract_get("request");
            let Some(path) = crate::static_delivery::entry("html", &crate::developer_checker::source_paths(h.workspace), request.as_str().unwrap_or("")) else {
                return Ok(json!({"ok":false,"reason":"ambiguous_static_file"}));
            };
            s(&path)
        } else {
            s(&py::str_of(path))
        };
        let started = monotonic();
        let result = h.workspace.check_web(path, steps, h.cancel.as_value()).await?;
        self.spent("web", started);
        self.history_push(dict(vec![
            ("phase", s("web")),
            ("ok", get(&result, "ok").clone()),
            ("reason", get(&result, "reason").clone()),
            ("console", json!(py::list(get(&result, "console")).len())),
        ]));
        let mut feedback = dict(vec![("ok", json!(py::truthy(get(&result, "ok"))))]);
        for key in ["reason", "status", "title", "controls", "console", "missing", "blocked", "screenshot"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false)) || v.as_array().is_some_and(Vec::is_empty)) {
                py::set(&mut feedback, key, v.clone());
            }
        }
        let failed: Vec<Value> = py::list(get(&result, "steps")).iter().filter(|r| !py::truthy(get(r, "ok"))).cloned().collect();
        if !failed.is_empty() {
            py::set(&mut feedback, "failed_step", failed[0].clone());
        }
        py::set(&mut feedback, "steps_done", json!(py::list(get(&result, "steps")).iter().filter(|r| py::truthy(get(r, "ok"))).count()));
        py::set(&mut feedback, "text", s(text::head(&py::str_or_empty(get(&result, "text")), 1500)));
        // What each step did, as the page showed it: one call tells the model what the page answers to
        // each action (collaudo-app, build 20: six check_web calls typing different values, after the
        // first had passed, because only the final page came back).
        let done = py::list(get(&result, "steps"));
        if !done.is_empty() {
            py::set(&mut feedback, "page_before", s(text::head(&py::str_or_empty(get(&result, "text_before")), 300)));
            let after: Vec<Value> = done.iter().map(|r| json!({
                "step": get(r, "step"), "action": get(r, "action"), "target": get(r, "target"), "text": get(r, "text"),
                "ok": get(r, "ok"), "page_after": text::head(&py::str_or_empty(get(r, "page_text")), 300)})).collect();
            py::set(&mut feedback, "after_each_step", Value::Array(after));
        }
        Ok(feedback)
    }

    pub async fn observe_app(&self, h: &Host<'_>, seconds: &Value, keys: &Value, screen: &Value, screen_after: &Value, turn: i64) -> JR<Value> {
        if !py::truthy(&self.contract_get("needs_launch")) || !h.workspace.has("observe_app") {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("not_a_window_app"))]));
        }
        let raw = py::str_of(seconds);
        let seconds = if text::strip(&raw).is_empty() {
            py::float(6.0)
        } else {
            match parse_float(&raw) {
                Some(x) => py::float(x),
                None => return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_seconds"))])),
            }
        };
        let (rebuilt, failure) = self.rebuild_if_stale(h, turn).await?;
        if let Some(failure) = failure {
            return Ok(failure);
        }
        let state = self.source_state(h)?;
        let clean = |v: &Value| s(&py::str_of(v).replace([' ', '#'], ""));
        let observing = monotonic();
        let result = h
            .workspace
            .observe_app(seconds, s(&py::str_of(keys).replace(' ', "")), h.cancel.as_value(), clean(screen), clean(screen_after))
            .await?;
        self.spent("observe", observing);
        let frames = if py::truthy(get(&result, "frames")) { py::list(get(&result, "frames")).to_vec() } else { Vec::new() };
        self.history_push(dict(vec![
            ("phase", s("observe")),
            ("ok", get(&result, "ok").clone()),
            ("frames", json!(frames.len())),
            ("reason", get(&result, "reason").clone()),
        ]));
        let written = get(&result, "working_directory_writes").clone();
        self.tl(|t| t.working_directory_writes = py::truthy(&written).then(|| (state.clone(), written.clone())));
        if py::truthy(get(&result, "ok")) && !frames.is_empty() {
            self.tl(|t| t.observed_state = Some(state));
        }
        let mut feedback = dict(vec![("ok", json!(py::truthy(get(&result, "ok")))), ("frames_recorded", json!(frames.len()))]);
        if py::truthy(&written) {
            py::set(&mut feedback, "working_directory_writes", written.clone());
            py::set(&mut feedback, "detail", s(dt::WORKING_DIRECTORY_NOTE));
        }
        for key in ["reason", "exit_code", "timed_out"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false))) {
                py::set(&mut feedback, key, v.clone());
            }
        }
        let noise = ["Connection invalid", "NSXPCSharedListener", "hiservices-xpcservice", "sandbox_extension_issue"];
        let stderr_text = py::str_or_empty(get(&result, "stderr"));
        let stderr: Vec<&str> = py::splitlines(&stderr_text).into_iter().filter(|line| !noise.iter().any(|w| line.contains(w))).collect();
        let stderr = stderr.join("\n");
        if let Some(rebuilt) = &rebuilt {
            py::set(&mut feedback, "rebuilt_first", s(rebuilt));
        }
        py::set(&mut feedback, "timeline", Value::Array(dt::frame_timeline(&frames, 8)?));
        let sizes: Vec<(Value, Value)> = frames
            .iter()
            .filter(|f| py::is_dict(f) && (get(f, "width").is_number() || get(f, "width").is_boolean()))
            .map(|f| (get(f, "width").clone(), get(f, "height").clone()))
            .collect();
        if let Some((width, height)) = sizes.last() {
            py::set(&mut feedback, "window", dict(vec![("width", dt::py_round(width)?), ("height", dt::py_round(height)?)]));
        }
        let captures: Vec<Value> = match get(&result, "captures") {
            v if py::truthy(v) => py::list(v).iter().filter(|c| py::is_dict(c) && get(c, "colors").is_array()).cloned().collect(),
            _ => Vec::new(),
        };
        if !captures.is_empty() {
            // What the app's own capture_screen received (run 2: the agent had to infer its window was in it).
            let mut picked: Vec<&Value> = vec![&captures[0]];
            let rest = &captures[1..];
            picked.extend(rest[rest.len().saturating_sub(2)..].iter());
            let mut shown_captures = Vec::new();
            for c in picked {
                let t = if py::has(c, "t") { get(c, "t").clone() } else { json!(0) };
                let t = dt::py_float(&t)?;
                let mut colors = Vec::new();
                for pair in py::list(get(c, "colors")).iter().take(8) {
                    let items = crate::developer_review_v2::pyv::iter(pair).map_err(JobError::from)?;
                    if items.len() != 2 {
                        let n = items.len();
                        return Err(JobError::value(if n > 2 { "too many values to unpack (expected 2)".to_string() } else { format!("not enough values to unpack (expected 2, got {n})") }));
                    }
                    colors.push(format!("{} {}%", py::fstr(&items[0]), dt::format_g(&items[1])?));
                }
                shown_captures.push(dict(vec![
                    ("t", py::float(dt::round1(t))),
                    ("size", s(&format!("{}x{}", py::fstr(get(c, "width")), py::fstr(get(c, "height"))))),
                    ("colors", s(&colors.join(", "))),
                ]));
            }
            py::set(&mut feedback, "screen_captures", Value::Array(shown_captures));
        }
        let screen_text = py::str_of(screen).replace([' ', '#'], "");
        let shown: Vec<&str> = screen_text.split(',').filter(|c| !c.is_empty()).collect();
        if !shown.is_empty() && py::truthy(get(&result, "ok")) {
            let mut phases = vec![format!("from the start: exactly {} flat colors #{}", shown.len(), shown.join(", #"))];
            if py::truthy(screen_after) {
                let after_text = py::str_of(screen_after).replace([' ', '#'], "");
                let Some((at, after)) = after_text.split_once(':') else {
                    return Err(JobError::value("not enough values to unpack (expected 2, got 1)"));
                };
                let later: Vec<&str> = after.split(',').filter(|c| !c.is_empty()).collect();
                phases.push(format!("from second {at}: exactly {} flat colors #{}", later.len(), later.join(", #")));
            }
            let received = if captures.is_empty() { "" } else { "screen_captures shows the colours the app's capture really received. " };
            py::set(&mut feedback, "known_input", s(&format!("The host covered the display with {} (equal vertical stripes). The menu bar, the Dock when shown and the app's own window stay above the stripes, and a capture of the screen includes them: {received}Compare the window's answers in the timeline with this, value by value. If they do not match what the request asks the app to report about this screen, the app is wrong: find the cause and fix it before finish.", phases.join("; "))));
        }
        if !text::strip(&stderr).is_empty() {
            py::set(&mut feedback, "stderr", s(&tail(&dt::failure_focus(&stderr), 1500)));
        }
        Ok(feedback)
    }

    /// A recorded run: ['/bin/sh', '-c', line] goes through the shell, anything else is one
    /// program.
    pub async fn run_argv(&self, h: &Host<'_>, argv: &[Value], timeout: Value, stdin: Value) -> JR<Value> {
        if argv.len() == 3 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]) {
            return h.workspace.run_shell(argv[2].clone(), h.cancel.as_value(), timeout, stdin).await;
        }
        h.workspace.run_command(Value::Array(argv.to_vec()), Some(h.cancel.as_value()), timeout, Some(stdin)).await
    }

    /// The run for a command line: one allowlisted program with plain arguments keeps the direct
    /// path (python -I, argument checks); with the shell on, anything else is a shell line,
    /// including what shlex cannot split (a here-document with an apostrophe). ValueError when
    /// neither fits.
    pub fn command_argv(&self, command: &str) -> JR<Vec<Value>> {
        let argv = pycompat::shlex::split(command, false).ok();
        let plain = argv.as_ref().is_some_and(|a| !a.is_empty() && (dt::COMMAND_TOOLS.contains(&a[0].as_str()) || a[0] == "build/app"));
        if self.a().shell && !text::strip(command).is_empty() && (argv.is_none() || !plain || dt::shell_syntax(command)) {
            // argv[0] of an empty split raises IndexError in Python; an empty command line never
            // reaches here (strip() is empty).
            if argv.as_ref().is_some_and(|a| a.is_empty()) {
                return Err(JobError::raise("IndexError", "list index out of range"));
            }
            return Ok(vec![s(dt::SHELL_ARGV[0]), s(dt::SHELL_ARGV[1]), s(command)]);
        }
        match argv {
            None => Err(JobError::value("invalid_command")),
            Some(a) => Ok(a.into_iter().map(Value::String).collect()),
        }
    }

    pub async fn run_command(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value) -> JR<Value> {
        self.run_command_with(h, command, turn, stdin, true).await
    }

    /// The id of a background command that has not ended yet.
    pub fn background_running(&self) -> Option<u64> {
        self.st().tl.background.iter().find(|r| r.handle.finished().is_none()).map(|r| r.id)
    }

    /// Stop every background command (finish, the job's end); their results are no longer read.
    pub fn stop_background(&self) {
        let runs = std::mem::take(&mut self.st().tl.background);
        for run in &runs {
            run.handle.stop();
        }
        // The sandbox is free again only once each run has ended (its process group is killed at once).
        let started = std::time::Instant::now();
        while runs.iter().any(|r| r.handle.finished().is_none()) && started.elapsed() < std::time::Duration::from_secs(10) {
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    }

    /// `run_command` with background "true": the same approval and sandbox, at most
    /// [`dt::BACKGROUND_LIMIT_S`], and the turn goes on; command_status reads it.
    pub async fn start_background(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value) -> JR<Value> {
        let refuse = |reason: &str, detail: &str| dict(vec![("ok", json!(false)), ("reason", s(reason)), ("detail", s(detail))]);
        if !self.a().shell {
            return Ok(refuse("background_unavailable", "This job runs one program at a time without a shell: run the command without background."));
        }
        if let Some(id) = self.background_running() {
            return Ok(refuse("background_running", &format!("Background command {id} is still running: read it with command_status, or stop it first.")));
        }
        if text::strip(command).is_empty() || command.contains('\0') {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command"))]));
        }
        if !stdin.is_null() && !py::is_str(stdin) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command_input"))]));
        }
        let argv = match self.command_argv(command) {
            Ok(argv) => argv,
            Err(e) if e.is_exception() => return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command"))])),
            Err(e) => return Err(e),
        };
        if let Some(denied) = self.approve(h, &argv, command, turn).await? {
            return Ok(denied);
        }
        let stdin_bytes = if stdin.is_null() { None } else { Some(py::encode(stdin)?) };
        let limit = (dt::BACKGROUND_LIMIT_S as f64).min(self.remaining(h)?.max(1.0));
        let Some(handle) = h.workspace.start_shell(command, limit, stdin_bytes)? else {
            return Ok(refuse("background_unavailable", "This workspace cannot run commands in the background: run the command without background."));
        };
        let ports = handle.ports();
        let id = self.tl(|t| {
            t.background_ids += 1;
            let id = t.background_ids;
            t.background.push(BackgroundRun { id, command: command.to_string(), handle, read: 0 });
            id
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("background")), ("id", json!(id)), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        let mut detail = format!("Started. Read its output with command_status id=\"{id}\"; it stops after {} minutes, at finish, or with stop=\"true\".", dt::BACKGROUND_LIMIT_S / 60);
        if let Some(first) = ports.first() {
            detail.push_str(&format!(" A server it starts must listen on 127.0.0.1 at one of ports (its $EARENDEL_TEST_PORTS); while it runs, run_command can connect to these numbers, e.g. http://127.0.0.1:{first}/ (a later command's own $EARENDEL_TEST_PORTS are other ports)."));
        }
        let mut out = dict(vec![("ok", json!(true)), ("id", json!(id)), ("running", json!(true)), ("detail", s(&detail))]);
        if !ports.is_empty() {
            py::set(&mut out, "ports", json!(ports));
        }
        Ok(out)
    }

    /// `command_status`: what a background command printed since the last call and, once it has
    /// ended, how; `stop` ends it first. An ended command is reported once, then forgotten.
    pub fn command_status(&self, h: &Host<'_>, id: &str, stop: bool) -> Value {
        let found = id.trim().parse::<u64>().ok().and_then(|n| self.st().tl.background.iter().find(|r| r.id == n).cloned());
        let Some(run) = found else {
            let ids: Vec<u64> = self.st().tl.background.iter().map(|r| r.id).collect();
            return dict(vec![("ok", json!(false)), ("reason", s("unknown_command_id")), ("running", json!(ids))]);
        };
        if stop {
            run.handle.stop();
            // The process group is killed at once; wait briefly for the run to report.
            let started = std::time::Instant::now();
            while run.handle.finished().is_none() && started.elapsed() < std::time::Duration::from_secs(5) {
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
        }
        let ended = run.handle.finished();
        let (text, next, missed) = run.handle.output_since(run.read);
        let root = self.root_prefix(h).unwrap_or_default();
        let mut out = dict(vec![("ok", json!(true)), ("id", json!(run.id)), ("running", json!(ended.is_none()))]);
        let cap = self.tcfg().output_excerpt_bytes;
        py::set(&mut out, "output", s(&dt::excerpt(&without_root(&s(&text), &root), cap)));
        if missed > 0 {
            py::set(&mut out, "missed_bytes", json!(missed));
        }
        self.tl(|t| {
            if let Some(r) = t.background.iter_mut().find(|r| r.id == run.id) {
                r.read = next;
            }
            if ended.is_some() {
                t.background.retain(|r| r.id != run.id);
            }
        });
        if let Some(result) = ended {
            for key in ["exit_code", "timed_out", "cancelled", "reason"] {
                if !get(&result, key).is_null() {
                    py::set(&mut out, key, get(&result, key).clone());
                }
            }
        }
        out
    }

    /// Impostazioni › Sicurezza › Approvazione dei comandi for one command: None when it may run,
    /// else the result the model reads.
    async fn approve(&self, h: &Host<'_>, argv: &[Value], command: &str, turn: i64) -> JR<Option<Value>> {
        let Some(gate) = crate::command_approval::installed() else { return Ok(None) };
        let words: Vec<String> = argv.iter().map(py::str_of).collect();
        let left = (self.remaining(h)? - 30.0).max(0.0);
        let cancel = h.cancel;
        let chat = self.st().tl.chat_id.clone();
        if crate::command_approval::approved_with(gate, &words, "lavoro", &chat, left, &|| cancel.is_set()).await {
            return Ok(None);
        }
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("command_denied")), ("command", s(text::head(&text::split_ws(command).join(" "), 200)))]));
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        Ok(Some(dict(vec![("ok", json!(false)), ("reason", s(crate::command_approval::DENIED)), ("detail", s(crate::command_approval::DENIED_DETAIL))])))
    }

    /// `run_command(command, turn, stdin, rebuild)`.
    pub async fn run_command_with(&self, h: &Host<'_>, command: &str, turn: i64, stdin: &Value, rebuild: bool) -> JR<Value> {
        let argv = match self.command_argv(command) {
            Ok(argv) => argv,
            Err(e) if e.is("ValueError") => return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command"))])),
            Err(e) => return Err(e),
        };
        if !stdin.is_null() && !py::is_str(stdin) {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command_input"))]));
        }
        let mut rebuilt = None;
        if rebuild && dt::runs_app(command) {
            let (note, failure) = self.rebuild_if_stale(h, turn).await?;
            if let Some(failure) = failure {
                return Ok(failure);
            }
            rebuilt = note;
        }
        // Impostazioni › Sicurezza › Approvazione dei comandi: the job waits for the person's yes
        // (never past its deadline); a no is a result the model reads, and nothing runs.
        if let Some(denied) = self.approve(h, &argv, command, turn).await? {
            return Ok(denied);
        }
        let stdin_bytes = if stdin.is_null() { Value::Null } else { py::bytes_value(&py::encode(stdin)?) };
        let timeout = py_min(json!(120), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, stdin_bytes).await?;
        let is_shell = argv.len() >= 2 && argv[0].as_str() == Some(dt::SHELL_ARGV[0]) && argv[1].as_str() == Some(dt::SHELL_ARGV[1]);
        let program = if is_shell { s("sh") } else { argv.first().cloned().unwrap_or(s("")) };
        let root = self.root_prefix(h)?;
        let mut row = dict(vec![("step", json!(turn)), ("phase", s("command")), ("program", program)]);
        if let Some(m) = py::plain_dict(&result) {
            for (k, v) in m {
                if !["artifacts", "stdout", "stderr"].contains(&k.as_str()) {
                    py::set(&mut row, k, v.clone());
                }
            }
        }
        // The run as typed and the head of what it printed: the delivery quotes a real run (S4, 2026-10-28).
        let stdout = if py::truthy(get(&result, "stdout")) { py::str_of(get(&result, "stdout")) } else { String::new() };
        py::set(&mut row, "command", s(text::head(&text::split_ws(command).join(" "), 200)));
        py::set(&mut row, "with_stdin", json!(!stdin.is_null()));
        py::set(&mut row, "stdout_head", s(text::head(&stdout.replace(&root, ""), 200)));
        self.history_push(row);
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        let blocked = ["command_not_allowed", "invalid_command", "missing_built_program", "command_path_outside_project", "workspace_busy"];
        if !argv.is_empty() && !get(&result, "reason").as_str().is_some_and(|r| blocked.contains(&r)) {
            self.note_input_run(h, &argv, stdin)?;
            if argv.len() > 1 && argv[0].as_str().is_some_and(|p| ["python3", "python", "node"].contains(&p)) {
                let snapshot = self.source_snapshot(h)?;
                if snapshot.contains_key(&py::str_of(&argv[1])) {
                    let run = dict(vec![("argv", Value::Array(argv.clone())), ("stdin", stdin.clone())]);
                    self.tl(|t| t.program_run = Some(run));
                }
            }
        }
        let root = self.root_prefix(h)?;
        let mut feedback = dict(vec![
            ("ok", json!(py::truthy(get(&result, "ok")))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if let Some(rebuilt) = &rebuilt {
            py::set(&mut feedback, "rebuilt_first", s(rebuilt));
        }
        if let Some(note) = self.stray_note(h)? {
            py::set(&mut feedback, "host_note", s(&note));
        } else if get(&result, "reason").as_str() != Some("command_not_allowed")
            && py::str_or_empty(get(&result, "stderr")).to_lowercase().contains("operation not permitted")
        {
            // A plain command too (final28r H-046: `mkdir -p x` alone), and the way for a binary
            // file, which write_file cannot hold: the job had base64-encoded a picture for 29 minutes.
            py::set(&mut feedback, "host_note", s("The sandbox refused that: commands read the project, write only in build/ and reach only the loopback ports in $EARENDEL_TEST_PORTS. Create or change project text files and folders with write_file or apply_edit. A binary file (an image, an archive) is copied inside build/ with cp, for example cp build/in/photo.png build/1234.png; say in your answer where it is. A program that keeps its own data file (a list, a saved state) keeps it where the person runs it, never under build/: to try it here, run it from a folder under build/, for example mkdir -p build/try && cd build/try && python3 ../../main.py; the host's checks run it in a fresh folder the same way."));
        }
        for key in ["reason", "commands"] {
            if py::truthy(get(&result, key)) {
                py::set(&mut feedback, key, get(&result, key).clone());
            }
        }
        let cap = self.tcfg().output_excerpt_bytes;
        for stream in ["stdout", "stderr"] {
            if py::truthy(get(&result, stream)) {
                py::set(&mut feedback, stream, s(&dt::excerpt(&without_root(get(&result, stream), &root), cap)));
            }
        }
        Ok(feedback)
    }

    /// Metamorphic input test (M1.12): the same data written as real exports differ, so a weak
    /// model sees a concrete wrong output instead of having to imagine the variation.
    pub async fn try_input_variants(&self, h: &Host<'_>, command: &str, path: &Value, how: &str, turn: i64) -> JR<Value> {
        use earendel_core::developer_variants as variants;
        if how != "file" && how != "stdin" {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_how")), ("allowed", json!(["file", "stdin"]))]));
        }
        let rows = h.workspace.list_files()?;
        let mut files: Vec<String> = py::list(&rows).iter().map(|r| py::str_of(get(r, "path"))).collect();
        files.sort();
        files.dedup();
        let path_text = py::str_of(path);
        let in_files = files.contains(&path_text);
        if !in_files && !(path_text.starts_with("build/") && self.build_text(h, path)?.is_some()) {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("file_missing")),
                ("files", json!(files)),
                ("detail", s("input must be a project file or a text file you wrote under build/.")),
            ]));
        }
        let Ok(argv) = pycompat::shlex::split(command, false) else {
            return Ok(dict(vec![("ok", json!(false)), ("reason", s("invalid_command"))]));
        };
        if how == "file" && !argv.contains(&path_text) {
            return Ok(dict(vec![
                ("ok", json!(false)),
                ("reason", s("input_not_in_command")),
                ("detail", s(&format!("{path_text} must appear as its own argument of command, or pass how=stdin."))),
            ]));
        }
        let read = if in_files { h.workspace.read_file(path).map(|t| Some(py::str_of(&t))) } else { self.build_text(h, path) };
        let content = match read {
            Ok(Some(t)) => t,
            // str(None) of a build/ file that went away between the two reads, as Python would use it.
            Ok(None) => "None".to_string(),
            Err(e) if e.is("OSError") || e.is("ValueError") => return Ok(dict(vec![("ok", json!(false)), ("reason", s("unreadable_input"))])),
            Err(e) => return Err(e),
        };
        if argv.iter().any(|a| a == "build/app") {
            let (_, failure) = self.rebuild_if_stale(h, turn).await?;
            if let Some(failure) = failure {
                return Ok(failure);
            }
        }
        let run = |name: String, payload: Vec<u8>| {
            let args: Vec<Value> = if how == "file" { argv.iter().map(|a| s(if *a == path_text { &name } else { a })).collect() } else { argv.iter().map(|a| s(a)).collect() };
            async move {
                let timeout = py_min(json!(120), py::float(self.remaining(h)?));
                let stdin = if how == "stdin" { py::bytes_value(&payload) } else { Value::Null };
                let result = h.workspace.run_command(Value::Array(args), Some(h.cancel.as_value()), timeout, Some(stdin)).await?;
                if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
                    return Err(JobError::cancelled());
                }
                Ok::<Value, JobError>(result)
            }
        };
        let original = run(path_text.clone(), content.clone().into_bytes()).await?;
        let original_stdout = py::str_or_empty(get(&original, "stdout"));
        if !py::truthy(get(&original, "ok")) || variants::lines(&original_stdout).is_empty() {
            let mut out = dict(vec![
                ("ok", json!(false)),
                ("reason", s(if !py::truthy(get(&original, "ok")) { "original_input_failed" } else { "no_output" })),
                ("exit_code", get(&original, "exit_code").clone()),
                ("timed_out", json!(py::truthy(get(&original, "timed_out")))),
            ]);
            if py::truthy(get(&original, "reason")) {
                py::set(&mut out, "run_reason", get(&original, "reason").clone());
            }
            py::set(&mut out, "stderr", s(&dt::excerpt(&py::str_or_empty(get(&original, "stderr")), 1024)));
            py::set(&mut out, "detail", s("The program must first work on this input and print its result: this tool compares what it prints on the original input with what it prints on each variant."));
            return Ok(out);
        }
        let (made, skipped) = variants::variants(&content);
        let folder = "build/input-variants";
        let mut rows_out: Vec<String> = Vec::new();
        let mut differences: Vec<Value> = Vec::new();
        let mut unrun: Vec<Value> = Vec::new();
        let base_name = path_text.rsplit('/').next().unwrap_or(&path_text).to_string();
        let outcome: JR<()> = async {
            h.workspace.remove_output(folder)?;
            for variant in &made {
                if self.remaining(h)? < 60.0 {
                    unrun.push(variant["name"].clone());
                    continue;
                }
                let target = format!("{folder}/{}/{base_name}", py::str_of(&variant["name"]));
                let vtext = py::str_of(&variant["text"]);
                h.workspace.write_output(&target, &py::bytes_value(vtext.as_bytes()))?;
                let result = run(target.clone(), vtext.clone().into_bytes()).await?;
                let output = py::str_or_empty(get(&result, "stdout")).replace(&target, &path_text);
                let subs = variant["subs"].as_object().cloned().unwrap_or_default();
                let status = if py::truthy(get(&result, "timed_out")) {
                    "timed out".to_string()
                } else if !py::truthy(get(&result, "ok")) {
                    format!("failed (exit {})", py::fstr(get(&result, "exit_code")))
                } else if variants::same_output(&original_stdout, &output, &subs) {
                    "same".to_string()
                } else {
                    "changed".to_string()
                };
                rows_out.push(format!("{} | {} | {}", py::str_of(&variant["name"]), status, py::str_of(&variant["what"])));
                if status != "same" && differences.len() < 3 {
                    let shown: String = py::splitlines_keepends(vtext.trim_start_matches('\u{feff}')).into_iter().take(3).collect();
                    let mut diff = dict(vec![("variant", variant["name"].clone()), ("input_starts", s(text::head(&shown, 300)))]);
                    if status == "changed" {
                        py::set(&mut diff, "output_diff", json!(variants::diff(&original_stdout, &output, 12)));
                    } else {
                        py::set(&mut diff, "stderr", s(&tail(&dt::failure_focus(&py::str_or_empty(get(&result, "stderr"))), 800)));
                    }
                    differences.push(diff);
                }
            }
            Ok(())
        }
        .await;
        match outcome {
            Ok(()) => {}
            Err(e) if e.is("OSError") || e.is("ValueError") => {
                return Ok(dict(vec![("ok", json!(false)), ("reason", s("variants_not_written")), ("detail", s(text::head(e.message(), 200)))]));
            }
            Err(e) => return Err(e),
        }
        let bad: Vec<String> = rows_out.iter().filter(|r| !r.contains(" | same | ")).map(|r| r.split(" | ").next().unwrap_or("").to_string()).collect();
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("input_variants")), ("run", json!(rows_out.len())), ("not_same", json!(bad))]));
        let mut grouped: Vec<(String, Vec<String>)> = Vec::new();
        for item in &skipped {
            let why = py::str_of(&item["why"]);
            let name = py::str_of(&item["name"]);
            match grouped.iter_mut().find(|(w, _)| *w == why) {
                Some(slot) => slot.1.push(name),
                None => grouped.push((why, vec![name])),
            }
        }
        let mut feedback = dict(vec![
            ("ok", json!(bad.is_empty() && unrun.is_empty())),
            ("variants", s(&format!("variant | output | what\n{}", rows_out.join("\n")))),
        ]);
        if !differences.is_empty() {
            py::set(&mut feedback, "differences", Value::Array(differences));
            py::set(&mut feedback, "note", s(&format!("{} Each variant stays in {folder}/<variant>/ for run_command.", dt::VARIANTS_NOTE)));
        }
        if !skipped.is_empty() {
            py::set(&mut feedback, "not_applicable", Value::Array(grouped.iter().map(|(why, names)| s(&format!("{}: {}", names.join(", "), why))).collect()));
        }
        if !unrun.is_empty() {
            py::set(&mut feedback, "not_run", Value::Array(unrun));
        }
        Ok(feedback)
    }

    /// Run the delivered program as its user would (developer_acceptance); blocking failures.
    pub async fn acceptance(&self, h: &Host<'_>, turn: i64) -> JR<Vec<Value>> {
        use crate::developer_acceptance as acc;
        if !self.st().tl.acceptance_asked {
            self.tl(|t| t.acceptance_asked = true);
            let contract = self.contract();
            let mut messages = acc::spec_messages(py::idx(&contract, "request")?, py::idx(&contract, "runtime")?);
            // Examples of a program that reads the clock follow today's date (live 2026-10-30).
            if let (Some(today), Some(user)) = (&h.today, messages.get_mut(1).and_then(|m| m.get_mut("content"))) {
                *user = json!(format!("{}\n{today}", user.as_str().unwrap_or("")));
            }
            let generator = SpecGenerator { job: self, h, messages };
            let outcome = async {
                let (value, metrics) = py::unpack2(self.generation(h, &generator, json!([])).await?)?;
                let spec = acc::validate_spec(&value).map_err(JobError::from)?;
                // Only outputs the request itself states are compared literally (live test, final5).
                let (spec, dropped) = if spec.is_null() { (spec, Vec::new()) } else { acc::stated_examples(&spec, py::idx(&contract, "request")?) };
                Ok::<_, JobError>((value, metrics, spec, dropped))
            }
            .await;
            match outcome {
                Ok((value, metrics, spec, dropped)) => {
                    self.tl(|t| t.acceptance_spec = spec.clone());
                    let examples = get(&value, "examples");
                    let listed = |v: &Value| -> JR<Value> {
                        if py::truthy(v) { Ok(Value::Array(crate::developer_review_v2::pyv::iter(v).map_err(JobError::from)?)) } else { Ok(json!([])) }
                    };
                    let command = listed(get(&value, "command"))?;
                    let mut example_args = Vec::new();
                    if py::truthy(examples) {
                        for e in crate::developer_review_v2::pyv::iter(examples).map_err(JobError::from)? {
                            if py::is_dict(&e) {
                                example_args.push(listed(get(&e, "args"))?);
                            }
                        }
                    }
                    example_args.truncate(10);
                    self.history_push(dict(vec![
                        ("step", json!(turn)),
                        ("phase", s("acceptance_spec")),
                        ("ok", json!(true)),
                        ("applicable", json!(!spec.is_null())),
                        ("metrics", metrics),
                        ("examples", json!(if py::truthy(examples) { py::list(examples).len() } else { 0 })),
                        ("oracle", json!(py::truthy(get(&value, "oracle")))),
                        // Kept so a refusal can be replayed (session C: Medium ml-kmeans, 2026-10-26).
                        ("command", command),
                        ("example_args", Value::Array(example_args)),
                        ("spec_examples", spec_examples(&value)?),
                        ("examples_not_stated", json!(dropped.len())),
                    ]));
                }
                Err(error) if error.is("ValueError") || error.is("OSError") => {
                    if error.message() == "developer_deadline" {
                        return Err(error);
                    }
                    let reason = py::or(error.message(), &error.type_name()).to_string();
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("acceptance_spec")), ("ok", json!(false)), ("reason", s(&reason))]));
                }
                Err(error) => return Err(error),
            }
        }
        let mut spec = self.st().tl.acceptance_spec.clone();
        if spec.is_null() {
            return Ok(Vec::new());
        }
        // The command was written before the code: it runs the program actually delivered.
        if spec["command"].is_array() {
            spec["command"] = crate::developer_checker::resolve_command(&spec["command"], &crate::developer_checker::source_paths(h.workspace));
        }
        self.phase(h, "Progetto: provo il programma come lo userebbe la persona.").await?;
        let workspace = crate::jobs_bridge::AccWorkspace(h.workspace);
        let factory = crate::jobs_bridge::AccFactory(h.workspace);
        let request = self.contract_get("request");
        let report = acc::check_for_request(&workspace, &spec, &h.cancel.as_value(), &factory, request.as_str().unwrap_or("")).await.map_err(JobError::from)?;
        let snapshot = Value::Object(self.source_snapshot(h)?);
        let fingerprint = acc::source_fingerprint(&snapshot).map_err(JobError::from)?;
        let mut failures: Vec<Value> = py::list(&report["examples"]).to_vec();
        let disagreements = py::list(&report["disagreements"]).to_vec();
        let waived = !disagreements.is_empty() && !self.st().tl.acceptance_waived.is_empty();
        if !disagreements.is_empty() && !waived {
            failures.extend(disagreements.iter().cloned());
            self.tl(|t| {
                t.acceptance_waived.insert(fingerprint.clone());
            });
        }
        let unvalidated = if py::has(&report, "unvalidated") { report["unvalidated"].clone() } else { json!([]) };
        let mut row = vec![
            ("step", json!(turn)),
            ("phase", s("acceptance")),
            ("ok", json!(failures.is_empty())),
            ("ran", report["ran"].clone()),
            ("oracle", report["oracle"].clone()),
        ];
        // Why an oracle was rejected, when it was (S2 analysis: 9 rejections, no reason kept).
        if py::truthy(get(&report, "oracle_reason")) {
            row.push(("oracle_reason", report["oracle_reason"].clone()));
        }
        row.extend([
            ("example_failures", report["examples"].clone()),
            ("disagreements", report["disagreements"].clone()),
            ("waived", json!(waived)),
            ("unvalidated_disagreements", unvalidated),
        ]);
        self.history_push(dict(row));
        if !failures.is_empty() {
            let blocks = self.tl(|t| {
                t.acceptance_blocks += 1;
                t.acceptance_blocks
            });
            if blocks > self.tcfg().acceptance_blocks_per_job {
                // What the person reads with the delivery: plain Italian, not the host's English.
                let concern = acc::acceptance_concern(&failures);
                self.tl(|t| t.review_concerns = s(&concern));
                self.history_push(dict(vec![
                    ("step", json!(turn)),
                    ("phase", s("acceptance_overridden")),
                    ("blocks", json!(blocks)),
                    ("concern", s(text::head(&concern, 500))),
                ]));
                return Ok(Vec::new());
            }
        }
        Ok(failures)
    }

    /// The project's own Python tests, run as they are: each file loaded from its folder with the
    /// project on the import path, as the `python_test` profile does (run_command runs in build/).
    /// (passed, seconds, output tail); `None` when they cannot be run here.
    async fn run_existing_tests(&self, h: &Host<'_>, files: &[String], limit: f64) -> Option<(bool, f64, String)> {
        let mut argv = vec![s("python3"), s("-B"), s("-c"), s(EXISTING_TESTS_CODE)];
        argv.extend(files.iter().map(|f| s(f)));
        let started = monotonic();
        let result = h.workspace.run_command(Value::Array(argv), Some(Value::Null), json!(limit), None).await.ok()?;
        if get(&result, "exit_code").is_null() && !py::truthy(get(&result, "timed_out")) {
            return None;
        }
        let output = format!("{}\n{}", py::str_or_empty(get(&result, "stdout")), py::str_or_empty(get(&result, "stderr")));
        Some((get(&result, "exit_code") == &json!(0), monotonic() - started, text::tail(output.trim(), 1500).to_string()))
    }

    /// Once, before the job changes anything: the project's existing Python tests and whether they
    /// pass (live test final17: a job rewrote main.py, the project's test_main.py then failed on an
    /// ImportError, and the delivery said "verificato"). Only tests that pass now are held to it.
    pub async fn measure_existing_tests(&self, h: &Host<'_>) {
        if self.st().tl.existing_measured || self.contract_get("runtime").as_str() != Some("python") {
            return;
        }
        self.tl(|t| t.existing_measured = true);
        let files: Vec<String> = match h.workspace.list_files() {
            Ok(list) => py::list(&list).iter().map(|r| py::str_of(if py::is_dict(r) { get(r, "path") } else { r })).filter(|p| is_existing_test(p)).collect(),
            Err(_) => return,
        };
        if files.is_empty() {
            return;
        }
        if let Some((true, seconds, _)) = self.run_existing_tests(h, &files, 300.0).await {
            self.history_push(dict(vec![("phase", s("existing_tests")), ("ok", json!(true)), ("files", json!(files)), ("seconds", py::float(dt::round1(seconds)))]));
            self.tl(|t| t.existing_tests = Some((files, seconds)));
        }
    }

    /// At finish: the existing tests that passed at the start must still pass; otherwise the reason
    /// goes back to Arc and the job is not verified.
    async fn existing_tests_problem(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        let Some((files, seconds)) = self.st().tl.existing_tests.clone() else { return Ok(None) };
        let still: Vec<String> = files.into_iter().filter(|f| h.workspace.read_file(&s(f)).is_ok()).collect();
        let outcome = self.run_existing_tests(h, &still, existing_tests_limit(seconds)).await;
        let (passed, output) = match outcome {
            Some((ok, _, output)) => (ok && still.len() == self.st().tl.existing_tests.as_ref().map_or(0, |e| e.0.len()), output),
            None => (false, "the existing tests could not be run".to_string()),
        };
        if passed {
            return Ok(None);
        }
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("existing_tests")), ("ok", json!(false)), ("output", s(&output))]));
        Ok(Some(dict(vec![
            ("ok", json!(false)),
            ("verified", json!(false)),
            ("stage", s("existing_tests")),
            ("output", s(&output)),
            ("note", s("Tests the project already had passed before this job and fail now (or one was removed). Restore what they use (functions, names, files) unless the request asked to remove it, then finish.")),
        ])))
    }

    pub async fn finish(&self, h: &Host<'_>, summary: &Value, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        let chars = pyobj::py_str(summary).map(|t| t.units().len()).unwrap_or(0);
        if chars > dt::SUMMARY_MAX_CHARS {
            let over = chars - dt::SUMMARY_MAX_CHARS;
            return Ok((
                Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("summary_too_long")),
                    ("limits", json!({"max_chars": dt::SUMMARY_MAX_CHARS})),
                    ("chars", json!(chars)),
                    ("detail", s(&format!("The summary has {chars} characters, at most {}: shorten it by at least {over}.", dt::SUMMARY_MAX_CHARS))),
                ])),
                None,
            ));
        }
        if !self.source_snapshot(h)?.values().any(|t| !text::strip(&py::str_of(t)).is_empty()) {
            return Ok((Some(dict(vec![("ok", json!(false)), ("reason", s("source_creation_required"))])), None));
        }
        self.tl(|t| {
            t.finish_attempts += 1;
            t.first_finish_at.get_or_insert_with(monotonic);
            t.rework_open = false;
        });
        if self.run_only() {
            return self.run_only_report(h, turn).await;
        }
        self.progress_event(h, Some("check"), true, vec![]);
        self.phase(h, "Progetto: eseguo build e test.").await?;
        self.st().feedback = Vec::new();
        let mut seen = BTreeSet::new();
        for check in self.mandatory_checks(h)? {
            let identity = self.canonical_check(h, &check)?;
            if seen.contains(&identity) {
                continue;
            }
            seen.insert(identity);
            self.progress_event(h, None, true, vec![("checks_started", self.bump("checks_started"))]);
            let row = self.run_one_check(h, &check, turn, "finish").await?;
            self.st().feedback.push(row);
        }
        let feedback = self.st().feedback.clone();
        let failing: Vec<&Value> = feedback.iter().filter(|row| !py::truthy(get(row, "ok"))).collect();
        if !failing.is_empty() && failing.iter().all(|row| dt::host_problem(get(row, "reason"))) {
            // The model cannot fix the Mac (2026-10-20: 43 finish calls on an old Node): stop clearly.
            let reason = py::idx(failing[0], "reason")?.clone();
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("failure")), ("ok", json!(false)), ("reason", s("host_prerequisite")), ("detail", reason.clone())]));
            let st = self.st();
            return Ok((
                None,
                Some(dict(vec![
                    ("ok", json!(false)),
                    ("reason", s("host_prerequisite")),
                    ("detail", reason),
                    ("history", Value::Array(st.history.clone())),
                    ("review_status", s(&st.review_status)),
                    ("model_review", st.review_report.clone()),
                ])),
            ));
        }
        if !feedback.iter().all(|row| py::truthy(get(row, "ok"))) {
            let failed: Vec<&Value> = feedback.iter().filter(|row| !py::truthy(get(row, "ok"))).collect();
            let detail = failed.iter().map(|row| format!("{} {}: {}", py::str_or_empty(get(row, "profile")), py::str_or_empty(get(row, "path")),
                text::head(&[py::str_or_empty(get(row, "reason")), py::str_or_empty(get(row, "stderr")), py::str_or_empty(get(row, "stdout"))]
                    .iter().filter(|t| !t.is_empty()).cloned().collect::<Vec<_>>().join(" "), 200))).collect::<Vec<_>>().join("; ");
            // A check of something the delivery does not have (its file is missing) does not apply.
            let actionable = failed.iter().any(|row| !NOT_APPLICABLE.contains(&py::str_or_empty(get(row, "reason")).as_str()));
            if self.rework_allowed(turn, "mandatory_checks", &detail, actionable) {
                let mut checks = Vec::new();
                for row in &feedback {
                    checks.push(self.check_feedback(h, row, row)?);
                }
                return Ok((Some(dict(vec![("ok", json!(false)), ("verified", json!(false)), ("stage", s("mandatory_checks")), ("checks", Value::Array(checks)),
                                          ("note", s(REWORK_NOTE))])), None));
            }
            self.tl(|t| t.declined_failure = Some(format!("mandatory_checks: {detail}")));
        }
        if let Some(problem) = self.existing_tests_problem(h, turn).await? {
            let detail = text::head(&problem.to_string(), 400).to_string();
            if self.rework_allowed(turn, "existing_tests", &detail, true) {
                return Ok((Some(problem), None));
            }
            self.tl(|t| t.declined_failure = Some(format!("existing_tests: {detail}")));
        }
        // Qwen sometimes writes a comment in Chinese (rc1 trial row 37: "# Se il nuovo nome è uguale
        // al vecchio,跳过"): the person's language is the request's.
        let request = py::str_of(&self.contract_get("request"));
        if self.st().tl.script_blocks < 1 {
            let sources: Vec<(String, String)> = self.source_snapshot(h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
            let foreign = foreign_script_files(&sources, &request);
            if !foreign.is_empty() {
                self.tl(|t| t.script_blocks += 1);
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("foreign_script")), ("ok", json!(false)), ("files", json!(foreign))]));
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("verified", json!(false)),
                    ("stage", s("foreign_script")),
                    ("files", json!(foreign)),
                    ("note", s("These files contain Chinese, Japanese or Korean text the request does not have. Write comments and messages in the request's language, then finish.")),
                ])), None));
            }
        }
        if self.st().tl.ascii_word_blocks < 1 {
            let sources: Vec<(String, String)> = self.source_snapshot(h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
            let ascii = ascii_word_files(&sources);
            if !ascii.is_empty() {
                self.tl(|t| t.ascii_word_blocks += 1);
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("ascii_words")), ("ok", json!(false)), ("files", json!(ascii))]));
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("verified", json!(false)),
                    ("stage", s("ascii_words")),
                    ("files", json!(ascii)),
                    ("note", s("These files match words with ASCII letters only ([a-z]+ or [A-Za-z]+). If they read people's text, accented letters are cut off: «città» becomes «citt», «è» is lost. Use [^\\W\\d_]+ in Python or /\\p{L}+/gu in JavaScript, add a test with accented words, then finish. If the pattern reads codes or identifiers, not words, leave it and finish.")),
                ])), None));
            }
        }
        // The data helper (rc1 trial rows 34-35): "5,5" was dropped by a hand-written float(), and
        // the unused leggi_dati.py was delivered anyway.
        let helper = self.st().tl.data_helper.clone();
        if let Some(name) = helper.as_str().map(str::to_string) {
            let sources: Vec<(String, String)> = self.source_snapshot(h)?.iter().map(|(p, t)| (p.clone(), py::str_of(t))).collect();
            let blocks = self.st().tl.helper_blocks;
            match helper_verdict(&name, &sources, blocks) {
                HelperVerdict::Keep => {}
                HelperVerdict::Block => {
                    self.tl(|t| t.helper_blocks += 1);
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("data_helper")), ("ok", json!(false))]));
                    return Ok((Some(dict(vec![
                        ("ok", json!(false)),
                        ("verified", json!(false)),
                        ("stage", s("data_helper")),
                        ("note", s(&format!("{name} is in the project and unused, while the program converts numbers itself: people write decimals with a comma (5,5) and thousands with a dot. Read numbers with parse_number (and the files with load_table), then finish."))),
                    ])), None));
                }
                HelperVerdict::Remove => {
                    if h.workspace.delete_file(&s(&name)).is_ok() {
                        self.tl(|t| t.data_helper = json!(false));
                    }
                }
            }
        }
        let observed = self.st().tl.observed_state.clone();
        if py::truthy(&self.contract_get("needs_launch")) && h.workspace.has("observe_app") && observed.as_deref() != Some(self.source_state(h)?.as_str()) {
            // A window app is seen running before it is delivered (2026-10-20: two colour apps
            // were delivered showing a constant or unstable count nobody had looked at).
            return Ok((Some(dict(vec![
                ("ok", json!(false)),
                ("verified", json!(false)),
                ("stage", s("observe_required")),
                ("note", s("Before finish, run observe_app on the current code and check what the window shows against the request: every number and element, and the keys it names. If the app reads its input from the desktop, give it an input you know and check the answer.")),
            ])), None));
        }
        // Data the observed app saved into its working directory is lost for every later run.
        let written = self.st().tl.working_directory_writes.clone();
        if let Some((_, names)) = written.filter(|(state, _)| self.source_state(h).is_ok_and(|now| &now == state)) {
            let blocks = self.tl(|t| {
                t.working_directory_blocks += 1;
                t.working_directory_blocks
            });
            if blocks <= dt::WORKING_DIRECTORY_BLOCKS_PER_JOB {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("working_directory")), ("ok", json!(false)), ("working_directory_writes", names.clone())]));
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("verified", json!(false)),
                    ("stage", s("working_directory")),
                    ("working_directory_writes", names),
                    ("note", s(dt::WORKING_DIRECTORY_NOTE)),
                ])), None));
            }
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("working_directory_overridden")), ("ok", json!(false)), ("working_directory_writes", names)]));
            self.tl(|t| t.working_directory_writes = None);
        }
        // The person's own file (M1.13): the program ran on it, and runs on it once more here.
        let refusal = match self.real_input_gate(h)? {
            Some(r) => Some(r),
            None => self.real_input_check(h, turn).await?,
        };
        if let Some(refusal) = refusal.filter(py::truthy) {
            return Ok((Some(refusal), None));
        }
        // A job that changed nothing delivers no program of its own: an answer about the project
        // is not held to a program's checks (live test final17: a correct answer without changes
        // was refused as not_matched, and the model then rewrote main.py to print it).
        let now_state = self.source_state(h)?;
        let unchanged = self.st().tl.start_state.as_deref() == Some(now_state.as_str());
        if unchanged {
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("unchanged")), ("ok", json!(true))]));
            // Never verified, and said first: if the request asked for a change, it was not made.
            self.tl(|t| t.checker_verdict = json!({"state": "no_changes", "reason": "no_changes", "detail": "", "checks": 0, "ran": 0, "source_state": now_state}));
        }
        if self.a().acceptance_first && !unchanged {
            let accepting = monotonic();
            let failures = self.acceptance(h, turn).await;
            self.spent("acceptance", accepting);
            let failures = failures?;
            let detail = text::head(&Value::Array(failures.clone()).to_string(), 400).to_string();
            if !failures.is_empty() && !self.rework_allowed(turn, "acceptance", &detail, true) {
                self.tl(|t| t.declined_failure = Some(format!("acceptance: {detail}")));
            } else if !failures.is_empty() {
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("verified", json!(false)),
                    ("stage", s("acceptance")),
                    ("failures", Value::Array(failures)),
                    ("note", s(dt::ACCEPTANCE_NOTE)),
                ])), None));
            }
        }
        if self.a().contract_first && !unchanged {
            let checking = monotonic();
            let refusal = self.run_checker(h, turn).await;
            self.spent("checker", checking);
            if let Some(refusal) = refusal? {
                return Ok((Some(refusal), None));
            }
        }
        // Work the host observed passing every planned check, on exactly this source, needs no model
        // review (collaudo-app, build 6: two programs whose checks passed 2/2 went out unverified, one
        // because the review quoted nothing, one because it ran out of budget).
        let verdict = self.st().tl.checker_verdict.clone();
        let declined = self.st().tl.declined_failure.is_some();
        // And when the checker left this very source «non verificato», a review cannot make it verified; it
        // could only add a sentence, and tonight it never finished in its budget (collaudo-app, build 20:
        // 55 s after finish for nothing). Either way the checker's verdict decides the label.
        if self.a().contract_first && !unchanged && verdict.is_object() && verdict["source_state"] == json!(self.source_state(h)?) {
            let reason = if verdict["state"] == "observed_pass" && !declined { "observed_pass" } else { "label_decided_by_checker" };
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("review_skipped")), ("reason", s(reason)),
                                        ("checks", verdict["checks"].clone()), ("ran", verdict["ran"].clone())]));
            let state = self.source_state(h)?;
            self.tl(|t| t.review_unavailable = Some(state));
            return self.deliver(h, turn).await;
        }
        let mut reconsideration = Value::Null;
        if self.review_no_progress(h)? {
            reconsideration = self.reconsideration(summary);
            self.history_push(dict(vec![
                ("step", json!(turn)),
                ("phase", s("review_progress")),
                ("scope", s("model_static_review")),
                ("ok", json!(false)),
                ("reason", s("review_no_progress")),
                ("reconsideration_requested", json!(!reconsideration.is_null())),
            ]));
            if reconsideration.is_null() {
                let concern = py::idx(&self.st().review_report, "summary")?.clone();
                return Ok((Some(dict(vec![
                    ("ok", json!(false)),
                    ("verified", json!(false)),
                    ("stage", s("static_review")),
                    ("reason", s("review_no_progress")),
                    ("concern", concern),
                    ("next", s("The source is unchanged since this concern was confirmed. Change the source to resolve it; finishing again on the same source cannot pass.")),
                ])), None));
            }
        }
        let reviewing = monotonic();
        let reviewed = self.review(h, json!(turn), summary.clone(), reconsideration).await;
        if reviewed.as_ref().is_ok() || reviewed.as_ref().is_err_and(|e| e.is("ValueError")) {
            self.spent("review", reviewing);
        }
        let passed = match reviewed {
            Ok(passed) => passed,
            Err(error) if matches!(error.message(), "review_time_budget_exhausted" | "review_token_budget_exhausted") => {
                // The end-of-job rule: a review that did not finish in its budget is not a defect of
                // the work. It is delivered, not verified, with the reason (live spinning top, both
                // models: the job ended «sorgenti incompleti» and the download did not open).
                let concerns = "La revisione automatica non si \u{e8} completata nel suo tempo: il lavoro \u{e8} consegnato cos\u{ec} com\u{2019}\u{e8}, senza revisione.";
                self.tl(|t| t.review_concerns = s(concerns));
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("review_unavailable")), ("reason", s(error.message()))]));
                let state = self.source_state(h)?;
                self.tl(|t| t.review_unavailable = Some(state));
                return self.deliver(h, turn).await;
            }
            Err(error) if error.is("ValueError") && dt::REVIEW_BREAKDOWNS.contains(&error.message()) => {
                // The review model broke down (Ollama: "token repeat limit reached"), not the program,
                // which built and passed its checks and acceptance: it is delivered with that fact
                // written in the message (Claude inside Earendel, run 1: a program the hidden verifier
                // passed was lost).
                let metrics = error.metrics();
                let metrics = if py::truthy(&metrics) { metrics } else { json!({}) };
                let upstream = get(&metrics, "upstream_error").clone();
                let detail = if py::truthy(&upstream) {
                    match upstream.as_str() {
                        Some(text) => text.to_string(),
                        None => return Err(JobError::raise("TypeError", "can only concatenate str to str")),
                    }
                } else {
                    error.message().to_string()
                };
                let concerns = format!(
                    "La revisione automatica del codice non si \u{e8} completata ({}): il programma ha superato build, controlli e prove, ma nessuno ne ha riletto il codice.",
                    text::head(&detail, 160)
                );
                self.tl(|t| t.review_concerns = s(&concerns));
                self.history_push(dict(vec![
                    ("step", json!(turn)),
                    ("phase", s("review_unavailable")),
                    ("reason", s(error.message())),
                    ("detail", s(text::head(&detail, 300))),
                ]));
                let state = self.source_state(h)?;
                self.tl(|t| t.review_unavailable = Some(state));
                return self.deliver(h, turn).await;
            }
            Err(error) => return Err(error),
        };
        if !passed && Self::insufficient_review(&self.st().review_report) {
            let concern = self.st().review_report["summary"].clone();
            self.tl(|t| t.review_concerns = concern);
            self.history_push(json!({"phase":"review_insufficient","step":turn}));
            return self.deliver(h, turn).await;
        }
        if !passed {
            let blocks = self.tl(|t| {
                t.review_blocks += 1;
                t.review_blocks
            });
            let concern = py::idx(&self.st().review_report, "summary")?.clone();
            // A static reading is not an observation: only a defect the host reproduced (the web
            // review's browser counterexample) may send the work back, through the end-of-job rule.
            let observed = self.st().review_report["web_review_outcome"] == "material_problem";
            if blocks > self.tcfg().review_blocks_per_job || !self.rework_allowed(turn, "static_review", &py::str_or_empty(&concern), observed) {
                // The static review reads code without running it. Twice its concerns went back to
                // the actor; now the program, which built, passed its checks and ran on the
                // person's file, is delivered with the concerns written in the message (repair
                // runs 2026-10-24: correct programs rejected 6 and 5 times, each time for another
                // reading, and lost).
                self.tl(|t| t.review_concerns = concern.clone());
                self.history_push(dict(vec![
                    ("step", json!(turn)),
                    ("phase", s("review_overridden")),
                    ("blocks", json!(blocks)),
                    ("concern", s(text::head(&py::str_of(&concern), 500))),
                ]));
                return self.deliver(h, turn).await;
            }
            return Ok((Some(dict(vec![
                ("ok", json!(false)),
                ("verified", json!(false)),
                ("stage", s("static_review")),
                ("concern", concern),
                ("note", s(&format!("The host reproduced this in the browser. Compare the concern with the actual code and the request. {REWORK_NOTE}"))),
            ])), None));
        }
        self.deliver(h, turn).await
    }

    /// A run-only request's end: what ran is the model's report, delivered without a change check or a
    /// review, because nothing was to change (live final27, 2026-11-02: finish's ASCII-words check on
    /// the existing main.py sent a «run the tests» routine to edit it). A file a command changed is said.
    async fn run_only_report(&self, h: &Host<'_>, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        let now_state = self.source_state(h)?;
        let changed = self.st().tl.start_state.as_deref() != Some(now_state.as_str());
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("run_only")), ("ok", json!(true)), ("changed", json!(changed))]));
        let detail = if changed { "a command changed files of the project" } else { "" };
        self.tl(|t| t.checker_verdict = json!({"state": "run_only", "reason": "run_only", "detail": detail, "checks": 0, "ran": 0, "changed": changed, "source_state": now_state}));
        self.deliver(h, turn).await
    }

    pub async fn deliver(&self, h: &Host<'_>, turn: i64) -> JR<(Option<Value>, Option<Value>)> {
        self.remaining(h)?;
        let contract = self.contract();
        if get(&contract, "runtime").as_str() == Some("rust") && py::truthy(get(&contract, "needs_launch")) {
            h.workspace.package_app()?;
        }
        self.progress_event(h, Some("export"), true, vec![]);
        self.phase(h, "Progetto: verifico gli artefatti.").await?;
        // Delivery needs the review of exactly this source, or its recorded breakdown on exactly this source.
        let unreviewed = || -> JR<bool> {
            if self.run_only() || !self.current_review(h)?.is_null() {
                return Ok(false);
            }
            let unavailable = self.st().tl.review_unavailable.clone();
            let state = self.source_state(h)?;
            Ok(unavailable.as_deref() != Some(state.as_str()))
        };
        if unreviewed()? {
            return Err(JobError::value("review_source_changed"));
        }
        let payload = h.workspace.export_zip()?;
        if unreviewed()? {
            return Err(JobError::value("review_source_changed"));
        }
        self.save_memory(h, turn)?;
        let bytes = py::bytes_of(&payload).ok_or_else(|| JobError::raise("TypeError", "export_zip must return bytes"))?;
        let st = self.st();
        let mut final_ = dict(vec![
            ("ok", json!(true)),
            ("payload", payload),
            ("name", s("progetto.zip")),
            ("sha256", s(&py::sha256_hex(&bytes))),
            ("bytes", json!(bytes.len())),
            ("history", Value::Array(st.history.clone())),
            ("model_review", st.review_report.clone()),
            ("host_support", st.support.clone()),
            ("launch_observed", json!(false)),
            ("desktop_saved", json!(false)),
            // What the Artefatti page lists: the ZIP's files and the output file the request names.
            ("delivered_files", json!(zip_names(&bytes))),
            ("declared_output", s(&py::str_or_empty(get(&st.tl.acceptance_contract, "output")))),
        ]);
        drop(st);
        if self.a().contract_first || self.run_only() {
            py::set(&mut final_, "acceptance", self.acceptance_verdict(h)?);
        }
        let st = self.st();
        if py::truthy(&st.tl.review_concerns) {
            py::set(&mut final_, "review_concerns", st.tl.review_concerns.clone());
        }
        // What Arc says it changed (rc1 row 34: the chat never said what the error was).
        if py::truthy(&st.tl.finish_summary) {
            py::set(&mut final_, "finish_summary", st.tl.finish_summary.clone());
        }
        let verified = !Self::insufficient_review(&st.review_report);
        Ok((Some(dict(vec![("ok", json!(true)), ("verified", json!(verified))])), Some(final_)))
    }

    /// The request only runs or checks the project and reports (developer_intent::run_only_requested):
    /// no file tool, no brief or acceptance contract, no change checks or review at finish.
    pub fn run_only(&self) -> bool {
        self.contract_get("run_only") == json!(true)
    }

    /// A Python or Node command-line program: verified by running it, not by tests it wrote
    /// itself. The Claude Code comparison (2026-10-23) saw 80 turns lost fighting self-written
    /// tests.
    pub fn script_only(&self) -> bool {
        let st = self.st();
        let c = &st.contract;
        let role = if py::has(c, "role") { get(c, "role").clone() } else { s("development") };
        get(c, "runtime").as_str().is_some_and(|r| r == "python" || r == "node")
            && c["static_format"].is_null()
            && role.as_str() == Some("development")
            && !py::truthy(get(c, "needs_launch"))
            && st.migration_binding.is_null()
    }

    /// The turns ran out: the host asks for the final verification once on the current source
    /// (checks, observation, acceptance, review) instead of discarding it. M1.11: two programs
    /// that were correct by hand were thrown away at the limit; SWE-agent submits on its cost
    /// limit.
    pub async fn finish_at_limit(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        if !self.source_snapshot(h)?.values().any(|t| !text::strip(&py::str_of(t)).is_empty()) {
            return Ok(None);
        }
        let (result, final_) = match self.finish(h, &s("The turns ran out; the host verifies the current source."), turn).await {
            Ok(pair) => pair,
            Err(error) if error.is("ValueError") || error.is("TimeoutError") => {
                if error.message() == "developer_deadline" {
                    return Err(error);
                }
                (Some(dict(vec![("reason", s(error.message()))])), None)
            }
            Err(error) => return Err(error),
        };
        let ok = final_.as_ref().is_some_and(|f| py::truthy(get(f, "ok")));
        let mut row = dict(vec![("step", json!(turn)), ("phase", s("limit_finish")), ("ok", json!(ok))]);
        if let Some(result) = result.filter(py::truthy) {
            let stage = if py::truthy(get(&result, "stage")) { get(&result, "stage").clone() } else { get(&result, "reason").clone() };
            py::set(&mut row, "stage", stage);
        }
        self.history_push(row);
        Ok(final_)
    }

    // Loop ---------------------------------------------------------------

    pub fn summary_fields(&self) -> Vec<(&'static str, Value)> {
        let st = self.st();
        let turns = st.history.iter().filter(|row| get(row, "phase").as_str() == Some("turn")).count();
        vec![
            ("actor", s("tool_loop")),
            ("turns", json!(turns)),
            ("finish_attempts", json!(st.tl.finish_attempts)),
            ("tool_counts", Value::Object(st.tl.tool_counts.clone())),
            (
                "phase_seconds",
                Value::Object(st.tl.phase_seconds.iter().map(|(k, v)| (k.clone(), py::float(dt::round1(*v)))).collect()),
            ),
        ]
    }

    /// `spent(phase, since)`.
    pub fn spent(&self, phase: &str, since: f64) {
        let now = monotonic();
        self.tl(|t| *t.phase_seconds.entry(phase.to_string()).or_insert(0.0) += now - since);
    }

    /// The latest deadline the job may reach: its first limit stretched once (DEADLINE_STRETCH), the
    /// room developer_runtime gives the chat turn.
    fn deadline_ceiling(st: &mut crate::developer_job::State) -> f64 {
        let base = *st.tl.base_limit.get_or_insert(st.deadline - st.started);
        st.started + base * dt::DEADLINE_STRETCH
    }

    /// Builder parts that ran one after another for memory give the job back the time they waited,
    /// up to [`Self::deadline_ceiling`]. final22 gym: four parts in series took 30 of the 60 minutes
    /// (the longest 18), and the job ran out of time with a program right on all four modules.
    pub fn extend_deadline(&self, waited: f64) {
        let mut st = self.st();
        let ceiling = Self::deadline_ceiling(&mut st);
        let extended = (st.deadline + waited).min(ceiling);
        if extended <= st.deadline {
            return;
        }
        let gained = extended - st.deadline;
        st.deadline = extended;
        let limit = (st.deadline - st.started).round_ties_even();
        st.history.push(dict(vec![
            ("phase", s("deadline_extended")),
            ("waited_s", json!(gained.round_ties_even() as i64)),
            ("limit_s", json!(limit as i64)),
        ]));
    }

    /// Once, when every measured turn so far was slower than SLOW_ACTOR_TOKENS_PER_S.
    pub fn stretch_deadline(&self) {
        let mut st = self.st();
        let speeds = st.tl.speeds.clone();
        let fastest = speeds.iter().copied().fold(f64::NAN, |a, b| if a.is_nan() || b > a { b } else { a });
        if st.tl.stretched || speeds.len() < 2 || fastest >= dt::SLOW_ACTOR_TOKENS_PER_S {
            return;
        }
        st.tl.stretched = true;
        st.deadline = Self::deadline_ceiling(&mut st);
        let limit = (st.deadline - st.started).round_ties_even();
        st.history.push(dict(vec![
            ("phase", s("deadline_stretched")),
            ("tokens_per_s", py::float(dt::round1(fastest))),
            ("limit_s", json!(limit as i64)),
        ]));
    }

    fn with_summary(&self, mut value: Value) -> Value {
        for (k, v) in self.summary_fields() {
            py::set(&mut value, k, v);
        }
        value
    }

    fn stop_result(&self, reason: &str) -> Value {
        let st = self.st();
        dict(vec![
            ("ok", json!(false)),
            ("reason", s(reason)),
            ("history", Value::Array(st.history.clone())),
            ("review_status", s(&st.review_status)),
            ("model_review", st.review_report.clone()),
        ])
    }

    /// A host note rides on the latest tool result, not yet sent to the model. As a user message
    /// it made Qwen's renderer drop every earlier reasoning block and re-read the whole prompt
    /// (M1.15); a user message is used only when the last exchange has no tool result.
    pub fn host_note(&self, t: &str) {
        let mut st = self.st();
        if let Some(last) = st.tl.exchanges.last_mut() {
            if let Some((full, elided)) = last.last_mut() {
                if get(full, "role").as_str() == Some("tool") {
                    let content = py::str_of(get(full, "content"));
                    full["content"] = s(&format!("{content}\n[host] {t}"));
                    if let Some(elided) = elided {
                        let content = py::str_of(get(elided, "content"));
                        elided["content"] = s(&format!("{content}\n[host] {t}"));
                    }
                    return;
                }
            }
        }
        let message = dict(vec![("role", s("user")), ("content", s(&format!("[host] {t}")))]);
        st.tl.exchanges.push(vec![(message, None)]);
    }

    /// Spec first: a brief from the request before any code; never blocks on its own failure.
    pub async fn make_brief(&self, h: &Host<'_>) -> JR<Option<Value>> {
        self.progress_event(h, Some("preparing"), true, vec![]);
        self.phase(h, "Progetto: preparo il brief della richiesta.").await?;
        let generator = BriefGenerator { job: self, h };
        let briefing = monotonic();
        let outcome = async { py::unpack2(self.generation(h, &generator, json!([])).await?) }.await;
        let (brief, metrics) = match outcome {
            Ok(pair) => pair,
            Err(error) if error.is("ValueError") || error.is("OSError") => {
                if error.message() == "developer_deadline" {
                    return Err(error);
                }
                let reason = py::or(error.message(), &error.type_name()).to_string();
                self.history_push(dict(vec![("phase", s("brief")), ("ok", json!(false)), ("reason", s(&reason))]));
                self.tl(|t| t.brief = Value::Null);
                self.spent("brief", briefing);
                return Ok(None);
            }
            Err(error) => return Err(error),
        };
        self.spent("brief", briefing);
        self.tl(|t| t.brief = brief.clone());
        self.history_push(dict(vec![("phase", s("brief")), ("ok", json!(true)), ("brief", brief.clone()), ("metrics", metrics)]));
        let blocking = crate::developer_brief::blocking_questions(&brief).map_err(JobError::from)?;
        if !blocking.is_empty() && !py::truthy(&self.contract_get("clarified")) {
            let st = self.st();
            let mut out = dict(vec![
                ("ok", json!(false)),
                ("reason", s("needs_clarification")),
                ("brief", brief),
                ("history", Value::Array(st.history.clone())),
                ("review_status", s(&st.review_status)),
                ("model_review", st.review_report.clone()),
            ]);
            drop(st);
            out = self.with_summary(out);
            return Ok(Some(out));
        }
        let mut line = crate::developer_brief::understood(&brief, 10).map_err(JobError::from)?;
        if self.a().contract_first {
            self.make_contract(h).await?;
            let contract = self.st().tl.acceptance_contract.clone();
            if py::truthy(&contract) {
                line = format!("{line}\n{}", crate::developer_checker::contract_text(&contract));
            }
        }
        self.phase(h, &line).await?;
        Ok(None)
    }

    /// The acceptance contract: 2-4 checks "given this input, a person sees this", from the request
    /// alone, before any code. A failed call never blocks: nobody then observes the contract, and the
    /// delivery says so.
    pub async fn make_contract(&self, h: &Host<'_>) -> JR<()> {
        if self.st().tl.contract_asked {
            return Ok(());
        }
        self.tl(|t| t.contract_asked = true);
        // The program files the brief plans, so the contract runs what Arc will write (live test
        // 2026-10-30, b2: three separate tools planned, a contract on a main.py nobody wrote).
        let planned = crate::developer_brief::planned_programs(&self.st().tl.brief);
        self.ask_contract(h, &planned, true).await
    }

    /// One ask for the contract on `planned` program files; `cover_parts` asks a second time when a
    /// planned program has no check.
    async fn ask_contract(&self, h: &Host<'_>, planned: &[String], cover_parts: bool) -> JR<()> {
        use crate::developer_checker as checker;
        let contract = self.contract();
        let files: Vec<(String, String)> = self
            .input_previews()
            .into_iter()
            .map(|(path, lines)| (path.rsplit('/').next().unwrap_or(&path).to_string(), lines))
            .collect();
        let request = py::str_of(py::idx(&contract, "request")?);
        let messages = checker::contract_messages_on(&request, &py::str_of(py::idx(&contract, "runtime")?), &files, h.today.as_deref());
        let web = contract["static_format"] == "html";
        let planned = if web { &[][..] } else { planned };
        let (messages, schema, name) = if web {
            let paths = checker::source_paths(h.workspace);
            let page = crate::static_delivery::entry("html", &paths, &request).filter(|p| paths.contains(p));
            (checker::for_web_delivery(messages, page.as_deref()), checker::web_contract_schema(), "WEB_CONTRACT_SCHEMA")
        } else {
            (checker::with_planned(messages, planned), checker::contract_schema(), "CONTRACT_SCHEMA")
        };
        let generator = CheckerGenerator {
            job: self, h, messages: messages.clone(), schema, name,
            limit: checker::CONTRACT_LIMIT_S, callable: h.contract_generate, step: "contract",
        };
        let started = monotonic();
        let outcome = async { py::unpack2(self.generation(h, &generator, json!([])).await?) }.await;
        // Every part of the plan has a check, or the contract is asked for once more (final25 B&B: two
        // checks on one module of three, and the wrong breakfast count was never run).
        let outcome = match outcome {
            Ok((value, metrics)) => {
                let missing = checker::uncovered_parts(&checker::validate_contract(&value), planned);
                if missing.is_empty() || !cover_parts {
                    Ok((value, metrics))
                } else {
                    let again = CheckerGenerator {
                        job: self, h, messages: checker::with_missing(messages, &missing), schema: checker::contract_schema(), name: "CONTRACT_SCHEMA",
                        limit: checker::CONTRACT_LIMIT_S, callable: h.contract_generate, step: "contract",
                    };
                    let second = async { py::unpack2(self.generation(h, &again, json!([])).await?) }.await;
                    let second_value = match &second {
                        Ok((v, _)) => checker::validate_contract(v),
                        Err(error) if error.message() == "developer_deadline" => return Err(second.unwrap_err()),
                        Err(_) => Value::Null,
                    };
                    let chosen = checker::better_contract(checker::validate_contract(&value), second_value, planned);
                    self.history_push(dict(vec![("phase", s("contract_retry")), ("missing", json!(missing)),
                                                ("still_missing", json!(checker::uncovered_parts(&chosen, planned)))]));
                    Ok((chosen, metrics))
                }
            }
            other => other,
        };
        self.spent("contract", started);
        match outcome {
            Ok((value, metrics)) => {
                // Only texts the request states are compared literally (live test final5, request 10).
                let validated = checker::validate_contract(&value);
                let wrong_web_target = web && (validated["kind"] != "web" || value["command"] != json!([]));
                if wrong_web_target {
                    self.tl(|t| t.acceptance_contract = Value::Null);
                    self.history_push(dict(vec![("phase", s("contract")), ("ok", json!(false)), ("reason", s("invalid_web_contract")), ("metrics", metrics)]));
                    return Ok(());
                }
                let (valid, not_stated) = checker::stated_shows(&validated, &request);
                // Check digits are the host's arithmetic, never the model's (live test 2026-10-30, b2).
                let (valid, digits) = if valid.is_null() { (valid, Vec::new()) } else { crate::check_digits::fixed_contract(&valid) };
                self.tl(|t| t.acceptance_contract = valid.clone());
                // Which model wrote it (the engine substituted models on 2026-11-24).
                let writer = if py::truthy(&self.a().review_v2_model) { self.a().review_v2_model.clone() } else { self.st().model.clone() };
                let row = dict(vec![("phase", s("contract")), ("ok", json!(!valid.is_null())), ("model", writer),
                                    ("contract", valid), ("shows_not_stated", json!(not_stated)),
                                    ("check_digits_fixed", json!(digits.len())), ("metrics", metrics)]);
                // Asked before any tool call, it would miss the per-call journaling: recorded here.
                if let Some(journal) = self.journal().filter(|j| j.current_call().is_none()) {
                    journal.check(None, &row);
                }
                self.history_push(row);
            }
            Err(error) if error.is("ValueError") || error.is("OSError") => {
                if error.message() == "developer_deadline" {
                    return Err(error);
                }
                let reason = py::or(error.message(), &error.type_name()).to_string();
                // The time a failed contract took, which no metrics show (job-time 2026-11-02).
                let elapsed = py::float(dt::round1(monotonic() - started));
                self.history_push(dict(vec![("phase", s("contract")), ("ok", json!(false)), ("reason", s(&reason)), ("elapsed_s", elapsed)]));
            }
            Err(error) => return Err(error),
        }
        Ok(())
    }

    /// The independent checker on the current source: it sees neither the code nor Arc's tests.
    /// Returns a finish refusal while the checker may still block, else None.
    pub async fn run_checker(&self, h: &Host<'_>, turn: i64) -> JR<Option<Value>> {
        use crate::developer_checker as checker;
        self.phase(h, "Progetto: provo il programma come lo useresti tu.").await?;
        // A contract asked before the code that came back with none (live test final27: the answer
        // ran into the token cap, review_output_limit) is asked once more, now naming the programs
        // Arc delivered; otherwise a working program goes out «Con riserve» as no_contract.
        let again = {
            let st = self.st();
            st.tl.acceptance_contract.is_null() && st.tl.contract_asked && !st.tl.contract_again
        };
        if again {
            self.tl(|t| t.contract_again = true);
            let planned = checker::delivered_programs(&checker::source_paths(h.workspace));
            self.ask_contract(h, &planned, false).await?;
        }
        let attachments: Vec<(String, Vec<u8>)> = self
            .copied_inputs()
            .iter()
            .map(|item| (py::str_of(get(item, "name")), py::bytes_of(get(item, "data")).unwrap_or_default()))
            .collect();
        let mut contract = self.st().tl.acceptance_contract.clone();
        if contract["command"].is_array() {
            contract["command"] = checker::resolve_command(&contract["command"], &checker::source_paths(h.workspace));
        }
        if contract["kind"] == "web" {
            contract["delivery_request"] = self.contract_get("request");
        }
        let state = self.source_state(h)?;
        let web_contract_hash = (contract["kind"] == "web" && self.contract_get("static_format") == "html")
            .then(|| py::sha256_hex(contract.to_string().as_bytes()));
        if let Some(hash) = &web_contract_hash {
            let cached = &self.st().tl.checker_verdict;
            if cached["state"] == "observed_pass" && cached["source_state"] == state && cached["web_contract_sha256"] == hash.as_str() {
                return Ok(None);
            }
        }
        let judge = CheckerJudge { job: self, h };
        let vision = CheckerVision { h };
        let mut verdict = checker::check(h.workspace, &contract, &attachments, Some(&judge), Some(&vision), &h.cancel.as_value(), &s(&state)).await?;
        if contract["kind"] == "cli" {
            verdict["cli_contract_sha256"] = json!(py::sha256_hex(contract.to_string().as_bytes()));
            if let Some(row) = self.st().history.iter().rev().find(|r| r["phase"] == "acceptance" && r["step"] == turn) {
                let mut acceptance = row.clone();
                acceptance.as_object_mut().unwrap().remove("step");
                verdict["host_acceptance"] = acceptance;
            }
        }
        if let Some(hash) = web_contract_hash { verdict["web_contract_sha256"] = json!(hash); }
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        self.tl(|t| t.checker_verdict = verdict.clone());
        self.history_push(dict(vec![
            ("step", json!(turn)),
            ("phase", s("checker")),
            ("state", get(&verdict, "state").clone()),
            ("reason", get(&verdict, "reason").clone()),
            ("detail", s(text::head(&py::str_or_empty(get(&verdict, "detail")), 300))),
            // Every problem Arc was told, not only the first (live job 2026-11-03: prova 3 unknown afterwards).
            ("problems", get(&verdict, "problems").clone()),
            ("checks", get(&verdict, "checks").clone()),
            ("ran", get(&verdict, "ran").clone()),
            ("observed", get(&verdict, "observed").clone()),
        ]));
        let reason = get(&verdict, "reason").as_str().unwrap_or("").to_string();
        if get(&verdict, "state").as_str() != Some("observed_pass") && checker::blocking(&reason) {
            let detail = py::str_or_empty(get(&verdict, "detail"));
            // A mismatch only the model judge saw is its opinion, not an observed defect.
            let actionable = checker::actionable(&reason) && verdict["judged"] != json!(true);
            if self.rework_allowed(turn, "checker", &format!("{reason}: {detail}"), actionable) {
                self.tl(|t| t.checker_blocks += 1);
                return Ok(Some(checker::feedback(&verdict)));
            }
        }
        Ok(None)
    }

    /// The end-of-job rule (lavori-veloci 2026-11-24): a finish goes back to the model only for a
    /// defect the host observed in the delivered artifact and the model can act on (`actionable`),
    /// once per job, never for a refusal already given, and only within a window as long as the job
    /// took to reach its first finish. Anything else is delivered at once, labelled «non
    /// verificato» with its reason (the live spinning top: three good finishes refused for a target
    /// the contract had guessed, 57 min instead of 10.5). Every decision is in the history.
    pub fn rework_allowed(&self, turn: i64, stage: &str, detail: &str, actionable: bool) -> bool {
        let key = format!("{stage}|{detail}");
        let now = monotonic();
        let (started, first, reworks, seen) = {
            let st = self.st();
            (st.started, st.tl.first_finish_at.unwrap_or(now), st.tl.reworks, st.tl.refused.contains(&key))
        };
        let window = (first - started).max(REWORK_MIN_WINDOW_S);
        let why = if !actionable {
            Some("not_actionable")
        } else if seen {
            Some("already_refused")
        } else if reworks >= REWORKS_PER_JOB {
            Some("rework_done")
        } else if now - first > window {
            Some("past_window")
        } else {
            None
        };
        let row = |phase: &str| dict(vec![("step", json!(turn)), ("phase", s(phase)), ("stage", s(stage)),
                                          ("detail", s(text::head(detail, 300))), ("why", why.map_or(Value::Null, |w| s(w)))]);
        match why {
            Some(_) => {
                self.history_push(row("rework_declined"));
                false
            }
            None => {
                self.tl(|t| {
                    t.reworks += 1;
                    t.refused.insert(key);
                    t.rework_open = true;
                });
                self.history_push(row("rework_requested"));
                true
            }
        }
    }

    /// While a rework is open, a whole rewrite of an existing file of [`EDIT_REQUIRED_LINES`] lines or
    /// more is refused once with a pointer to apply_edit (tempi-lavori: 22 jobs, 82 min rewriting a
    /// valid file to change a few lines). A second try on the same file goes through.
    fn rewrite_during_rework(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> Option<Value> {
        if name != "write_file" || !self.st().tl.rework_open {
            return None;
        }
        let path = py::str_or_empty(get(arguments, "path"));
        if self.st().tl.edit_refused.contains(&path) {
            return None;
        }
        let current = h.workspace.read_file(&s(&path)).ok().map(|v| py::str_or_empty(&v))?;
        if current.lines().count() < EDIT_REQUIRED_LINES {
            return None;
        }
        self.tl(|t| {
            t.edit_refused.insert(path.clone());
        });
        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("edit_required")), ("path", s(&path))]));
        Some(dict(vec![
            ("ok", json!(false)),
            ("reason", s("edit_required")),
            ("detail", s(&format!("{path} already exists ({} lines) and the work came back for a specific problem: change only those lines with apply_edit (old and new text), do not rewrite the file. If the whole file must change, call write_file again.", current.lines().count()))),
        ]))
    }

    /// The checker's verdict for exactly the delivered source; a verdict on older code is stale.
    pub fn acceptance_verdict(&self, h: &Host<'_>) -> JR<Value> {
        let (verdict, contract) = {
            let st = self.st();
            (st.tl.checker_verdict.clone(), st.tl.acceptance_contract.clone())
        };
        let without_observed = |v: &Value| {
            let mut v = v.clone();
            if let Value::Object(m) = &mut v {
                m.shift_remove("observed");
            }
            v
        };
        // A failure the rule delivered without rework: never verified, with its reason.
        if let Some(failure) = self.st().tl.declined_failure.clone() {
            let mut out = if verdict.is_null() { json!({"checks": py::list(get(&contract, "checks")).len(), "ran": 0}) } else { without_observed(&verdict) };
            py::set(&mut out, "state", s("reserved"));
            py::set(&mut out, "reason", s("check_failed"));
            py::set(&mut out, "detail", s(text::head(&failure, 300)));
            return Ok(out);
        }
        if verdict.is_null() {
            return Ok(dict(vec![
                ("state", s("reserved")),
                ("reason", s(if contract.is_null() { "no_contract" } else { "not_executed" })),
                ("detail", s("")),
                ("checks", json!(py::list(get(&contract, "checks")).len())),
                ("ran", json!(0)),
            ]));
        }
        let mut out = without_observed(&verdict);
        if get(&verdict, "source_state").as_str() != Some(self.source_state(h)?.as_str()) {
            py::set(&mut out, "state", s("reserved"));
            py::set(&mut out, "reason", s("stale"));
            py::set(&mut out, "detail", s(""));
        }
        Ok(out)
    }

    // Project memory and the person's preferences (M1.16) ------------------

    /// A continued turn reads the project's ARC.md, then the host records the person's reply in
    /// it, whatever this job's outcome. A new project never sees a note left in the same folder.
    pub fn load_memory(&self, h: &Host<'_>) -> JR<()> {
        if !h.workspace.has("read_memory") || !py::truthy(&self.contract_get("continues")) {
            return Ok(());
        }
        let memory = h.workspace.read_memory()?;
        self.tl(|t| t.memory_text = memory.clone());
        let request = if py::has(&self.contract(), "request") { self.contract_get("request") } else { s("") };
        let reply = earendel_core::developer_memory::follow_up(&request).map_err(JobError::value)?;
        if let Some(reply) = reply {
            let written = earendel_core::developer_memory::with_correction(&memory, &s(&reply), &today())
                .map_err(JobError::value)
                .and_then(|text_value| h.workspace.write_memory(&text_value));
            match written {
                Ok(()) => self.history_push(dict(vec![("phase", s("memory")), ("ok", json!(true)), ("wrote", s("correction"))])),
                Err(error) if error.is("OSError") || error.is("ValueError") => {
                    self.history_push(dict(vec![("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]))
                }
                Err(error) => return Err(error),
            }
        }
        Ok(())
    }

    /// At delivery the host writes the facts it has: Arc's finish summary, the last run on the
    /// person's file and its first output lines, the review verdict, Arc's optional note, earlier
    /// corrections. A fact this turn did not produce (no file run, no note) keeps its value from
    /// the earlier turn.
    pub fn save_memory(&self, h: &Host<'_>, turn: i64) -> JR<()> {
        if !h.workspace.has("write_memory") {
            return Ok(());
        }
        let outcome = (|| -> JR<()> {
            let previous = if py::truthy(&self.contract_get("continues")) {
                Value::Object(earendel_core::developer_memory::parse(&h.workspace.read_memory()?).map_err(JobError::value)?)
            } else {
                json!({})
            };
            let (note, summary, run, output, review) = {
                let st = self.st();
                let run = st.tl.input_run.as_ref().map(|r| s(&dt::shown(py::list(get(r, "argv"))))).unwrap_or(Value::Null);
                (st.tl.memory_note.clone(), st.tl.finish_summary.clone(), run, st.tl.input_output.clone(), get(&st.review_report, "summary").clone())
            };
            let mut fields = Map::new();
            for (key, value) in [("note", note), ("summary", summary), ("run", run), ("output", output), ("review", review)] {
                let value = if py::truthy(&value) { value } else { get(&previous, key).clone() };
                fields.insert(key.into(), value);
            }
            let corrections = if py::has(&previous, "corrections") { py::list(&previous["corrections"]).to_vec() } else { Vec::new() };
            let rendered = earendel_core::developer_memory::render(&Value::Object(fields), &corrections).map_err(JobError::value)?;
            h.workspace.write_memory(&rendered)?;
            self.history_push(dict(vec![("step", json!(turn)), ("phase", s("memory")), ("ok", json!(true)), ("wrote", s("delivery"))]));
            Ok(())
        })();
        match outcome {
            Ok(()) => Ok(()),
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                self.history_push(dict(vec![("step", json!(turn)), ("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]));
                Ok(())
            }
            Err(error) => Err(error),
        }
    }

    /// The person's language and formats, derived by the host from the request and kept per
    /// account.
    pub fn load_preferences(&self) -> JR<()> {
        let path = self.st().tl.preferences_path.clone();
        if !py::truthy(&path) {
            return Ok(());
        }
        let path = py::str_of(&path);
        let stored = crate::jobs_bridge::read_preferences(&path);
        let request = if py::has(&self.contract(), "request") { self.contract_get("request") } else { s("") };
        let language = crate::developer_brief::request_language(&request).map(s).unwrap_or(Value::Null);
        let preferences = earendel_core::developer_memory::derive_preferences(&language, &stored);
        self.tl(|t| t.preferences = preferences.clone());
        if py::truthy(&preferences) && !py::eq(&preferences, &stored) {
            if let Err(error) = crate::jobs_bridge::write_preferences(&path, &preferences) {
                if error.is("OSError") || error.is("ValueError") {
                    self.history_push(dict(vec![("phase", s("preferences")), ("ok", json!(false)), ("reason", s(error.message()))]));
                } else {
                    return Err(error);
                }
            }
        }
        Ok(())
    }

    /// A Python or Node project that reads the person's files starts with leggi_dati.py or .js
    /// (native tests 2026-10-20..23: data programs broke on real headers, date formats or
    /// separators).
    pub fn seed_data_helper(&self, h: &Host<'_>) -> JR<()> {
        let runtime = self.contract_get("runtime");
        let name = match runtime.as_str() {
            Some("python") => "leggi_dati.py",
            Some("node") => "leggi_dati.js",
            _ => return Ok(()),
        };
        let request = if py::has(&self.contract(), "request") { py::str_of(&self.contract_get("request")) } else { String::new() };
        if self.st().tl.inputs.is_empty() && !dt::file_words(&request) {
            return Ok(());
        }
        let rows = h.workspace.list_files()?;
        if py::list(&rows).iter().any(|row| get(row, "path").as_str() != Some(name)) {
            return Ok(());
        }
        let source = self.cfg().scripts_dir.join("developer-support").join(name);
        let written = std::fs::read_to_string(&source)
            .map_err(|e| JobError::raise("OSError", e.to_string()))
            .and_then(|t| h.workspace.write_file(&s(name), &s(&t)));
        match written {
            Ok(()) => self.tl(|t| t.data_helper = s(name)),
            Err(error) if error.is("OSError") || error.is("ValueError") => self.tl(|t| t.data_helper = json!(false)),
            Err(error) => return Err(error),
        }
        Ok(())
    }

    /// `ToolLoopJob.run`.
    pub async fn run_tool_loop(&self, h: &Host<'_>) -> JR<Value> {
        let outcome = self.run_turns(h).await;
        // Nothing the job started outlives it.
        self.stop_background();
        match outcome {
            Ok(value) => Ok(value),
            Err(error) if error.is_cancelled() => {
                {
                    let mut st = self.st();
                    if st.review_status == "pending" {
                        st.review_status = "incomplete".into();
                    }
                }
                h.cancel.set();
                Err(error)
            }
            Err(error) if error.is_exception() => {
                {
                    let mut st = self.st();
                    if st.review_status == "pending" {
                        st.review_status = "incomplete".into();
                    }
                }
                let error = if !(error.is("TimeoutError") || error.is("OSError") || error.is("ValueError")) {
                    // 2026-10-20: an unexpected exception escaped the job and left the chat on
                    // "eseguo build e test" forever. Record its type and place, then fail visibly.
                    self.history_push(dict(vec![
                        ("phase", s("internal_error")),
                        ("type", s(&error.type_name())),
                        ("where", s(&format!("{}: {}", error.type_name(), error.message()))),
                    ]));
                    JobError::value("internal_error")
                } else {
                    error
                };
                let deadline = self.st().deadline;
                let reason = if error.message().is_empty() {
                    if monotonic() >= deadline { "developer_deadline".to_string() } else { "local_model_timeout".to_string() }
                } else {
                    error.message().to_string()
                };
                let metrics = error.metrics_or_cause();
                self.history_push(dict(vec![("phase", s("failure")), ("ok", json!(false)), ("reason", s(&reason)), ("metrics", metrics.clone())]));
                let out = {
                    let st = self.st();
                    dict(vec![
                        ("ok", json!(false)),
                        ("reason", s(&reason)),
                        ("metrics", metrics),
                        ("history", Value::Array(st.history.clone())),
                        ("review_status", s(&st.review_status)),
                        ("model_review", st.review_report.clone()),
                    ])
                };
                Ok(self.with_summary(out))
            }
            Err(error) => Err(error),
        }
    }

    fn fresh_single_html(&self, h: &Host<'_>) -> bool {
        crate::static_delivery::single_html_page(self.contract_get("request").as_str().unwrap_or_default())
            && self.st().tl.inputs.is_empty()
            && h.workspace.list_files().is_ok_and(|rows| rows.as_array().is_some_and(Vec::is_empty))
    }

    async fn run_turns(&self, h: &Host<'_>) -> JR<Value> {
        self.prepare_support(h, false)?;
        self.reuse_inputs(h)?;
        self.seed_data_helper(h)?;
        self.load_memory(h)?;
        self.load_preferences()?;
        self.capture_previous_output(h).await?;
        if self.st().tl.start_state.is_none() {
            let state = self.source_state(h)?;
            self.tl(|t| t.start_state = Some(state));
        }
        self.measure_existing_tests(h).await;
        let run_only = self.run_only();
        if self.a().brief_first && !run_only && self.st().tl.brief.is_null() {
            // For a new standalone page the user's request and the independent browser
            // contract already specify the work. Existing projects and inputs still need a brief.
            if !self.a().contract_first || !self.fresh_single_html(h) {
                if let Some(stopped) = self.make_brief(h).await? {
                    return Ok(stopped);
                }
            }
        }
        if self.a().contract_first && !run_only && !self.st().tl.contract_asked {
            self.make_contract(h).await?;
            let contract = self.st().tl.acceptance_contract.clone();
            if py::truthy(&contract) {
                self.phase(h, &crate::developer_checker::contract_text(&contract)).await?;
            }
        }
        // The brief's independent parts: the host starts a builder for each in the first turn.
        if self.a().delegate && !run_only {
            let runtime = self.contract_get("runtime").as_str().unwrap_or("").to_string();
            let calls = crate::developer_builder::host_build_calls(&self.st().tl.brief, &runtime).unwrap_or_default();
            let host_builds = !calls.is_empty();
            self.tl(|t| t.host_parts = calls);
            // In the journal at once, not only at the end: the plan the helpers were started from.
            let brief = self.st().tl.brief.clone();
            if let (Some(journal), true) = (self.journal(), py::truthy(&brief)) {
                journal.plan(&brief, crate::developer_builder::parts_note_for(&brief, host_builds).as_deref(), host_builds);
            }
        }
        let opening = self.opening(h)?;
        self.tl(|t| {
            t.opening = py::list(&opening).to_vec();
            t.exchanges.clear();
            t.elided.clear();
            t.dropped = 0;
        });
        if run_only {
            self.host_note(dt::RUN_ONLY_NOTE);
        }
        let model = self.st().model.clone();
        let thinks = match h.thinking_supported {
            Some(f) => f.call(vec![model.clone()], Map::new(), Scope::default()).await?,
            None => json!(h.transport.thinking_supported(&model).await?),
        };
        let mut next_html = if run_only || !self.st().tl.host_parts.is_empty() { None } else { missing_html_delivery(self, h) };
        let mut tried_html = false;
        let mut no_tool_streak = 0;
        let max_turns = self.st().tl.max_turns;
        for turn in 1..=max_turns {
            self.remaining(h)?;
            self.progress_event(h, Some("generation"), true, vec![("round", json!(turn))]);
            self.phase(h, if turn == 1 { "Progetto: genero le modifiche." } else { "Progetto: correggo e verifico." }).await?;
            let mut view = self.view()?;
            self.live(h, "turn", &turn.to_string());
            let left = max_turns - turn + 1;
            if left == 10 || left == 3 {
                // 2026-10-21: correct programs were lost because the actor kept polishing
                // until the turn limit without calling finish again.
                self.host_note(&format!("{left} turns are left. If the program already does what the request asks on its examples, call finish now; otherwise fix only the most important remaining problem, then call finish."));
                view = self.view()?;
            }
            let recovery = next_html.take();
            if let Some(path) = &recovery {
                view = json!([
                    {"role":"system","content":format!("Return the complete standalone HTML document as source text. Start with <!DOCTYPE html> and end with </html>. Implement the user's request and acceptance criteria within the output budget. {}", earendel_sandbox::offline_html::AUTHOR_NOTE)},
                    {"role":"user","content":json!({"request":self.contract_get("request"),"filename":path,"acceptance":crate::developer_checker::contract_text(&self.st().tl.acceptance_contract)}).to_string()}
                ]);
            }
            let generator = ActorGenerator { job: self, h, thinks: thinks.clone(), direct_html: recovery.is_some() };
            self.st().live_active = h.live_sink.is_some();
            let generating = monotonic();
            let host_parts = std::mem::take(&mut self.st().tl.host_parts);
            let outcome = if turn == 1 && !host_parts.is_empty() {
                // The first turn is the host's: one build call per part, no model call.
                Ok((json!({"content": "", "tool_calls": host_parts, "done_reason": "stop"}), json!({})))
            } else {
                async { py::unpack2(self.generation(h, &generator, view.clone()).await?) }.await
            };
            self.spent("actor", generating);
            self.st().live_active = false;
            let (mut reply, metrics) = match outcome {
                Ok(pair) => pair,
                Err(error) if error.is("TimeoutError") => {
                    if error.message() != "local_model_timeout" {
                        return Err(error);
                    }
                    // One turn ran past its limit: keep the job, act without reasoning next.
                    let limit = self.st().generation_limit_s.clone().unwrap_or(Value::Null);
                    self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s("turn_timeout")), ("limit_s", limit)]));
                    self.tl(|t| t.act_now = true);
                    self.host_note("Your previous turn took too long and was stopped before any tool call. Act now: make the single most useful tool call for the next step.");
                    continue;
                }
                Err(error) if error.is("ValueError") => {
                    if error.message() == "project_context_too_large" || error.message() == "host_support_changed" {
                        return Err(error);
                    }
                    if error.message() == "thinking_budget" {
                        // Reasoning ran past its budget before any output (M1.15: 1.6 % of turns
                        // took 24 % of generation): act now, without reasoning, on the next turn.
                        // Its time, which no metrics show (live job 2026-11-03: six such turns, ≈ 140 s each).
                        let elapsed = py::float(dt::round1(monotonic() - generating));
                        self.history_push(dict(vec![("step", json!(turn)), ("phase", s("turn")), ("ok", json!(false)), ("reason", s("thinking_budget")),
                                                    ("elapsed_s", elapsed)]));
                        self.tl(|t| t.act_now = true);
                        if !run_only && !tried_html {
                            next_html = missing_html_delivery(self, h);
                            tried_html = next_html.is_some();
                        }
                        self.host_note("Your previous turn reasoned past its budget and was stopped before any tool call. Act now: make the single most useful tool call for the next step.");
                        continue;
                    }
                    self.history_push(dict(vec![
                        ("step", json!(turn)),
                        ("phase", s("turn")),
                        ("ok", json!(false)),
                        ("reason", s(error.message())),
                        ("metrics", error.metrics()),
                        ("context_bytes", json!(dt::size(&view)?)),
                    ]));
                    let history = self.history();
                    let recent: Vec<&Value> = history.iter().filter(|row| get(row, "phase").as_str() == Some("turn")).collect();
                    let recent: Vec<&Value> = recent.iter().rev().take(3).rev().copied().collect();
                    if recent.len() == 3 && recent.iter().all(|row| !py::truthy(get(row, "ok")) && get(row, "reason").as_str() == Some(error.message())) {
                        // The engine refuses every turn the same way (2026-10-24: 80 turns in
                        // seconds on a 400).
                        return Ok(self.with_summary(self.stop_result(error.message())));
                    }
                    self.host_note(&format!("Your previous turn failed on the host ({}). Make smaller tool calls: keep each write_file under about 400 lines and prefer apply_edit.", error.message()));
                    continue;
                }
                Err(error) => return Err(error),
            };
            let direct_html = recovery.is_some();
            if let Some(path) = recovery {
                let page = completed_html(&reply).filter(|_| missing_html_delivery(self, h).as_ref() == Some(&path));
                let calls = page.map(|content| json!([
                    {"function":{"name":"write_file","arguments":{"path":path,"content":content}}},
                    {"function":{"name":"finish","arguments":{"summary":path}}}
                ]));
                self.history_push(json!({"step":turn,"phase":"html_direct","trigger":if turn == 1 {"initial"} else {"thinking_budget"},"document_complete":calls.is_some(),"path":path}));
                reply["tool_calls"] = calls.unwrap_or_else(|| json!([]));
                reply["content"] = json!("");
            }
            self.tl(|t| t.act_now = false);
            if let Some(journal) = self.journal() {
                journal.model_call(turn, "actor", &metrics);
            }
            let (eval_count, eval_duration) = (get(&metrics, "eval_count").clone(), get(&metrics, "eval_duration").clone());
            if py::truthy(&eval_count) && py::truthy(&eval_duration) {
                let speed = py::num(&eval_count).unwrap_or(0.0) / (py::num(&eval_duration).unwrap_or(0.0) / 1e9);
                let cfg = self.tcfg();
                let context_bytes = dt::size(&view)?;
                let limit = self.tl(|t| {
                    t.speeds.push(speed);
                    if t.speeds.len() > 5 {
                        let cut = t.speeds.len() - 5;
                        t.speeds.drain(..cut);
                    }
                    let lowest = t.speeds.iter().copied().skip(1).fold(t.speeds[0], |a, b| if b < a { b } else { a });
                    dt::turn_limit_for(Some(lowest), context_bytes, &cfg)
                });
                self.st().generation_limit_s = Some(json!(limit));
                self.stretch_deadline();
            }
            let calls = py::list(py::idx(&reply, "tool_calls")?).to_vec();
            let truncated = get(&reply, "done_reason").as_str() == Some("length");
            let mut names = Vec::new();
            for c in &calls {
                if !py::is_dict(c) {
                    return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(c))));
                }
                let function = if py::has(c, "function") { get(c, "function").clone() } else { json!({}) };
                if !py::is_dict(&function) {
                    return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(&function))));
                }
                names.push(get(&function, "name").clone());
            }
            self.history_push(dict(vec![
                ("step", json!(turn)),
                ("phase", s("turn")),
                ("ok", json!(!truncated)),
                ("metrics", metrics.clone()),
                ("context_bytes", json!(dt::size(&view)?)),
                ("done_reason", get(&reply, "done_reason").clone()),
                ("tools", Value::Array(names)),
            ]));
            let content = py::str_of(py::idx(&reply, "content")?);
            if truncated {
                let t = dt::excerpt(&content, 512);
                self.add_exchange(vec![(json!({"role": "assistant", "content": t}), Some(json!({"role": "assistant", "content": text::head(&t, 160)})))]);
                if calls.is_empty() && text::strip(&content).is_empty() {
                    // Reasoning ran to the cap without acting: the next turn acts without thinking.
                    self.tl(|t| t.act_now = true);
                    self.host_note("Your reasoning reached the output limit before any tool call. Act now: make the single most useful tool call for the next step.");
                } else {
                    let tokens = self.tcfg().actor_output_tokens;
                    self.host_note(&format!("Your previous turn hit the {tokens}-token output limit and was cut off, so none of its tool calls ran. Write smaller files or use apply_edit."));
                }
                continue;
            }
            if calls.is_empty() {
                no_tool_streak += 1;
                let t = dt::excerpt(&content, 2048);
                self.add_exchange(vec![(json!({"role": "assistant", "content": t}), Some(json!({"role": "assistant", "content": text::head(&t, 160)})))]);
                if no_tool_streak >= self.tcfg().no_tool_streak_limit {
                    return Ok(self.with_summary(self.stop_result("no_tool_calls")));
                }
                self.host_note("No tool was called. Continue with tool calls; call finish when the complete request is implemented and verified by your checks.");
                continue;
            }
            no_tool_streak = 0;
            let assistant = dict(vec![("role", s("assistant")), ("content", s(&content)), ("tool_calls", Value::Array(calls.clone()))]);
            // Ollama's Qwen renderers read earlier reasoning only from this field: without it the
            // model sees itself acting without thinking (Qwen3.8 preserves thinking by default).
            let thought = get(&reply, "thinking");
            let mut full = assistant.clone();
            if py::truthy(thought) {
                py::set(&mut full, "thinking", thought.clone());
            }
            let mut elided_calls = Vec::new();
            for c in &calls {
                elided_calls.push(dt::elided_call(c)?);
            }
            let mut elided = assistant.clone();
            py::set(&mut elided, "content", s(text::head(&content, 160)));
            py::set(&mut elided, "tool_calls", Value::Array(elided_calls));
            let mut pairs = vec![(full, Some(elided))];
            let mut final_: Option<Value> = None;
            let cfg = self.tcfg();
            // Two or more build parts in one turn work at the same time (developer_builder.rs).
            let mut ready = self.build_parts_together(h, &calls, cfg.max_calls_per_turn, turn).await;
            let mut direct_write_failed = false;
            for (index, call) in calls.iter().enumerate() {
                let function = get(call, "function").clone();
                let name = get(&function, "name").as_str().unwrap_or("").to_string();
                let result = if final_.is_some() || direct_write_failed || index >= cfg.max_calls_per_turn {
                    not_executed(&cfg)
                } else {
                    if !py::is_dict(&function) {
                        return Err(JobError::raise("AttributeError", format!("'{}' object has no attribute 'get'", pyobj::type_name(&function))));
                    }
                    let raw_arguments = if py::has(&function, "arguments") { get(&function, "arguments").clone() } else { json!({}) };
                    match self.tool_arguments(&name, &raw_arguments) {
                        Err(error) if error.is("ValueError") => {
                            let delegate = self.a().delegate;
                            let mut result = dict(vec![("ok", json!(false)), ("reason", s(error.message())), ("tools", dt::tool_names(delegate))]);
                            if let Some((required, optional)) = dt::tool_contract(&name).filter(|_| name != "delegate" || delegate) {
                                py::set(&mut result, "expected", json!({"required": required, "optional": optional}));
                            }
                            result
                        }
                        Err(error) => return Err(error),
                        Ok(arguments) => {
                            let (result, f) = match ready.remove(&index) {
                                Some(done) => done?,
                                None => self.guarded_call(h, &name, &arguments, turn).await?,
                            };
                            final_ = f;
                            result
                        }
                    }
                };
                if direct_html && name == "write_file" && !py::truthy(get(&result, "ok")) {
                    direct_write_failed = true;
                }
                let mut row = dict(vec![("step", json!(turn)), ("phase", s("tool")), ("tool", s(&name)), ("ok", get(&result, "ok").clone())]);
                for key in ["reason", "path", "stage", "changed"] {
                    if py::has(&result, key) {
                        py::set(&mut row, key, result[key].clone());
                    }
                }
                self.history_push(row);
                let text_value = dt::capped_tool_result(&py::dumps_utf8(&result)?);
                let mut short = Map::new();
                for key in ["ok", "reason", "path", "stage", "profile", "exit_code", "sha256"] {
                    if py::has(&result, key) {
                        short.insert(key.into(), result[key].clone());
                    }
                }
                let short = py::dumps_utf8(&Value::Object(short))?;
                pairs.push((
                    dict(vec![("role", s("tool")), ("tool_name", s(&name)), ("content", s(&text_value))]),
                    Some(dict(vec![("role", s("tool")), ("tool_name", s(&name)), ("content", s(&format!("{short} [earlier result shortened]")))])),
                ));
            }
            self.add_exchange(pairs);
            if let Some(final_) = final_ {
                return Ok(self.with_summary(final_));
            }
        }
        if let Some(final_) = self.finish_at_limit(h, max_turns + 1).await? {
            return Ok(self.with_summary(final_));
        }
        Ok(self.with_summary(self.stop_result("turn_limit")))
    }
}

/// The view: opening, the drop note, and every kept exchange (elided where marked).
/// The spec's examples as the acceptance_spec history row keeps them, so a refusal can be replayed
/// (S2 analysis, 2026-10-27: without the expected outputs no refusal could be): args and exit_code as
/// given, stdin and stdout as `str(...)[:500]`, dict examples only, at most ten.
fn spec_examples(value: &Value) -> JR<Value> {
    use crate::developer_review_v2::pyv;
    let examples = get(value, "examples");
    let mut kept = Vec::new();
    if py::truthy(examples) {
        for e in pyv::iter(examples).map_err(JobError::from)? {
            if !py::is_dict(&e) {
                continue;
            }
            let mut row = Map::new();
            for key in ["args", "stdin", "stdout", "exit_code"] {
                let field = pyv::get_or_null(&e, key).map_err(JobError::from)?;
                let field = if key == "stdin" || key == "stdout" { s(text::head(&pyv::fstr(field), 500)) } else { field.clone() };
                row.insert(key.into(), field);
            }
            kept.push(Value::Object(row));
        }
    }
    kept.truncate(10);
    Ok(Value::Array(kept))
}

fn render_state(t: &ToolState) -> Vec<Value> {
    let mut view: Vec<Value> = t.opening.iter().take(2).cloned().collect();
    if t.dropped > 0 {
        let mut note = format!("[host] {} earlier steps were omitted to fit the context. Read files again for their current content.", t.dropped);
        // Elision keeps a plan (its steps are a list, never shortened); dropping its exchange does
        // not, so the plan moves here. Only then: this note changes only when it must, and the
        // prefix after it stays cached.
        if t.plan_exchange < t.dropped {
            if let Some(lines) = plan_lines(&t.plan) {
                note.push_str(&format!("\nYour current plan (keep it current with update_plan):\n{lines}"));
            }
        }
        view.push(dict(vec![("role", s("user")), ("content", s(&note))]));
    }
    for index in t.dropped..t.exchanges.len() {
        for (full, elided) in &t.exchanges[index] {
            if t.elided.contains(&index) {
                view.push(elided.clone().unwrap_or_else(|| full.clone()));
            } else {
                view.push(full.clone());
            }
        }
    }
    view
}

/// A step's diff in the chat is cut here; the whole one is in Rivedi o annulla.
pub const STEP_DIFF_BYTES: usize = 3000;

pub const PLAN_STATUSES: [&str; 3] = ["todo", "doing", "done"];

/// update_plan's steps checked: 1 to 30 steps, each a text and one of the three statuses (todo when
/// left out), at most one step doing. Later steps marked doing become todo, and the note says so.
pub fn checked_plan(steps: &Value) -> Result<(Value, Option<&'static str>), &'static str> {
    let Some(list) = steps.as_array().filter(|l| !l.is_empty() && l.len() <= 30) else {
        return Err("steps must be a list of 1 to 30 steps");
    };
    let mut plan = Vec::new();
    let mut doing = false;
    let mut demoted = false;
    for x in list {
        if !py::is_dict(x) || !py::is_str(get(x, "step")) {
            return Err("each step needs a step text");
        }
        let status = if py::has(x, "status") { get(x, "status").as_str() } else { Some("todo") };
        let Some(mut status) = status.filter(|v| PLAN_STATUSES.contains(v)) else {
            return Err("status must be todo, doing or done");
        };
        if status == "doing" {
            if doing {
                status = "todo";
                demoted = true;
            }
            doing = true;
        }
        plan.push(dict(vec![("step", s(text::head(&py::str_of(get(x, "step")), 200))), ("status", s(status))]));
    }
    Ok((Value::Array(plan), demoted.then_some("Only one step can be doing: the later ones are todo.")))
}

/// The plan as the model reads it again: one `[status] step` line per step.
fn plan_lines(plan: &Value) -> Option<String> {
    let steps = plan.as_array().filter(|l| !l.is_empty())?;
    Some(steps.iter().map(|x| format!("- [{}] {}", py::str_of(get(x, "status")), py::str_of(get(x, "step")))).collect::<Vec<_>>().join("\n"))
}

/// `float(text)` as Python parses it (surrounding whitespace, underscores between digits,
/// inf/nan spellings).
pub(crate) fn parse_float(raw: &str) -> Option<f64> {
    let t = text::strip(raw);
    let lower = t.to_ascii_lowercase();
    let plain = lower.trim_start_matches(['+', '-']);
    if ["inf", "infinity", "nan"].contains(&plain) {
        let negative = lower.starts_with('-');
        let x = if plain == "nan" { f64::NAN } else { f64::INFINITY };
        return Some(if negative { -x } else { x });
    }
    if t.contains("__") || t.starts_with('_') || t.ends_with('_') {
        return None;
    }
    let cleaned = t.replace('_', "");
    if cleaned.is_empty() || !cleaned.chars().all(|c| c.is_ascii_digit() || "+-.eE".contains(c)) {
        return None;
    }
    cleaned.parse::<f64>().ok()
}

/// A regular file's bytes (never through a link), or None.
/// Tags the host frames prompts with (the opening's person_files, the brief's request, runtime,
/// environment and attached_files).
const FRAMES: [&str; 5] = ["person_files", "attached_files", "request", "runtime", "environment"];

/// A preview cannot open or close a block the host frames it in (a file's own text saying
/// `</person_files>` would read as the host's words): the `<` of any such tag, in any case,
/// becomes `&lt;`.
fn unframed(preview: &str) -> String {
    let lower = preview.to_ascii_lowercase();
    let mut out = String::with_capacity(preview.len());
    for (i, c) in preview.char_indices() {
        if c == '<' {
            let rest = lower[i + 1..].strip_prefix('/').unwrap_or(&lower[i + 1..]);
            if FRAMES.iter().any(|tag| rest.starts_with(tag)) {
                out.push_str("&lt;");
                continue;
            }
        }
        out.push(c);
    }
    out
}

/// An attached document's summary for the opening (M1.13 rows): its kind and size in pages,
/// whether it has text, and the first lines of its first page. Returns the text, for read_file.
/// What read_file shows of a document from `start`: at most READ_CHARS characters of its pages.
fn document_reply(path: &str, sha: &str, doc: &earendel_documents::Document, start: usize) -> Value {
    let excerpt = match doc.excerpt(start, earendel_documents::READ_CHARS) {
        Ok(excerpt) => excerpt,
        Err(reason) => return dict(vec![("ok", json!(false)), ("path", s(path)), ("reason", s(&reason)), ("pages", json!(doc.pages.len()))]),
    };
    let mut out = dict(vec![
        ("ok", json!(true)),
        ("path", s(path)),
        ("document", s(doc.kind.label())),
        ("pages", json!(excerpt.pages)),
        ("first_page", json!(excerpt.first)),
        ("last_page", json!(excerpt.last)),
        ("content", s(&excerpt.text)),
    ]);
    if !sha.is_empty() {
        py::set(&mut out, "sha256", s(sha));
    }
    if excerpt.cut {
        py::set(&mut out, "truncated", json!(true));
    }
    if let Some(next) = excerpt.next() {
        py::set(&mut out, "next_page", json!(next));
    }
    if !doc.has_text() {
        py::set(&mut out, "note", s("No text found: the pages may be scanned images, which read_file cannot read."));
    }
    out
}

fn describe_document(item: &mut Value, kind: Option<earendel_documents::Kind>, bytes: &[u8], lines: usize, chars: usize) -> Option<earendel_documents::Document> {
    let kind = kind?;
    py::set(item, "reference", json!(kind.is_reference()));
    match earendel_documents::extract(kind, bytes) {
        Ok(doc) => {
            py::set(item, "document", s(&doc.summary()));
            py::set(item, "has_text", json!(doc.has_text()));
            let first = doc.pages.first().map(|p| p.text.as_str()).unwrap_or("");
            let shown: Vec<&str> = py::splitlines(first).into_iter().take(lines).map(|l| text::head(l, 300)).collect();
            py::set(item, "preview", s(text::head(&shown.join("\n"), chars)));
            Some(doc)
        }
        Err(reason) => {
            py::set(item, "document", s(kind.label()));
            py::set(item, "unreadable", s(&reason));
            None
        }
    }
}

fn read_regular(path: &std::path::Path, max: usize) -> Option<Vec<u8>> {
    use std::io::Read;
    use std::os::unix::fs::OpenOptionsExt;
    let file = std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path).ok()?;
    let meta = file.metadata().ok()?;
    if !meta.file_type().is_file() || meta.len() as usize > max {
        return None;
    }
    let mut data = Vec::new();
    file.take(max as u64 + 1).read_to_end(&mut data).ok()?;
    Some(data)
}

/// The member names of a ZIP, from its central directory; empty for anything that is not a whole
/// archive as `export_zip` writes it.
fn zip_names(bytes: &[u8]) -> Vec<String> {
    let u16_at = |at: usize| bytes.get(at..at + 2).map(|b| u16::from_le_bytes([b[0], b[1]]) as usize);
    let u32_at = |at: usize| bytes.get(at..at + 4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize);
    let Some(end) = (0..bytes.len().saturating_sub(21)).rev().find(|&i| bytes[i..].starts_with(b"PK\x05\x06")) else { return Vec::new() };
    let (Some(count), Some(mut at)) = (u16_at(end + 10), u32_at(end + 16)) else { return Vec::new() };
    let mut names = Vec::new();
    for _ in 0..count {
        if !bytes.get(at..).is_some_and(|b| b.starts_with(b"PK\x01\x02")) {
            return Vec::new();
        }
        let (Some(name), Some(extra), Some(comment)) = (u16_at(at + 28), u16_at(at + 30), u16_at(at + 32)) else { return Vec::new() };
        let Some(raw) = bytes.get(at + 46..at + 46 + name) else { return Vec::new() };
        names.push(String::from_utf8_lossy(raw).into_owned());
        at += 46 + name + extra + comment;
    }
    names
}

/// What Arc reads when it may delegate (Rust only; the delegate tool says how).
pub const TEAMWORK: &str = "<teamwork>When the request has parts that do not depend on each other, or the person asks for agents or subagents: give each part to delegate with kind build (its files and its check), all in the same turn so they are built at the same time; then integrate them, run the checks and finish. Small or tightly coupled work you do yourself.</teamwork>";

/// `date.today().isoformat()` (local time).
fn today() -> String {
    // SAFETY: time and localtime_r only write into values we own.
    unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut tm: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut tm);
        format!("{:04}-{:02}-{:02}", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday)
    }
}

fn cjk(c: char) -> bool {
    matches!(c as u32, 0x3040..=0x30ff | 0x3400..=0x4dbf | 0x4e00..=0x9fff | 0xac00..=0xd7af | 0xf900..=0xfaff)
}

/// Sources with Chinese, Japanese or Korean characters when the request has none.
pub fn foreign_script_files(sources: &[(String, String)], request: &str) -> Vec<String> {
    if request.chars().any(cjk) {
        return Vec::new();
    }
    sources.iter().filter(|(_, t)| t.chars().any(cjk)).map(|(p, _)| p.clone()).collect()
}

/// Program files whose regular expressions read words as ASCII letters only (`[a-z]+`,
/// `[A-Za-z']+`, `[^a-zA-Z]+`): on people's text they cut accented letters. Live final26:
/// `re.findall(r"[a-z]+", ...)` counted «città» as «citt» and lost «è», and neither the review nor
/// the model's own tests (ASCII words only) saw it. Live final27d: `[a-zA-Z0-9]+` cut «perché» the
/// same way, so digits and the underscore do not make a class read accents; a class with other
/// letters does. `\w` under `re.ASCII` and `in string.ascii_letters` are the same split.
pub fn ascii_word_files(sources: &[(String, String)]) -> Vec<String> {
    const CODE: [&str; 11] = ["py", "js", "mjs", "cjs", "ts", "rb", "php", "go", "java", "swift", "rs"];
    let code = |path: &str| path.rsplit_once('.').is_some_and(|(_, ext)| CODE.contains(&ext));
    sources.iter().filter(|(p, t)| code(p) && ascii_word_class(t)).map(|(p, _)| p.clone()).collect()
}

fn ascii_word_class(text: &str) -> bool {
    let ascii_flag = |l: &str| {
        l.contains("re.ASCII") || l.contains("(?a)") || ["re.A)", "re.A,", "re.A |", "re.A|", "|re.A", "| re.A"].iter().any(|f| l.contains(f))
    };
    if text.lines().any(|l| (l.contains("\\w") && ascii_flag(l)) || l.contains("in string.ascii_letters")) {
        return true;
    }
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] != '[' {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        if chars.get(j) == Some(&'^') {
            j += 1;
        }
        let start = j;
        while j < chars.len() && chars[j] != ']' && chars[j] != '\n' {
            j += if chars[j] == '\\' { 2 } else { 1 };
        }
        if j >= chars.len() || chars[j] != ']' {
            // Not a class (a list over several lines, a quoted «[»): go on from the line's end.
            i = j;
            continue;
        }
        let class: String = chars[start..j].iter().collect();
        let rest = class.replace("a-z", "").replace("A-Z", "").replace("\\'", "").replace("\\-", "");
        let words = rest.replace("0-9", "").replace("\\d", "").replace('_', "");
        let letters = class.contains("a-z") || class.contains("A-Z");
        let repeated = matches!(chars.get(j + 1), Some('+' | '*' | '{'));
        if letters && repeated && words.chars().all(|c| matches!(c, '\'' | '’' | '-')) {
            // With digits or «_» it may check a code or a name whole ([a-z0-9_]+ in fullmatch,
            // /^[a-z0-9-]+$/): that is not a word split.
            let line_start = chars[..i].iter().rposition(|&c| c == '\n').map_or(0, |p| p + 1);
            let line: String = chars[line_start..].iter().take_while(|&&c| c != '\n').collect();
            let whole = line.contains("fullmatch") || (i > 0 && chars[i - 1] == '^');
            if words == rest || !whole {
                return true;
            }
        }
        i = j + 1;
    }
    false
}

/// What finish does with the seeded data helper.
#[derive(Debug, PartialEq, Eq)]
pub enum HelperVerdict {
    /// A source uses it.
    Keep,
    /// Unused while a source converts numbers by hand: refuse finish once.
    Block,
    /// Unused: not delivered.
    Remove,
}

pub fn helper_verdict(name: &str, sources: &[(String, String)], blocks: i64) -> HelperVerdict {
    let module = name.trim_end_matches(".py").trim_end_matches(".js");
    let others: Vec<&String> = sources.iter().filter(|(p, _)| p != name).map(|(_, t)| t).collect();
    if others.iter().any(|t| t.contains(module)) {
        return HelperVerdict::Keep;
    }
    let by_hand = if name.ends_with(".js") { ["parseFloat(", "Number("] } else { ["float(", "Decimal("] };
    if blocks < 1 && others.iter().any(|t| by_hand.iter().any(|f| t.contains(f))) {
        HelperVerdict::Block
    } else {
        HelperVerdict::Remove
    }
}

#[cfg(test)]
mod helper_tests {
    use super::*;

    #[test]
    fn a_comment_in_another_script_is_found() {
        let sources = vec![("main.py".to_string(), "# Se il nuovo nome è uguale al vecchio,跳过\n".to_string()),
                           ("ok.py".to_string(), "# città, perché, € — ü\n".to_string())];
        assert_eq!(foreign_script_files(&sources, "rinomina le foto"), vec!["main.py".to_string()]);
        assert!(foreign_script_files(&sources, "traduci 你好 in italiano").is_empty());
    }

    #[test]
    fn words_read_as_ascii_letters_only_are_found() {
        // Live final26: re.findall(r"[a-z]+", text.lower()) counted «città» as «citt» and dropped
        // «è»; the model's review and its own tests used ASCII words only.
        let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
        for (path, text) in [
            ("main.py", "parole = re.findall(r\"[a-z]+\", testo.lower())"),
            ("main.py", "re.findall(r'[A-Za-z]+', t)"),
            ("main.py", "re.split(r\"[^a-zA-Z]+\", t)"),
            ("words.js", "const w = text.match(/[a-z']+/g);"),
            ("lib/count.py", "WORD = re.compile(r\"\\b[a-zA-Z-]+\\b\")"),
        ] {
            assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
        }
        for (path, text) in [
            ("main.py", "re.findall(r\"[^\\W\\d_]+\", testo.lower())"),
            ("main.py", "re.findall(r\"[a-zà-ÿ]+\", t)"),
            ("main.py", "re.fullmatch(r\"[a-f0-9]+\", digest)"),
            ("main.py", "re.fullmatch(r\"[a-z0-9_]+\", name)"),
            ("words.js", "text.match(/\\p{L}+/gu)"),
            ("README.md", "usa [a-z]+ per le parole"),
        ] {
            assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
        }
    }

    #[test]
    fn digits_or_the_underscore_do_not_make_a_class_read_accents() {
        // Live final27d: re.findall(r"[a-zA-Z0-9]+", text.lower()) turned «perché perché» into
        // «perch 2» and lost «È è»; the 0-9 left in the class hid it from the check.
        let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
        for (path, text) in [
            ("main.py", "    words = re.findall(r\"[a-zA-Z0-9]+\", text.lower())"),
            ("main.py", "re.findall(r\"[a-z0-9_']+\", t)"),
            ("main.py", "re.split(r\"[^a-z\\d]+\", t)"),
            ("words.js", "const w = text.toLowerCase().match(/[a-z0-9]+/g);"),
            ("main.py", "re.findall(r\"\\w+\", t, re.ASCII)"),
            ("main.py", "WORD = re.compile(r\"\\w+\", flags=re.A)"),
            ("main.py", "pulito = ''.join(c for c in t if c in string.ascii_letters or c.isspace())"),
        ] {
            assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
        }
        for (path, text) in [
            ("main.py", "if not re.fullmatch(r\"[a-zA-Z0-9_]+\", name): raise ValueError(name)"),
            ("check.js", "if (!/^[a-z0-9-]+$/.test(slug)) throw new Error(slug);"),
            ("main.py", "re.findall(r\"\\w+\", t)"),
            ("main.py", "re.compile(r\"\\d+\", re.ASCII)"),
            ("main.py", "token = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(8))"),
        ] {
            assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
        }
    }

    #[test]
    fn a_bracket_left_open_on_its_line_does_not_hide_the_pattern_below() {
        // A list written over several lines («STOP = [» then its items) opens a bracket the line
        // does not close: the scan must go on to the next line, not stop for the whole file.
        let text = "STOP = [\n    \"il\",\n    \"la\",\n]\nprint('[')\nparole = re.findall(r\"[a-z]+\", testo.lower())\n";
        assert_eq!(ascii_word_files(&[("main.py".to_string(), text.to_string())]), vec!["main.py".to_string()]);
    }

    #[test]
    fn an_unused_data_helper_is_used_or_not_delivered() {
        let helper = ("leggi_dati.py".to_string(), "def parse_number(t): ...".to_string());
        let uses = ("main.py".to_string(), "from leggi_dati import parse_number".to_string());
        let by_hand = ("main.py".to_string(), "voto = float(riga)".to_string());
        let plain = ("main.py".to_string(), "print(len(open(p).read().split()))".to_string());
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), uses], 0), HelperVerdict::Keep);
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand.clone()], 0), HelperVerdict::Block);
        assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand], 1), HelperVerdict::Remove, "refused once only");
        assert_eq!(helper_verdict("leggi_dati.py", &[helper, plain], 0), HelperVerdict::Remove);
        let js = ("main.js".to_string(), "const v = parseFloat(x)".to_string());
        assert_eq!(helper_verdict("leggi_dati.js", &[js], 0), HelperVerdict::Block);
    }
}

#[cfg(test)]
mod acceptance_history_tests {
    use super::*;

    /// tests/test_acceptance_evidence.py (main b55c24ad): the acceptance_spec row keeps the spec's examples,
    /// stdin and stdout cut to 500 characters (str() of what is there), dicts only, at most ten.
    #[test]
    fn the_spec_row_keeps_the_examples_cut_to_500_characters() {
        let long = "é".repeat(501);
        let value = json!({"examples": [
            {"args": ["build", "1"], "stdin": long, "stdout": "01 03", "exit_code": 0, "extra": 1},
            "not a dict",
            {"stdout": 5}
        ]});
        let kept = spec_examples(&value).unwrap();
        assert_eq!(kept, json!([
            {"args": ["build", "1"], "stdin": "é".repeat(500), "stdout": "01 03", "exit_code": 0},
            {"args": null, "stdin": "None", "stdout": "5", "exit_code": null}
        ]));
        let many = json!({"examples": vec![json!({"args": []}); 12]});
        assert_eq!(spec_examples(&many).unwrap().as_array().map(Vec::len), Some(10));
        assert_eq!(spec_examples(&json!({"examples": null})).unwrap(), json!([]));
    }
}

#[cfg(test)]
mod delivered_tests {
    use super::*;

    /// The Artefatti page lists what was delivered: the ZIP's own entries, read back from its
    /// central directory (live test final6, job 10: the model's fixtures in build/test_files showed).
    #[test]
    fn the_delivered_files_are_the_zips_entries() {
        let mut zip = earendel_sandbox::artifacts::ZipWriter::default();
        zip.add("contatore_file.py", b"print(1)\n", 0o644).unwrap();
        zip.add("build/app", b"\xcf\xfa", 0o755).unwrap();
        zip.add("dati/città.txt", b"x", 0o644).unwrap();
        let bytes = zip.finish();
        assert_eq!(zip_names(&bytes), vec!["contatore_file.py", "build/app", "dati/città.txt"]);
        assert_eq!(zip_names(b"not a zip"), Vec::<String>::new());
        assert_eq!(zip_names(&bytes[..bytes.len() - 3]), Vec::<String>::new(), "a cut archive names nothing");
    }
}

