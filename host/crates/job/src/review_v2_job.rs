//! `ReviewV2Mixin` (scripts/developer_review_v2.py): replaces only the static review step of a
//! DeveloperJob or ToolLoopJob with the requirement-tracing reviewer of `developer_review_v2.rs`.
//!
//! The verdict is cached per source fingerprint (temperature 0). Without a source change a
//! repeated finish gets the same verified verdict, so there is no reconsideration path: the
//! actor must change source to resolve a verified problem. After REFUSALS_PER_SOURCE refusals of
//! the same source, a further finish gets the host's "review_no_progress" stop instead of the
//! cached rejection again (u05, 2026-10-19: 60 finishes on one unchanged source).

use earendel_core::developer_contract::Field;
use crate::developer_job::{RequiredField, Generator, Host, Job};
use crate::developer_review_v2::{self as v2, Generate, Validator};
use crate::pyshared::{Fut, Generated, PyFail};
use crate::jobs_host::{Callable, JobError, Scope, JR};
use crate::jobs_py::{self as py, get, s};
use serde_json::{json, Map, Value};
use std::cell::Cell;

/// Bound the whole review of the delivered source. The 5 KiB reference job on the
/// M2 Max spent 239 s reviewing; at the measured 16–18 tok/s of the slower model,
/// 1,600 output tokens take about 100 s. Larger requests and projects get additional
/// room. The shared allowance covers extraction, tracing, checks, judge and retries.
struct ReviewBudget {
    tokens: i64,
    seconds: u64,
}

impl ReviewBudget {
    fn for_source(source: &Map<String, Value>, request: &Value) -> Self {
        let bytes = request.as_str().map_or(0, str::len)
            + source.values().filter_map(Value::as_str).map(str::len).sum::<usize>();
        let kib = bytes.div_ceil(1024);
        let tokens = (1024 + kib * 80 + source.len() * 96).clamp(1600, 12_000);
        let seconds = 20 + tokens.div_ceil(16);
        Self { tokens: tokens as i64, seconds: seconds as u64 }
    }
}

/// The model behind the v2 steps: an injected `review_v2_generate`, or `ollama_generate`.
enum ModelGenerate<'a> {
    Injected(&'a dyn Callable),
    Ollama(Value),
}

/// The inner `call(model, msgs, timeout)` of the mixin: one step through `self.generation`.
struct StepCall<'a> {
    model: &'a ModelGenerate<'a>,
    h: &'a Host<'a>,
    schema: &'a Value,
    validator: &'a dyn Validator,
    thinking: Value,
    step: String,
    step_timeout: Value,
    remaining_tokens: &'a Cell<i64>,
}

impl Generator for StepCall<'_> {
    fn generate<'a>(&'a self, _model: Value, messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            let timeout = crate::developer_job::py_min(timeout, self.step_timeout.clone());
            match self.model {
                ModelGenerate::Injected(f) => {
                    // The Python caller's own schema objects and validator stand in for Rust's.
                    let name = v2::schema_name(self.schema).unwrap_or("");
                    let (schema, validator) = crate::jobs_bridge::v2_schema_args(name, self.schema)?;
                    let args = vec![messages, schema, validator, timeout, self.thinking.clone(), s(&self.step)];
                    f.call(args, Map::new(), scope).await
                }
                ModelGenerate::Ollama(model) => {
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_default, brief_job: None };
                    let think_limit = json!(v2::THINK_CALL_LIMIT_S);
                    let mut generate = v2::ollama_generate(model.clone(), think_limit, json!(earendel_address::port()), &chat);
                    generate.remaining_tokens = Some(self.remaining_tokens);
                    let (value, metrics) = generate
                        .generate(messages, self.schema, self.validator, timeout, self.thinking.clone(), &self.step)
                        .await
                        .map_err(JobError::from)?;
                    Ok(py::tuple(vec![value, metrics]))
                }
            }
        })
    }
}

struct V2Generate<'a> {
    job: &'a Job,
    h: &'a Host<'a>,
    model: ModelGenerate<'a>,
    remaining_tokens: Cell<i64>,
}

impl Generate for V2Generate<'_> {
    fn generate<'a>(&'a self, messages: Value, schema: &'a Value, validator: &'a dyn Validator, timeout: Value, thinking: Value, step: &'a str) -> Fut<'a, Generated> {
        Box::pin(async move {
            let call = StepCall {
                model: &self.model, h: self.h, schema, validator, thinking, step: step.to_string(),
                step_timeout: timeout, remaining_tokens: &self.remaining_tokens,
            };
            let result = self.job.generation(self.h, &call, messages).await.map_err(JobError::into_fail)?;
            py::unpack2(result).map_err(JobError::into_fail)
        })
    }
}

