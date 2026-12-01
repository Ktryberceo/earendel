//! `DeveloperJob.context()`: the plan actor's two messages, within CONTEXT_BYTES.
//!
//! Every byte here is what the model reads; the strings are Python's, in Python's order.

use earendel_sandbox::check_profile::CheckProfile;
use earendel_core::developer_contract::Field;
use crate::developer_job::{RequiredField, edit_path_field, Host, Job};
use crate::developer_jobs::{self as dj};
use crate::jobs_host::{JobError, JR};
use crate::jobs_py::{self as py, dict, get, s};
use earendel_core::developer_context::{self as dc, pyobj};
use pycompat::json::Dumps;
use pycompat::text;
use serde_json::{json, Map, Value};

fn row_is(row: &Value, key: &str, value: &str) -> bool {
    get(row, key).as_str() == Some(value)
}

/// `row.get('ok') is False`.
fn ok_false(row: &Value) -> bool {
    get(row, "ok") == &json!(false)
}

/// The bounded excerpt of one output stream.
fn bounded_stream(bounded: &mut Map<String, Value>, item: &Value, stream: &str, cap: usize, seen: &mut Vec<String>) -> JR<()> {
    let text_value = if py::has(item, stream) { py::str_of(get(item, stream)) } else { String::new() };
    let payload = text_value.into_bytes();
    let digest = py::sha256_hex(&payload);
    if !payload.is_empty() && seen.contains(&digest) {
        bounded.insert(stream.into(), s(""));
        bounded.insert(format!("{stream}_same_as_sha256"), s(&digest));
        return Ok(());
    }
    if !payload.is_empty() {
        seen.push(digest.clone());
        bounded.insert(format!("{stream}_sha256"), s(&digest));
    }
    let shown = if payload.len() <= cap {
        py::decode_replace(&payload)
    } else {
        let mut cut = payload[..cap / 2].to_vec();
        cut.extend_from_slice(b"\n[output excerpt; middle omitted]\n");
        cut.extend_from_slice(&payload[payload.len() - cap / 2..]);
        py::decode_replace(&cut)
    };
    bounded.insert(stream.into(), s(&shown));
    if payload.len() > cap {
        bounded.insert(format!("{stream}_omitted_bytes"), json!(payload.len() - cap));
    }
    Ok(())
}

/// `actor_instruction(runtime)`, or the module function a caller replaced (`h.overrides`, the
/// parity proxy's patched `developer_jobs.actor_instruction`), called where Python calls it.
fn actor_instruction(h: &Host<'_>, runtime: &Value) -> JR<Value> {
    match h.overrides.get("actor_instruction") {
        Some(f) => f.call_sync(vec![runtime.clone()], Map::new()),
        None => Ok(s(dj::actor_instruction(runtime))),
    }
}

/// `compact_actor_prerequisites(prerequisites)`, or its replacement.
fn compact_actor_prerequisites(h: &Host<'_>, prerequisites: &Value) -> JR<Value> {
    match h.overrides.get("compact_actor_prerequisites") {
        Some(f) => f.call_sync(vec![prerequisites.clone()], Map::new()),
        None => Ok(dj::compact_actor_prerequisites(prerequisites)),
    }
}

/// `bounded, compacted = compact_migration_feedback(item, bounded, binding, source_hashes)`, or
/// its replacement.
fn compact_migration_feedback(h: &Host<'_>, item: &Value, bounded: &Value, binding: &Value, hashes: &Map<String, Value>) -> JR<(Value, bool)> {
    let Some(f) = h.overrides.get("compact_migration_feedback") else {
        return Ok(dj::compact_migration_feedback(item, bounded, binding, hashes));
    };
    let result = f.call_sync(vec![item.clone(), bounded.clone(), binding.clone(), Value::Object(hashes.clone())], Map::new())?;
    match py::items(&result).map(Vec::as_slice) {
        Some([view, compacted]) => Ok((view.clone(), py::truthy(compacted))),
        _ => Err(JobError::raise("ValueError", "not enough values to unpack")),
    }
}

