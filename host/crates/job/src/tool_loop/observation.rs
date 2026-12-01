use super::*;

impl Job {
    /// A job with a page to open: the request is a frontend, the acceptance contract expects a page,
    /// or the project had an HTML page of its own when the job started (revisione 2026-11-29: a Python
    /// tool that writes report.html beside it could not look at it). Decided from the job's start
    /// (`start_files`), never from the files of the moment: the tool table sits at the head of the
    /// prompt, and a tool that joined it partway through would make the engine read the whole
    /// conversation again (review of 5b919a98: 100K tokens are about 5 minutes on Heavy). A page
    /// written during the job is offered from the next request on.
    pub fn web_job(&self, h: &Host<'_>) -> bool {
        h.workspace.has("check_web")
            && (self.inputs.static_format() == Some("html")
                || self.inputs.field(Field::Role).as_str() == Some("frontend")
                || self.with_state(|st| st.tl.start_files.iter().any(|p| {
                    let p = p.to_ascii_lowercase();
                    p.ends_with(".html") || p.ends_with(".htm")
                })))
    }

    /// The names of the tools offered this turn, for a refusal that lists what can be called.
    pub fn offered_tool_names(&self, h: &Host<'_>) -> Value {
        Value::Array(py::list(&offered_tools(self, h)).iter().map(|tool| tool["function"]["name"].clone()).collect())
    }