impl Job {
    fn review_v2_fingerprint(&self, h: &Host<'_>) -> JR<String> {
        let contract = &self.inputs;
        let snapshot = Value::Object(self.source_snapshot(h)?);
        let support = self.with_state(|st| st.support.clone());
        v2::fingerprint(contract.required(Field::Request)?, contract.required(Field::Runtime)?, contract.required(Field::Role)?, &snapshot, &support)
            .map_err(JobError::from)
    }

    /// Only complete observations on the exact delivered page qualify for a single-call review.
    fn observed_web_checks(&self, h: &Host<'_>, source: &Map<String, Value>) -> JR<Option<Value>> {
        if self.inputs.field(Field::StaticFormat) != "html" || source.len() != 1 {
            return Ok(None);
        }
        let path = source.keys().next().expect("one source").to_ascii_lowercase();
        if !(path.ends_with(".html") || path.ends_with(".htm")) {
            return Ok(None);
        }
        let state = self.source_state(h)?;
        self.with_state(|st| {
            let verdict = &st.tl.checker_verdict;
            let contract = &st.tl.acceptance_contract;
            if contract["kind"] != "web" || verdict["state"] != "observed_pass" || verdict["source_state"] != state {
                return Ok(None);
            }
            let (Some(observed), Some(checks)) = (verdict["observed"].as_array(), contract["checks"].as_array()) else { return Ok(None) };
            if checks.is_empty() || observed.len() != checks.len() || verdict["ran"] != checks.len() || verdict["checks"] != checks.len() {
                return Ok(None);
            }
            let mut rows = Vec::with_capacity(checks.len());
            for (index, (row, check)) in observed.iter().zip(checks).enumerate() {
                if row["origin"] != "check" || row["index"] != index || row["ran"] != true || row["timed_out"] != false
                    || row["observed"].as_str().is_none_or(|s| s.trim().is_empty()) {
                    return Ok(None);
                }
                rows.push(json!({"given":check["given"], "expected":check["sees"], "observed":row["observed"]}));
            }
            Ok(Some(Value::Array(rows)))
        })
    }

    fn observed_cli_checks(&self, h: &Host<'_>, source: &Map<String, Value>) -> JR<Option<Value>> {
        if source.len() != 1 || !self.script_only() || ReviewBudget::for_source(source, self.inputs.field(Field::Request)).tokens > 1600
            || h.workspace.read_recipe()?.is_some() {
            return Ok(None);
        }
        let path = source.keys().next().expect("one source");
        let state = self.source_state(h)?;
        self.with_state(|st| {
            let contract = &st.tl.acceptance_contract;
            let verdict = &st.tl.checker_verdict;
            let unjudged = verdict["state"] == "reserved" && verdict["reason"] == "not_judged"
                && verdict["problems"].as_array().is_none_or(|list| list.iter().all(|p| p[0] == "not_judged"));
            if contract["kind"] != "cli" || (verdict["state"] != "observed_pass" && !unjudged) || verdict["source_state"] != state
                || verdict["cli_contract_sha256"] != py::sha256_hex(contract.to_string().as_bytes()) {
                return Ok(None);
            }
            let (Some(rows), Some(checks)) = (verdict["observed"].as_array(), contract["checks"].as_array()) else { return Ok(None) };
            let acceptance = &verdict["host_acceptance"];
            if !acceptance.is_null() && (acceptance["ok"] != true || acceptance["waived"] == true || py::truthy(&acceptance["example_failures"])
                || py::truthy(&acceptance["disagreements"]) || py::truthy(&acceptance["unvalidated_disagreements"])) {
                return Ok(None);
            }
            if checks.is_empty() || verdict["checks"] != checks.len() || verdict["ran"] != rows.iter().filter(|r| r["ran"] == true).count() {
                return Ok(None);
            }
            let mut primary = Vec::new();
            let mut supplemental = Vec::new();
            for row in rows {
                if row["origin"] != "check" {
                    supplemental.push(row);
                    continue;
                }
                let index = primary.len();
                let Some(check) = checks.get(index) else { return Ok(None) };
                if row["index"] != index || row["ran"] != true || row["timed_out"] != false || row["exit_code"] != 0
                    || py::truthy(&row["missing"]) || row["observed"].as_str().is_none_or(|text| text.trim().is_empty())
                    || crate::developer_checker::script_of(contract, &check["given"]).as_ref() != Some(path) {
                    return Ok(None);
                }
                primary.push(json!({"index":index,"given":check["given"],"expected":check["sees"],"shows":check["shows"],
                    "exit_code":row["exit_code"],"observed":row["observed"]}));
            }
            if primary.len() != checks.len() { return Ok(None); }
            Ok(Some(json!({"state":verdict["state"],"reason":verdict["reason"],"problems":verdict["problems"],
                "command":contract["command"],"output":contract["output"],"primary":primary,"supplemental":supplemental,
                "host_acceptance":verdict["host_acceptance"]})))
        })
    }

