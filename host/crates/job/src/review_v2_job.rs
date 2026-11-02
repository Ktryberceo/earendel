//! `ReviewV2Mixin` (scripts/developer_review_v2.py): replaces only the static review step of a
//! DeveloperJob or ToolLoopJob with the requirement-tracing reviewer of `developer_review_v2.rs`.
//!
//! The verdict is cached per source fingerprint (temperature 0). Without a source change a
//! repeated finish gets the same verified verdict, so there is no reconsideration path: the
//! actor must change source to resolve a verified problem. After REFUSALS_PER_SOURCE refusals of
//! the same source, a further finish gets the host's "review_no_progress" stop instead of the
//! cached rejection again (u05, 2026-10-19: 60 finishes on one unchanged source).

use crate::developer_job::{Generator, Host, Job};
use crate::developer_review_v2::{self as v2, Fut, Generate, Generated, PyFail, Validator};
use crate::jobs_host::{Callable, JobError, Scope, JR};
use crate::jobs_py::{self as py, get, s};
use serde_json::{json, Map, Value};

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
}

impl Generator for StepCall<'_> {
    fn generate<'a>(&'a self, _model: Value, messages: Value, timeout: Value, scope: Scope) -> Fut<'a, JR<Value>> {
        Box::pin(async move {
            match self.model {
                ModelGenerate::Injected(f) => {
                    // The Python caller's own schema objects and validator stand in for Rust's.
                    let name = v2::schema_name(self.schema).unwrap_or("");
                    let (schema, validator) = crate::jobs_bridge::v2_schema_args(name, self.schema)?;
                    let args = vec![messages, schema, validator, timeout, self.thinking.clone(), s(&self.step)];
                    f.call(args, Map::new(), scope).await
                }
                ModelGenerate::Ollama(model) => {
                    let chat = crate::jobs_bridge::NativeChat { h: self.h, scope, python: self.h.chat_turn_default };
                    let think_limit = json!(v2::THINK_CALL_LIMIT_S);
                    let generate = v2::ollama_generate(model.clone(), think_limit, json!(11434), &chat);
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
}

impl Generate for V2Generate<'_> {
    fn generate<'a>(&'a self, messages: Value, schema: &'a Value, validator: &'a dyn Validator, _timeout: Value, thinking: Value, step: &'a str) -> Fut<'a, Generated> {
        Box::pin(async move {
            let call = StepCall { model: &self.model, h: self.h, schema, validator, thinking, step: step.to_string() };
            let result = self.job.generation(self.h, &call, messages).await.map_err(JobError::into_fail)?;
            py::unpack2(result).map_err(JobError::into_fail)
        })
    }
}

impl Job {
    fn review_v2_fingerprint(&self, h: &Host<'_>) -> JR<String> {
        let contract = self.contract();
        let snapshot = Value::Object(self.source_snapshot(h)?);
        let support = self.st().support.clone();
        v2::fingerprint(py::idx(&contract, "request")?, py::idx(&contract, "runtime")?, py::idx(&contract, "role")?, &snapshot, &support)
            .map_err(JobError::from)
    }

    pub fn current_review_v2(&self, h: &Host<'_>) -> JR<Value> {
        if self.st().review_report.is_null() {
            return Ok(Value::Null);
        }
        let fingerprint = self.review_v2_fingerprint(h)?;
        let mut st = self.st();
        if !py::eq(py::idx(&st.review_report, "review_fingerprint")?, &s(&fingerprint)) {
            st.review_report = Value::Null;
            st.report_gen += 1;
            st.review_status = "not_started".into();
            return Ok(Value::Null);
        }
        Ok(st.review_report.clone())
    }

    pub fn review_no_progress_v2(&self, h: &Host<'_>) -> JR<bool> {
        let report = self.current_review(h)?;
        if report.is_null() || py::truthy(py::idx(&report, "finish")?) {
            return Ok(false);
        }
        let key = py::str_of(py::idx(&report, "review_fingerprint")?);
        let mut st = self.st();
        let refusals = st.review_v2_refused.get_or_insert_with(Default::default);
        Ok(refusals.get(&key).copied().unwrap_or(0) >= self.a().refusals_per_source)
    }

    pub async fn review_v2(&self, h: &Host<'_>, step: Value) -> JR<bool> {
        let current = self.current_review(h)?;
        if !current.is_null() {
            let finish = py::idx(&current, "finish")?.clone();
            if !py::truthy(&finish) {
                let key = py::str_of(py::idx(&current, "review_fingerprint")?);
                let mut st = self.st();
                let refusals = st.review_v2_refused.get_or_insert_with(Default::default);
                *refusals.entry(key).or_insert(0) += 1;
            }
            return Ok(py::truthy(&finish));
        }
        let reviewer_model = if py::truthy(&self.a().review_v2_model) { self.a().review_v2_model.clone() } else { self.st().model.clone() };
        let model = match h.review_v2_generate {
            Some(f) => ModelGenerate::Injected(f),
            None => ModelGenerate::Ollama(reviewer_model.clone()),
        };
        let generate = V2Generate { job: self, h, model };
        self.st().review_status = "pending".into();
        self.progress_event(h, Some("review"), true, vec![]);
        self.phase(h, "Progetto: controllo i requisiti uno per uno.").await?;
        let fingerprint_before = self.review_v2_fingerprint(h)?;
        let contract = self.contract();
        let snapshot = Value::Object(self.source_snapshot(h)?);
        let (support, checks, brief) = {
            let st = self.st();
            let checks: Vec<Value> = st.feedback.iter().filter(|row| py::has(row, "profile")).cloned().collect();
            (st.support.clone(), checks, if self.kind.tool_loop { st.tl.brief.clone() } else { Value::Null })
        };
        let no_thinking = self.st().review_no_thinking.clone();
        let options = v2::ReviewOptions { thinking: self.a().review_v2_thinking.clone(), brief, no_thinking, ..Default::default() };
        let result = v2::run_review_v2(
            &generate,
            py::idx(&contract, "request")?,
            py::idx(&contract, "runtime")?,
            py::idx(&contract, "role")?,
            &snapshot,
            &support,
            &Value::Array(checks),
            &options,
        )
        .await
        .map_err(JobError::from)?;
        if self.review_v2_fingerprint(h)? != fingerprint_before {
            return Err(JobError::value("review_source_changed"));
        }
        let finish = py::idx(&result, "finish")?.clone();
        let summary = py::idx(&result, "summary")?.clone();
        let fingerprint = py::idx(&result, "fingerprint")?.clone();
        let report = py::dict(vec![
            ("state", s("model_review_completed")),
            ("finish", finish.clone()),
            ("summary", summary.clone()),
            ("acceptance_verified", json!(false)),
            ("execution_observed", json!(false)),
            ("model", reviewer_model),
            ("reviewer", s("v2")),
            ("review_fingerprint", fingerprint.clone()),
            ("source_fingerprint", fingerprint.clone()),
            ("request_sha256", s(&py::sha_text(py::idx(&contract, "request")?)?)),
            ("summary_sha256", s(&py::sha_text(&summary)?)),
        ]);
        let mut st = self.st();
        for runaway in v2::runaway_steps(get(&result, "metrics")) {
            if !st.review_no_thinking.contains(&runaway) {
                st.review_no_thinking.push(runaway);
            }
        }
        st.review_report = report.clone();
        st.report_gen += 1;
        st.review_status = if py::truthy(&finish) { "completed".into() } else { "concern".into() };
        if !py::truthy(&finish) {
            st.review_v2_refused.get_or_insert_with(Default::default).insert(py::str_of(&fingerprint), 1);
        }
        let mut row = Map::new();
        row.insert("step".into(), step);
        row.insert("phase".into(), s("review"));
        row.insert("scope".into(), s("model_static_review_v2"));
        for (k, v) in report.as_object().expect("dict") {
            row.insert(k.clone(), v.clone());
        }
        for key in ["requirements", "defects", "searches", "judge", "trace_coverage", "reasons", "dropped", "metrics"] {
            row.insert(key.into(), get(&result, key).clone());
        }
        st.history.push(Value::Object(row));
        Ok(py::truthy(&finish))
    }
}

/// `PyFail` of the review module back to the job's error (attributes restored).
pub fn fail(error: PyFail) -> JobError {
    JobError::from(error)
}