pub fn context(job: &Job, h: &Host<'_>) -> JR<Value> {
    job.with_state(|st| st.host_context_prerequisites = None);
    let cfg = job.cfg();
    let snapshot = job.source_snapshot(h)?;
    let report = job.current_review(h)?;
    let review_repair_required = job.review_repair_required(h)?;
    let actual_prerequisites = h.workspace.prerequisites()?;
    let (history, feedback_rows, support, prepared, binding, readonly) = job.with_state(|st| (st.history.clone(), st.feedback.clone(), st.support.clone(), st.prepared_support.clone(), st.migration_binding.clone(), st.source_readonly));
    let contract = &job.inputs;
    let runtime = contract.required(Field::Runtime)?.clone();
    // Only this job's observed consecutive source failures count. A resume
    // receipt supplies feedback, not a fabricated history of rejected edits.
    let streak = |reason: &str| {
        let mut n = 0;
        for row in history.iter().rev() {
            if row_is(row, "phase", "generation") {
                continue;
            }
            if row_is(row, "phase", "source") && ok_false(row) && row_is(row, "reason", reason) {
                n += 1;
            } else {
                break;
            }
        }
        n
    };
    let missing_streak = streak("edit_source_missing");
    let mandatory_profiles: Vec<String> = job.mandatory_checks(h)?.iter().map(|c| py::str_of(&c["profile"])).collect();
    let failed_mandatory = feedback_rows.iter().any(|row| {
        get(row, "profile").as_str().is_some_and(|p| mandatory_profiles.iter().any(|m| m == p)) && ok_false(row)
    });
    let mut strategy: Vec<(&str, Value)> = Vec::new();
    if missing_streak >= 2 && !snapshot.is_empty() && failed_mandatory {
        strategy = vec![("repair_strategy", s("complete_files_after_repeated_missing_edit"))];
    }
    let unchanged_streak = streak("source_change_required");
    let any_source = snapshot.values().any(|t| !text::strip(&py::str_of(t)).is_empty());
    let concern_report = !report.is_null() && !py::truthy(py::idx(&report, "finish")?);
    if unchanged_streak >= 2 && !readonly && any_source && (concern_report || failed_mandatory) {
        strategy = vec![("repair_strategy", s("complete_files_after_repeated_unchanged_source"))];
    }
    // Current-job host observations only; feedback resets after a valid
    // plan, and resume receipts must not invent a past plan rejection.
    let xor = history.iter().any(|row| {
        let error = get(row, "plan_error");
        row_is(row, "phase", "plan")
            && ok_false(row)
            && row_is(row, "reason", "invalid_plan")
            && py::is_dict(error)
            && row_is(error, "reason", "duplicate_path")
            && get(error, "field").as_str().is_some_and(edit_path_field)
    });
    if xor {
        strategy.retain(|(k, _)| *k != "repair_representation_xor");
        strategy.push(("repair_representation_xor", json!(true)));
    }
    let strategy_kind = strategy.iter().find(|(k, _)| *k == "repair_strategy").and_then(|(_, v)| v.as_str()).map(String::from);
    let rust = runtime.as_str() == Some("rust");
    // Documentation for the first generation only: never a workspace seed,
    // application source, receipt field or substitute for application tests.
    let example = py::truthy(&support)
        && prepared.is_null()
        && rust
        && py::truthy(contract.field(Field::NeedsLaunch))
        && snapshot.is_empty()
        && feedback_rows.is_empty()
        && history.is_empty();
    let mut diagnostic_caps: Vec<(i128, usize)> = [8192, 4096, 1024].iter().map(|cap| (dj::RUST_ERROR_SUMMARY_BYTES, *cap)).collect();
    if rust {
        // Preserve all source/brief/API bytes. Only diagnostics become more
        // compact, with raw hashes and explicit omitted-cause/byte counts.
        diagnostic_caps.extend([4096i128, 2048, 1024, 512, 256].iter().map(|cap| (*cap, 1024usize)));
    }
    // Try the established diagnostic reductions first. Only if every one
    // overflows, avoid duplicating the full late directive in required_action.
    let mut attempts: Vec<(bool, bool, bool, i128, usize, bool)> = Vec::new();
    attempts.extend(diagnostic_caps.iter().map(|(sc, cap)| (false, false, false, *sc, *cap, false)));
    attempts.extend(diagnostic_caps.iter().map(|(sc, cap)| (true, false, false, *sc, *cap, false)));
    // Structural fallback only after established reductions fail: JSON
    // whitespace carries no meaning. Binding remains in the full report and
    // history; actor context already carries the current source/request/SDK.
    for compact_report in [false, true] {
        attempts.extend(diagnostic_caps.iter().map(|(sc, cap)| (true, true, compact_report, *sc, *cap, false)));
    }
    // Last resort: the same explicit diagnostic/report excerpts, not source
    // or API truncation. Actual outputs and full model reports stay in history.
    attempts.extend([512usize, 256].iter().map(|cap| (true, true, true, 256, *cap, false)));
    if !binding.is_null() {
        attempts.extend([512usize, 256].iter().map(|cap| (true, true, true, 256, *cap, true)));
    }
    let root = h.workspace.root()?;
    let source_hashes: Map<String, Value> = snapshot
        .iter()
        .map(|(path, text_value)| Ok((path.clone(), s(&py::sha_text(text_value)?))))
        .collect::<JR<_>>()?;
    let mut context_text = String::new();
    let mut concern = false;
    let mut failed = false;
    for (compact_action, compact_json, compact_report, summary_cap, cap, compact_feedback) in attempts {
        let compiler_errors = if rust { dj::rust_error_summary(&feedback_rows, root.as_deref(), summary_cap)? } else { Value::Null };
        let mut feedback: Vec<Value> = Vec::new();
        let mut seen_outputs: Vec<String> = Vec::new();
        let mut success_defaults = false;
        for item in &feedback_rows {
            let mut bounded: Map<String, Value> = py::plain_dict(item)
                .map(|m| m.iter().filter(|(k, _)| !["stdout", "stderr", "artifacts", "prerequisites"].contains(&k.as_str())).map(|(k, v)| (k.clone(), v.clone())).collect())
                .unwrap_or_default();
            for stream in ["stdout", "stderr"] {
                bounded_stream(&mut bounded, item, stream, cap, &mut seen_outputs)?;
            }
            let mut bounded = Value::Object(bounded);
            if compact_feedback {
                let (view, compacted) = compact_migration_feedback(h, item, &bounded, &binding, &source_hashes)?;
                bounded = view;
                success_defaults = success_defaults || compacted;
            }
            feedback.push(bounded);
        }
        failed = !feedback_rows.is_empty() && feedback_rows.iter().any(|item| !py::truthy(get(item, "ok")));
        let mut action: String = if failed && snapshot.is_empty() {
            "Correct the rejected plan using the observed feedback below. No application source files are currently present. Create the missing requested application sources and real behavior tests. Do not edit nonexistent files or rewrite the prepared host support.".into()
        } else if failed {
            "Repair the existing application: the previous attempt FAILED. Use the observed feedback below. Fix every current compiler/test error below before claiming completion. Do not repeat unchanged failing source. Retain the original requested behavior and all existing unrelated files.".into()
        } else if feedback.is_empty() {
            "Implement the original requested application and real behavior tests.".into()
        } else {
            "All previous checks passed. Complete the requested behavior and request final verification.".into()
        };
        if failed && !snapshot.is_empty() && strategy_kind.is_none() {
            action = format!("Follow the user's explicit requested representation before general preferences. Use complete application files for requested rewrites or coupled repairs; use exact edits for local repairs. {action}");
        }
        let failed_profile = |rows: &[Value]| rows.iter().any(|item| get(item, "profile").as_str().is_some_and(|p| dj::PROFILES.contains(&p)) && ok_false(item));
        if !snapshot.is_empty() && failed_profile(&feedback) {
            action.push_str(" Submit nonempty files or edits containing the actual repair.");
        }
        if feedback.iter().any(|item| row_is(item, "reason", "source_change_required")) {
            let prefix = if failed_profile(&feedback) {
                "Checks remain failed; submit an actual source repair addressing the observed errors. "
            } else {
                "The unfinished repair made no effective source change. Submit the actual repair. "
            };
            action = format!("{prefix}{action}");
        }
        if feedback.iter().any(|item| row_is(item, "reason", "unfinished_verification_no_progress")) {
            action = "These checks already passed on unchanged source. With finish:false, change source or add a genuinely new check. If ready, finish:true requests fresh checks and review; it is not acceptance. Complete the original requested behavior and meaningful tests.".into();
        }
        let mut missing: Vec<String> = feedback
            .iter()
            .filter(|item| row_is(item, "reason", "missing_tests"))
            .map(|item| py::str_of(get(item, "profile")))
            .collect();
        missing.sort();
        missing.dedup();
        if !missing.is_empty() {
            // The check names only the reason; say where the host looks for tests.
            let where_ = |name: &str| match CheckProfile::from_name(name) {
                Some(CheckProfile::PythonTest) => Some("Python tests are unittest files named test_*.py inside a tests/ directory (tests/test_<name>.py), not at the project root."),
                Some(CheckProfile::NodeTest) => Some("Node tests are files ending in .test.js, .test.cjs or .test.mjs."),
                _ => None,
            };
            let notes: Vec<&str> = missing.iter().filter_map(|name| where_(name)).collect();
            action = format!("{} {action}", notes.join(" "));
        }
        if feedback.iter().any(|item| row_is(item, "reason", "edit_source_overlap")) {
            action = format!("Overlapping edits were rejected before any writes. Use the reported original half-open UTF-8 byte spans and zero-based edit indices: combine the containing block and its inner fragments into ONE edit of the original block with all changes, or supply the complete repaired file. {action}");
        }
        if feedback.iter().any(|item| row_is(item, "reason", "edit_source_missing") || row_is(item, "reason", "edit_source_ambiguous")) {
            action = format!("The reported edit old literal does not match exactly once in the current admitted source, despite a matching source version. Copy an exact unique literal from the current source snapshot, including braces and whitespace, or supply the complete repaired file. Do not reuse a fragment from an earlier or predicted source. {action}");
        }
        if strategy_kind.as_deref() == Some("complete_files_after_repeated_missing_edit") {
            action = format!("Repeated missing-literal edits made no source progress. Supply the complete current application file with the actual repair in files; do not repeat an edit with a nonexistent old literal. {action}");
        }
        if strategy_kind.as_deref() == Some("complete_files_after_repeated_unchanged_source") {
            action = format!("Repeated proposals made no effective source changes while required checks or the static concern remain unresolved. Supply the complete current application file with the actual repair in files, without edits. Identical source is still rejected. {action}");
        }
        if failed {
            action.push_str(" Compare expected/actual results and fixtures with the requested behavior before changing logic; preserve correct behavior and meaningful tests.");
        }
        let mut model_review = Value::Null;
        concern = concern_report;
        if concern {
            action = format!("Build/test results below are real; the separate model static reviewer raised the source-bound concern below, not an executed test failure. Compare its claimed traces with the actual code and original request; the reviewer may be mistaken. Repair concrete behavior defects and add meaningful regression assertions without discarding correct logic or tests. Named request techniques are required; use them for real. {action}");
            if review_repair_required {
                action.push_str(" Independent reconsideration completed and the same source-bound concern remains unresolved. Repair concrete defects against the request with changed source; another unchanged completion cannot resolve it. Preserve correct behavior and tests; do not make arbitrary changes merely to satisfy a critic.");
            } else if !readonly {
                action.push_str(" With finish:false, submit nonempty files or edits with an effective source change. If the concern is mistaken and no repair is needed, use finish:true and explain the disagreement against the original request and actual source; the host permits only bounded independent reconsideration, not a success claim.");
            }
            let mut review_view = py::plain_dict(&report).cloned().unwrap_or_default();
            if compact_report {
                let mut picked = Map::new();
                for key in ["state", "finish", "summary", "summary_sha256"] {
                    picked.insert(key.into(), py::idx(&report, key)?.clone());
                }
                review_view = picked;
            }
            let raw = py::encode(review_view.get("summary").unwrap_or(&Value::Null))?;
            if raw.len() > cap {
                let mut cut = raw[..cap / 2].to_vec();
                cut.extend_from_slice(b"\n[review excerpt; middle omitted]\n");
                cut.extend_from_slice(&raw[raw.len() - cap / 2..]);
                review_view.insert("summary".into(), s(&py::decode_replace(&cut)));
                review_view.insert("summary_omitted_bytes".into(), json!(raw.len() - cap));
            }
            model_review = Value::Object(review_view);
        }
        // Keep the unchanged project as a stable prefix for local inference.
        // Preserve every source byte; current errors and task remain recent.
        if readonly {
            action = dj::SOURCE_VERIFICATION_ACTION.into();
        }
        let mut c = Map::new();
        c.insert("host_support".into(), support.clone());
        if example {
            c.insert(
                "host_support_example".into(),
                dict(vec![
                    ("id", s(dj::MACOS_API_EXAMPLE_ID)),
                    ("purpose", s("API documentation only. Adapt callbacks to the requested application; supply its own behavior tests. Drawing runs only in the GUI callback.")),
                    ("code", s(dj::MACOS_API_EXAMPLE)),
                ]),
            );
        }
        if readonly {
            c.insert("source_readonly".into(), json!(true));
        }
        if !binding.is_null() {
            c.insert(
                "sqlite_migration".into(),
                dict(vec![
                    ("selected_data", binding.clone()),
                    ("host_contract", s(dj::SQLITE_MIGRATION_SPEC)),
                    ("source_path", s("migration.sql")),
                ]),
            );
        }
        let base = if compact_feedback { compact_actor_prerequisites(h, &actual_prerequisites)? } else { actual_prerequisites.clone() };
        let Some(base) = py::plain_dict(&base).cloned() else {
            return Err(JobError::raise("TypeError", "'prerequisites' must be a mapping"));
        };
        let mut prerequisites = base;
        if runtime.as_str() == Some("node") {
            prerequisites.insert("frontend_preview".into(), s(dj::NODE_PREVIEW_SPEC));
        }
        c.insert("prerequisites".into(), Value::Object(prerequisites));
        c.insert("request".into(), contract.required(Field::Request)?.clone());
        if let Some(context) = contract.as_value().get(Field::ResumeContext.name()) { c.insert("previous_job".into(), context.clone()); }
        c.insert("runtime".into(), runtime.clone());
        c.insert("role".into(), contract.required(Field::Role)?.clone());
        c.insert("source".into(), Value::Object(snapshot.clone()));
        // A project larger than this message: the sources left out are named, so the plan neither
        // recreates nor deletes them by mistake (coordinator, 2026-11-29).
        let omitted = job.with_state(|st| st.frame_omitted.clone());
        if !omitted.is_empty() {
            let shown: Vec<&String> = omitted.iter().take(200).collect();
            c.insert("sources_not_shown".into(), json!({
                "count": omitted.len(),
                "paths": shown,
                "note": "These project files exist but are not in this message (the project is larger than it). Leave them as they are unless the request needs one; to change one, write it whole only if you know its content.",
            }));
        }
        c.insert("source_sha256".into(), Value::Object(source_hashes.clone()));
        let iteration = history
            .iter()
            .map(|row| if py::has(row, "step") { py::num(get(row, "step")).unwrap_or(0.0) } else { 0.0 })
            .fold(0.0f64, f64::max);
        let any_step_float = history.iter().any(|row| get(row, "step").is_number() && !pyobj::is_int(get(row, "step")));
        c.insert("iteration".into(), if any_step_float { py::float(1.0 + iteration) } else { json!(1 + iteration as i64) });
        let phase = if failed || concern { "repair" } else if feedback.is_empty() { "implement" } else { "verify" };
        c.insert("task_phase".into(), s(phase));
        for (k, v) in &strategy {
            c.insert(k.to_string(), v.clone());
        }
        if review_repair_required {
            c.insert("review_repair_required".into(), json!(true));
        }
        if !compact_feedback {
            c.insert("required_action".into(), s(if compact_action { "Follow current_task below." } else { &action }));
        }
        c.insert("compiler_errors".into(), compiler_errors);
        c.insert("last_feedback".into(), Value::Array(feedback));
        if success_defaults {
            c.insert("last_feedback_success_defaults".into(), dj::success_feedback_defaults());
        }
        if concern {
            c.insert("model_review".into(), model_review);
        }
        c.insert("current_task".into(), s(&action));
        let opts = if compact_json { Dumps::new().ascii(false).compact() } else { Dumps::new().ascii(false) };
        context_text = py::dumps(&Value::Object(c), &opts)?;
        let messages = json!([
            {"role": "system", "content": actor_instruction(h, &runtime)?},
            {"role": "user", "content": context_text},
        ]);
        if py::dumps_len_utf8(&messages)? <= cfg.context_bytes {
            if compact_feedback {
                job.with_state(|st| st.host_context_prerequisites = Some(actual_prerequisites.clone()));
            }
            return Ok(messages);
        }
    }
    let node_or_python = runtime.as_str().is_some_and(|r| r == "node" || r == "python");
    if node_or_python && support.is_null() && actor_instruction(h, &runtime)?.as_str() == Some(dj::NON_RUST_INSTRUCTION) {
        // Do not select convenient source fragments. A final known-runtime
        // representation retains every file, request and check outcome.
        // Repeated protocol prose/escaping and inapplicable host facts are
        // reduced; exact host metadata/proofs stay in provenance/history.
        let mut compact = pyobj::loads(&s(&context_text), &pyobj::Loads::default())?;
        let mut prerequisites = compact_actor_prerequisites(h, &actual_prerequisites)?;
        let sdk = get(&prerequisites, "sdk").clone();
        if py::has(&prerequisites, "sdk") && !py::has(&prerequisites, "sdk_available") && (sdk.is_null() || sdk.is_string()) {
            // Like executable paths, SDK paths are host selections, not
            // model inputs/authority. Keep the exact path in provenance.
            let m = prerequisites.as_object_mut().expect("dict");
            m.insert("sdk_available".into(), json!(py::truthy(&sdk)));
            m.shift_remove("sdk");
        }
        let mut prerequisites = dj::non_rust_context_prerequisites(&prerequisites);
        let rows = compact["last_feedback"].as_array().cloned().unwrap_or_default();
        let mut new_rows = Vec::new();
        for (index, mut row) in rows.into_iter().enumerate() {
            if let Some(original) = feedback_rows.get(index) {
                let profile = get(original, "profile");
                let applies = matches!(profile.as_str().and_then(CheckProfile::from_name), Some(CheckProfile::PythonTest | CheckProfile::PythonCheck))
                    && ok_false(original)
                    && !py::has(&row, "stderr_same_as_sha256");
                if applies {
                    let stderr = if py::has(original, "stderr") { py::str_of(get(original, "stderr")) } else { String::new() };
                    let summary = earendel_core::developer_python_diagnostics::python_traceback_summary(
                        &s(&stderr),
                        &root.clone().map(Value::String).unwrap_or(Value::Null),
                        &json!(earendel_core::developer_python_diagnostics::PYTHON_DIAGNOSTIC_BYTES),
                    )?;
                    let errors = py::list(&summary["errors"]).to_vec();
                    let locations: Vec<String> = errors.iter().flat_map(|e| py::list(&e["locations"]).iter().map(py::str_of).collect::<Vec<_>>()).collect();
                    let unknown = locations.iter().any(|location| {
                        let (file, line) = location.rsplit_once(':').unwrap_or((location.as_str(), ""));
                        match snapshot.get(file) {
                            None => true,
                            Some(t) => line.parse::<usize>().map(|n| n > py::splitlines(&py::str_of(t)).len()).unwrap_or(true),
                        }
                    });
                    let skip = py::truthy(&summary["fallback"])
                        || locations.is_empty()
                        || errors.iter().any(|e| !py::truthy(&e["locations"]))
                        || unknown;
                    if !skip {
                        let m = row.as_object_mut().expect("dict");
                        m.shift_remove("stderr");
                        m.shift_remove("stderr_omitted_bytes");
                        m.insert(
                            "stderr_causes".into(),
                            Value::Array(errors.iter().map(|e| json!([e["exception"].clone(), e["locations"].clone()])).collect()),
                        );
                        m.insert("stderr_tracebacks".into(), summary["parsed"].clone());
                        m.insert("stderr_omitted_causes".into(), summary["omitted"].clone());
                        m.insert("stderr_raw_bytes".into(), summary["raw_bytes"].clone());
                    }
                }
            }
            new_rows.push(row);
        }
        compact["last_feedback"] = Value::Array(new_rows);
        if runtime.as_str() == Some("node") {
            prerequisites.as_object_mut().expect("dict").insert("frontend_preview".into(), s(dj::COMPACT_NODE_PREVIEW_SPEC));
        }
        compact["prerequisites"] = prerequisites;
        if !binding.is_null() {
            compact["sqlite_migration"]["host_contract"] = s(dj::COMPACT_SQLITE_MIGRATION_SPEC);
            let rows = compact["last_feedback"].as_array().cloned().unwrap_or_default();
            let rows: Vec<Value> = rows
                .into_iter()
                .map(|mut row| {
                    let proof = get(&row, "migration_proof").clone();
                    let keys = ["input_ref", "sql_sha256_ref", "runner_sha256", "candidate", "tables_ref", "append_columns"];
                    let shaped = py::plain_dict(&proof).is_some_and(|m| m.len() == keys.len() && keys.iter().all(|k| m.contains_key(*k)));
                    if row_is(&row, "profile", CheckProfile::SqliteMigrate.as_str())
                        && shaped
                        && row_is(&proof, "input_ref", "sqlite_migration.selected_data")
                        && row_is(&proof, "tables_ref", "sqlite_migration.selected_data.current.tables")
                    {
                        // This view only follows compact_migration_feedback's
                        // successful source/input/output validation. Full proof
                        // hashes remain in untouched host feedback/history and
                        // govern promotion. The actor needs the actual schema
                        // outcome, not repeated cryptographic receipt fields.
                        let digest = py::sha256_hex(py::canonical(&proof).unwrap_or_default().as_bytes());
                        row["migration_proof"] = dict(vec![
                            ("host_checked_proof_sha256", s(&digest)),
                            ("candidate_user_version", proof["candidate"]["user_version"].clone()),
                            ("tables_ref", proof["tables_ref"].clone()),
                            ("append_columns", proof["append_columns"].clone()),
                        ]);
                    }
                    row
                })
                .collect();
            compact["last_feedback"] = Value::Array(rows);
        }
        let all_known = feedback_rows.iter().all(|item| {
            py::has(item, "profile")
                || get(item, "reason").as_str().is_some_and(|r| ["invalid_plan", "source_change_required", "unfinished_verification_no_progress"].contains(&r))
        });
        if !readonly && failed && !concern && all_known {
            // This generic repair directive repeats rules already in
            // the concise system contract. Special edit/source/review
            // diagnoses keep their full specific current_task unchanged.
            let mut task = "Repair last_feedback failures with source changes; compare fixtures to request. Preserve correct behavior/tests/unrelated files.";
            if feedback_rows.iter().any(|item| row_is(item, "reason", "invalid_plan")) {
                task = "Repair failed checks and plan_error; preserve behavior/tests/unrelated files.";
            }
            if feedback_rows.iter().any(|item| row_is(item, "reason", "source_change_required")) {
                // An unchanged repair has no edit-location advice to retain.
                // Keep its failure and every check in feedback; reduce only
                // repeated prose, never sources, diagnostics or the guard.
                task = "Checks remain failed; submit an actual source repair addressing observed errors and any plan_error. Compare fixtures to request; preserve correct behavior, meaningful tests and unrelated files.";
            }
            if feedback_rows.iter().any(|item| row_is(item, "reason", "unfinished_verification_no_progress")) {
                task = "Checks already passed: finish:false changes source or adds new checks; finish:true requests fresh checks/review. Complete requested behavior/tests.";
            }
            compact["current_task"] = s(task);
        }
        if !readonly && concern && !failed && !feedback_rows.is_empty() && feedback_rows.iter().all(|item| py::has(item, "profile")) {
            // Preserve the source-bound critic and real passed checks. Only
            // repeated protocol prose becomes concise; disagreement still
            // requires the existing bounded independent reconsideration.
            compact["current_task"] = s(if review_repair_required {
                "Reconsideration unresolved. Repair concrete defects with changed source; preserve correct behavior/tests."
            } else {
                "Checks passed. Trace possibly mistaken static concern against source/request; finish:false changes source; finish:true explains disagreement."
            });
        }
        let messages = json!([
            {"role": "system", "content": format!("{}{}", dj::COMPACT_NON_RUST_INSTRUCTION, dc::CONTEXT_FRAME_INSTRUCTION)},
            {"role": "user", "content": dc::framed_context(&compact, &cfg.ws)?},
        ]);
        // Count the decoded content sent to the model, including an explicit
        // role/template allowance. Outer HTTP JSON escape bytes are transport,
        // not prompt text. This is not a tokenizer or a token-fit claim.
        if dc::context_size(&messages)? <= cfg.context_bytes {
            job.with_state(|st| st.host_context_prerequisites = Some(actual_prerequisites));
            return Ok(messages);
        }
    }
    Err(JobError::value("project_context_too_large"))
}