    pub(crate) fn insufficient_review(report: &Value) -> bool {
        report["web_review_outcome"] == "insufficient" || report["cli_review_outcome"] == "insufficient"
    }

    /// A reviewer can predict a fault. Only a reproducible consequence can send a verified page back.
    async fn probe_web_concern(&self, h: &Host<'_>, page: &str, evidence: &[Value], result: &mut Value, deadline: tokio::time::Instant) -> JR<()> {
        let finding = &result["judge"];
        let run = h.workspace.check_web(s(page), finding["reproduction"].clone(), h.cancel.as_value(), false);
        let response = tokio::time::timeout_at(deadline, run).await;
        if h.cancel.is_set() {
            return Err(JobError::cancelled());
        }
        let reason = match response {
            Ok(Ok(probe)) => {
                let reason = probe["reason"].as_str().unwrap_or("");
                let predicted = finding["wrong_output"].as_str().unwrap_or("").trim();
                let already_passed = evidence.iter().any(|row| row["given"]["steps"] == finding["reproduction"]
                    && row["observed"].as_str().is_some_and(|text| text.lines().any(|line| line.trim() == predicted)));
                let control_label = py::list(&probe["controls"]).iter().any(|control| control["name"] == predicted);
                let reproduced = match reason {
                    "page_errors" | "load_failed" => true,
                    "step_failed" => {
                        let required = finding["requirement_quote"].as_str().unwrap_or("").to_lowercase();
                        py::list(&probe["steps"]).iter().any(|step| step["ok"] == false
                            && step["target"].as_str().filter(|s| !s.trim().is_empty()).is_some_and(|name| required.contains(&name.to_lowercase())))
                    }
                    "" => probe["ok"] == true && !predicted.is_empty() && !already_passed && !control_label
                        && probe["text"].as_str().is_some_and(|text| text.lines().any(|line| line.trim() == predicted)),
                    _ => false,
                };
                result["browser_counterexample"] = json!({"reproduced":reproduced,"steps":finding["reproduction"],"reason":reason,
                    "text":crate::jobs_py::str_or_empty(&probe["text"]).chars().take(1000).collect::<String>()});
                if reproduced { return Ok(()) }
                if reason.is_empty() { earendel_i18n::tr("la pagina non ha riprodotto il risultato errato previsto").to_owned() }
                else { earendel_i18n::trf!("il browser ha restituito {} senza confermare il difetto previsto", reason) }
            }
            Ok(Err(error)) if error.is("Cancelled") => return Err(error),
            Ok(Err(_)) => earendel_i18n::tr("il controllo della pagina non era disponibile").to_owned(),
            Err(_) => earendel_i18n::tr("il tempo disponibile per la controprova è terminato").to_owned(),
        };
        result["web_review_outcome"] = json!("insufficient");
        result["summary"] = json!(earendel_i18n::trf!("Resta una riserva sulla revisione: {}.", reason));
        result["reasons"] = json!([{"kind":"web_review","detail":result["summary"]}]);
        Ok(())
    }

    pub fn current_review_v2(&self, h: &Host<'_>) -> JR<Value> {
        if self.with_state(|st| st.review_report.is_null()) {
            return Ok(Value::Null);
        }
        let fingerprint = self.review_v2_fingerprint(h)?;
        let cli = self.with_state(|st| st.review_report.get("cli_evidence_sha256").is_some());
        let key = if cli { "cli_evidence_sha256" } else { "web_evidence_sha256" };
        let expected = self.with_state(|st| st.review_report[key].as_str().map(str::to_owned));
        let evidence_changed = if let Some(expected) = expected {
            let source = self.source_snapshot(h)?;
            (if cli { self.observed_cli_checks(h, &source)? } else { self.observed_web_checks(h, &source)? })
                .is_none_or(|rows| py::sha256_hex(rows.to_string().as_bytes()) != expected)
        } else { false };
        self.with_state(|st| {
            if evidence_changed || !py::eq(py::idx(&st.review_report, "review_fingerprint")?, &s(&fingerprint)) {
                st.review_report = Value::Null;
                st.report_gen += 1;
                st.review_status = "not_started".into();
                return Ok(Value::Null);
            }
            Ok(st.review_report.clone())
        })
    }