    /// `check_web`: the host serves the project's page and drives it in its browser; Arc reads what
    /// a person would have seen (text, controls, console errors, missing files).
    pub async fn check_web(&self, h: &Host<'_>, steps: &Value, path: &Value) -> JR<Value> {
        if !self.web_job(h) {
            return Ok(Reason::NotAWebPage.with_detail("check_web is offered when the request is a page or the project had an HTML page when the job started, and this job had neither: run the program with run_command or its checks with run_check. A page written in this job can be opened with check_web from the next request on."));
        }
        // A model may send the list as JSON text.
        let steps = match steps.as_str() {
            Some(t) => serde_json::from_str::<Value>(t).unwrap_or(Value::Null),
            None => steps.clone(),
        };
        let path = if path.as_str() == Some("") {
            let request = self.inputs.field(Field::Request);
            let Some(path) = crate::static_delivery::entry("html", &crate::developer_checker::source_paths(h.workspace), request.as_str().unwrap_or("")) else {
                return Ok(json!({"ok":false,"reason":Reason::AmbiguousStaticFile.as_str()}));
            };
            s(&path)
        } else {
            s(&py::str_of(path))
        };
        let started = monotonic();
        let print = crate::static_delivery::print_requested(self.inputs.request().unwrap_or(""));
        let mut result = h.workspace.check_web(path.clone(), steps, h.cancel.as_value(), print).await?;
        if h.workspace.terminal() == "open" && result["reason"] == "not_a_leased_port" {
            result["reason"] = json!("project_page_required");
            result["detail"] = json!("Give check_web the project-relative HTML path. To test a running service, use run_command with curl at the address it prints.");
        }
        self.spent("web", started);
        self.history_push(Value::from_iter([
            ("phase", s("web")),
            ("ok", get(&result, "ok").clone()),
            ("reason", get(&result, "reason").clone()),
            ("console", json!(py::list(get(&result, "console")).len())),
        ]));
        let mut feedback = Value::from_iter([("ok", json!(py::truthy(get(&result, "ok"))))]);
        feedback["path"] = path;
        feedback["observations"] = json!(crate::static_delivery::page_facts(&result));
        for key in ["reason", "detail", "status", "title", "controls", "console", "missing", "blocked", "screenshot"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false)) || v.as_array().is_some_and(Vec::is_empty)) {
                feedback[key] = v.clone();
            }
        }
        let failed: Vec<Value> = py::list(get(&result, "steps")).iter().filter(|r| !py::truthy(get(r, "ok"))).cloned().collect();
        if !failed.is_empty() {
            feedback["failed_step"] = failed[0].clone();
        }
        feedback["steps_done"] = json!(py::list(get(&result, "steps")).iter().filter(|r| py::truthy(get(r, "ok"))).count());
        feedback["text"] = s(text::head(&py::str_or_empty(get(&result, "text")), 1500));
        // What the page draws, in words: with one model loaded there is no vision model to look at
        // the screenshot (collaudo-unica 2026-11-25: a quarter of the pitch, unnoticed).
        let seen = get(&result, "seen");
        if seen.as_array().is_some_and(|rows| !rows.is_empty()) {
            feedback["drawing"] = seen.clone();
        }
        // What each step did, as the page showed it: one call tells the model what the page answers to
        // each action (collaudo-app, build 20: six check_web calls typing different values, after the
        // first had passed, because only the final page came back).
        let done = py::list(get(&result, "steps"));
        if !done.is_empty() {
            feedback["page_before"] = s(text::head(&py::str_or_empty(get(&result, "text_before")), 300));
            let after: Vec<Value> = done.iter().map(|r| json!({
                "step": get(r, "step"), "action": get(r, "action"), "target": get(r, "target"), "text": get(r, "text"),
                "ok": get(r, "ok"), "page_after": text::head(&py::str_or_empty(get(r, "page_text")), 300)})).collect();
            feedback["after_each_step"] = Value::Array(after);
            // What changed on its own and what did not: the numbers on the page before and after each
            // step (football on build 23: a score rising with no input, a frozen timer).
            let mut before = py::str_or_empty(get(&result, "text_before"));
            let mut changes = Vec::new();
            for r in done.iter() {
                let after = py::str_or_empty(get(r, "page_text"));
                let line = number_changes(&before, &after);
                if let Some(line) = line.filter(|_| py::truthy(get(r, "ok"))) {
                    let action = py::str_or_empty(get(r, "action"));
                    let how = if action == "wait" { format!("in {} s without input", get(r, "seconds").as_f64().unwrap_or(1.0)) } else { format!("after {action}") };
                    changes.push(json!(format!("step {}: {line} {how}", py::str_of(get(r, "step")))));
                }
                before = after;
            }
            if !changes.is_empty() {
                feedback["changes"] = Value::Array(changes);
            }
        }
        if get(&result, "reason").as_str() == Some("invalid_steps") {
            feedback["accepted"] = s(WEB_STEPS_HELP);
        }
        Ok(feedback)
    }

    pub async fn observe_app(&self, h: &Host<'_>, seconds: &Value, keys: &Value, screen: &Value, screen_after: &Value, turn: i64) -> JR<Value> {
        if !py::truthy(self.inputs.field(Field::NeedsLaunch)) || !h.workspace.has("observe_app") {
            if h.workspace.terminal() == "open" && self.inputs.field(Field::WindowApp) == &json!(true) {
                return Ok(Reason::ObservationUnavailable.with_detail("observe_app uses the host’s Rust window module. Use the project’s own launch command and report what you observed."));
            }
            return Ok(Reason::NotAWindowApp.with_detail("observe_app opens an app with a window, and this job delivers none: run the program with run_command or its checks with run_check."));
        }
        let raw = py::str_of(seconds);
        let seconds = if text::strip(&raw).is_empty() {
            py::float(6.0)
        } else {
            match parse_float(&raw) {
                Some(x) => py::float(x),
                None => return Ok(Reason::InvalidSeconds.with_detail("seconds is a number, such as \"6\".")),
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
        self.history_push(Value::from_iter([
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
        let mut feedback = Value::from_iter([("ok", json!(py::truthy(get(&result, "ok")))), ("frames_recorded", json!(frames.len()))]);
        if py::truthy(&written) {
            feedback["working_directory_writes"] = written.clone();
            feedback["detail"] = s(dt::WORKING_DIRECTORY_NOTE);
        }
        for key in ["reason", "exit_code", "timed_out"] {
            let v = get(&result, key);
            if !(v.is_null() || py::eq(v, &json!(false))) {
                feedback[key] = v.clone();
            }
        }
        let noise = ["Connection invalid", "NSXPCSharedListener", "hiservices-xpcservice", "sandbox_extension_issue"];
        let stderr_text = py::str_or_empty(get(&result, "stderr"));
        let stderr: Vec<&str> = py::splitlines(&stderr_text).into_iter().filter(|line| !noise.iter().any(|w| line.contains(w))).collect();
        let stderr = stderr.join("\n");
        if let Some(rebuilt) = &rebuilt {
            feedback["rebuilt_first"] = s(rebuilt);
        }
        feedback["timeline"] = Value::Array(dt::frame_timeline(&frames, 8)?);
        let sizes: Vec<(Value, Value)> = frames
            .iter()
            .filter(|f| py::is_dict(f) && (get(f, "width").is_number() || get(f, "width").is_boolean()))
            .map(|f| (get(f, "width").clone(), get(f, "height").clone()))
            .collect();
        if let Some((width, height)) = sizes.last() {
            feedback["window"] = Value::from_iter([("width", dt::py_round(width)?), ("height", dt::py_round(height)?)]);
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
                    let items = crate::pyshared::pyv::iter(pair).map_err(JobError::from)?;
                    if items.len() != 2 {
                        let n = items.len();
                        return Err(JobError::value(if n > 2 { "too many values to unpack (expected 2)".to_string() } else { format!("not enough values to unpack (expected 2, got {n})") }));
                    }
                    colors.push(format!("{} {}%", py::fstr(&items[0]), dt::format_g(&items[1])?));
                }
                shown_captures.push(Value::from_iter([
                    ("t", py::float(dt::round1(t))),
                    ("size", Value::String(format!("{}x{}", py::fstr(get(c, "width")), py::fstr(get(c, "height"))))),
                    ("colors", s(&colors.join(", "))),
                ]));
            }
            feedback["screen_captures"] = Value::Array(shown_captures);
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
            feedback["known_input"] = Value::String(format!("The host covered the display with {} (equal vertical stripes). The menu bar, the Dock when shown and the app's own window stay above the stripes, and a capture of the screen includes them: {received}Compare the window's answers in the timeline with this, value by value. If they do not match what the request asks the app to report about this screen, the app is wrong: find the cause and fix it before finish.", phases.join("; ")));
        }
        if !text::strip(&stderr).is_empty() {
            feedback["stderr"] = s(&tail(&dt::failure_focus(&stderr), 1500));
        }
        Ok(feedback)
    }
}