    pub fn review_no_progress_v2(&self, h: &Host<'_>) -> JR<bool> {
        let report = self.current_review(h)?;
        if report.is_null() || Self::insufficient_review(&report) || py::truthy(py::idx(&report, "finish")?) {
            return Ok(false);
        }
        let key = py::str_of(py::idx(&report, "review_fingerprint")?);
        self.with_state(|st| {
            let refusals = st.review_v2_refused.get_or_insert_with(Default::default);
            Ok(refusals.get(&key).copied().unwrap_or(0) >= self.a().refusals_per_source)
        })
    }

    pub async fn review_v2(&self, h: &Host<'_>, step: Value) -> JR<bool> {
        let current = self.current_review(h)?;
        if !current.is_null() {
            let finish = py::idx(&current, "finish")?.clone();
            if !py::truthy(&finish) && !Self::insufficient_review(&current) {
                let key = py::str_of(py::idx(&current, "review_fingerprint")?);
                self.with_state(|st| {
                    let refusals = st.review_v2_refused.get_or_insert_with(Default::default);
                    *refusals.entry(key).or_insert(0) += 1;
                })
            }
            return Ok(py::truthy(&finish));
        }
        let reviewer_model = if py::truthy(&self.a().review_v2_model) { self.a().review_v2_model.clone() } else { self.with_state(|st| st.model.clone()) };
        let model = match h.review_v2_generate {
            Some(f) => ModelGenerate::Injected(f),
            None => ModelGenerate::Ollama(reviewer_model.clone()),
        };
        self.with_state(|st| st.review_status = "pending".into());
        self.progress_event(h, Some("review"), true, vec![]);
        self.phase(h, earendel_i18n::tr("Progetto: controllo i requisiti uno per uno.")).await?;
        let fingerprint_before = self.review_v2_fingerprint(h)?;
        let contract = &self.inputs;
        let source = self.source_snapshot(h)?;
        let request = contract.required(Field::Request)?;
        let budget = ReviewBudget::for_source(&source, request);
        let generate = V2Generate { job: self, h, model, remaining_tokens: Cell::new(budget.tokens) };
        let web_evidence = self.observed_web_checks(h, &source)?;
        let cli_evidence = self.observed_cli_checks(h, &source)?;
        let evidence_hash = web_evidence.as_ref().map(|rows| py::sha256_hex(rows.to_string().as_bytes()));
        let snapshot = Value::Object(source);
        let (support, checks, brief) = self.with_state(|st| {
            let checks: Vec<Value> = st.feedback.iter().filter(|row| py::has(row, "profile")).cloned().collect();
            (st.support.clone(), checks, if self.kind.tool_loop { st.tl.brief.clone() } else { Value::Null })
        });
        let no_thinking = self.with_state(|st| st.review_no_thinking.clone());
        let options = v2::ReviewOptions {
            // For a small deliverable use the same schemas and evidence without a separate reasoning pass.
            thinking: if budget.tokens <= 2048 { json!(false) } else { self.a().review_v2_thinking.clone() },
            timeout: json!(budget.seconds),
            brief,
            no_thinking,
            web_evidence,
            cli_evidence,
            ..Default::default()
        };
        let deadline = tokio::time::Instant::now() + std::time::Duration::from_secs(budget.seconds);
        let result = v2::run_review_v2(
            &generate,
            contract.required(Field::Request)?,
            contract.required(Field::Runtime)?,
            contract.required(Field::Role)?,
            &snapshot,
            &support,
            &Value::Array(checks),
            &options,
        )
        .await;
        let mut result = match result {
            Ok(result) => result,
            Err(error) if options.cli_evidence.is_some() && matches!(error.message(),
                "review_time_budget_exhausted" | "review_token_budget_exhausted" | "review_output_limit" |
                "review_thinking_budget" | "review_invalid_json" | "review_invalid_answer") => {
                let summary = match error.message() {
                    "review_invalid_json" | "review_invalid_answer" => earendel_i18n::tr("Il programma è stato eseguito. La revisione finale non ha restituito un giudizio utilizzabile."),
                    _ => earendel_i18n::tr("Il programma è stato eseguito. La revisione finale ha raggiunto il limite prima di giudicare tutti i requisiti."),
                };
                json!({"finish":false,"summary":summary,"incomplete_reason":error.message(),"cli_review_outcome":"insufficient",
                    "fingerprint":fingerprint_before,"reasons":[{"kind":"cli_review","detail":summary}]})
            }
            Err(error) => {
                if matches!(error.message(), "review_time_budget_exhausted" | "review_token_budget_exhausted") {
                    self.with_state(|st| {
                        st.review_status = "incomplete".into();
                        st.history.push(json!({
                            "phase": "review_incomplete", "step": step, "reason": error.message(),
                            "wall_limit_s": budget.seconds, "output_token_limit": budget.tokens,
                        }));
                    })
                }
                return Err(JobError::from(error));
            }
        };
        if result["web_review_outcome"] == "material_problem" {
            if self.review_v2_fingerprint(h)? != fingerprint_before { return Err(JobError::value("review_source_changed")); }
            let page = snapshot.as_object().and_then(|files| files.keys().next()).expect("single-page review");
            let rows = options.web_evidence.as_ref().and_then(Value::as_array).expect("observed page");
            self.probe_web_concern(h, page, rows, &mut result, deadline).await?;
        }
        if self.review_v2_fingerprint(h)? != fingerprint_before {
            return Err(JobError::value("review_source_changed"));
        }
        let finish = py::idx(&result, "finish")?.clone();
        let summary = py::idx(&result, "summary")?.clone();
        let fingerprint = py::idx(&result, "fingerprint")?.clone();
        let mut report = py::dict(vec![
            ("state", s("model_review_completed")),
            ("finish", finish.clone()),
            ("summary", summary.clone()),
            ("acceptance_verified", json!(false)),
            ("execution_observed", json!(false)),
            ("model", reviewer_model),
            ("reviewer", s("v2")),
            ("review_fingerprint", fingerprint.clone()),
            ("source_fingerprint", fingerprint.clone()),
            ("request_sha256", s(&py::sha_text(contract.required(Field::Request)?)?)),
            ("summary_sha256", s(&py::sha_text(&summary)?)),
        ]);
        if let Some(hash) = evidence_hash.filter(|_| result["metrics"].get("web_review").is_some()) {
            report["web_evidence_sha256"] = json!(hash);
            report["web_review_outcome"] = result["web_review_outcome"].clone();
            if let Some(probe) = result.get("browser_counterexample") { report["browser_counterexample"] = probe.clone(); }
        }
        if let Some(rows) = options.cli_evidence.as_ref().filter(|_| result.get("cli_review_outcome").is_some()) {
            report["cli_evidence_sha256"] = json!(py::sha256_hex(rows.to_string().as_bytes()));
            report["cli_review_outcome"] = result["cli_review_outcome"].clone();
            if let Some(reason) = result.get("incomplete_reason") {
                report["state"] = json!("model_review_incomplete");
                report["incomplete_reason"] = reason.clone();
            }
        }
        self.with_state(|st| {
            for runaway in v2::runaway_steps(get(&result, "metrics")) {
                if !st.review_no_thinking.contains(&runaway) {
                    st.review_no_thinking.push(runaway);
                }
            }
            st.review_report = report.clone();
            st.report_gen += 1;
            st.review_status = if py::truthy(&finish) { "completed".into() } else if result.get("incomplete_reason").is_some() { "incomplete".into() } else { "concern".into() };
            if !py::truthy(&finish) {
                st.review_v2_refused.get_or_insert_with(Default::default).insert(py::str_of(&fingerprint), 1);
            }
            let mut row = Map::new();
            row.insert("step".into(), step);
            row.insert("phase".into(), s("review"));
            row.insert("wall_limit_s".into(), json!(budget.seconds));
            row.insert("output_token_limit".into(), json!(budget.tokens));
            row.insert("scope".into(), s("model_static_review_v2"));
            for (k, v) in report.as_object().expect("dict") {
                row.insert(k.clone(), v.clone());
            }
            for key in ["requirements", "defects", "searches", "judge", "trace_coverage", "reasons", "dropped", "metrics"] {
                row.insert(key.into(), get(&result, key).clone());
            }
            st.history.push(Value::Object(row));
            Ok(py::truthy(&finish))
        })
    }
}

/// `PyFail` of the review module back to the job's error (attributes restored).
pub fn fail(error: PyFail) -> JobError {
    JobError::from(error)
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn final_review_budget_grows_with_the_work_to_review() {
        let small = json!({"notes.html": "x".repeat(3072)});
        let large = json!({"service.rs": "y".repeat(24 * 1024), "client.rs": "z".repeat(12 * 1024)});
        let request = json!("Implement the requested behavior");
        let small = ReviewBudget::for_source(small.as_object().unwrap(), &request);
        let large = ReviewBudget::for_source(large.as_object().unwrap(), &request);
        assert_eq!((small.tokens, small.seconds), (1600, 120));
        assert!(large.seconds > small.seconds && large.tokens > small.tokens);
    }
}
