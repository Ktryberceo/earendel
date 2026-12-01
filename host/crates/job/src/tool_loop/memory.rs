use super::*;

impl Job {
    /// A continued turn reads the project's ARC.md, then the host records the person's reply in
    /// it, whatever this job's outcome. A new project never sees a note left in the same folder.
    pub fn load_memory(&self, h: &Host<'_>) -> JR<()> {
        if !h.workspace.has("read_memory") || !py::truthy(self.inputs.field(Field::Continues)) {
            return Ok(());
        }
        let memory = h.workspace.read_memory()?;
        self.tl(|t| t.memory_text = memory.clone());
        let request = self.inputs.optional(Field::Request).cloned().unwrap_or_else(|| s(""));
        let reply = earendel_core::developer_memory::follow_up(&request).map_err(JobError::value)?;
        if let Some(reply) = reply {
            let written = earendel_core::developer_memory::with_correction(&memory, &s(&reply), &today())
                .map_err(JobError::value)
                .and_then(|text_value| h.workspace.write_memory(&text_value));
            match written {
                Ok(()) => self.history_push(json!({"phase": "memory", "ok": true, "wrote": "correction"})),
                Err(error) if error.is("OSError") || error.is("ValueError") => {
                    self.history_push(Value::from_iter([("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]))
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
    /// The one file the person is told to open: the page of a page delivery, else the file a previous
    /// delivery of this project named (its ARC.md). None for a program run from the Terminal.
    pub fn delivered_entry(&self, h: &Host<'_>) -> Option<String> {
        let paths = crate::developer_checker::source_paths(h.workspace);
        if let Some(format) = self.inputs.static_format() {
            let request = self.inputs.field(Field::Request);
            if let Some(page) = crate::static_delivery::entry(format, &paths, request.as_str().unwrap_or("")) {
                return Some(page);
            }
        }
        let memory = h.workspace.read_memory().ok()?;
        let open = earendel_core::developer_memory::parse(&memory).ok()?.get("open").and_then(Value::as_str).map(str::to_string)?;
        paths.iter().any(|p| *p == open).then_some(open)
    }

    /// A second implementation of the same request in another technology (collaudo-app, build 23: the
    /// football job delivered index.html and a tkinter main.py, and the follow-up changed the one the
    /// person does not open): a new program source beside the delivered page is refused once in favour
    /// of the page; written again, it stays, with a note in the delivery.
    pub(super) fn second_implementation(&self, h: &Host<'_>, name: &str, arguments: &Value, turn: i64) -> Option<Value> {
        if name != "write_file" {
            return None;
        }
        let path = py::str_or_empty(get(arguments, "path"));
        const OTHER: [&str; 9] = [".py", ".rs", ".swift", ".java", ".go", ".rb", ".c", ".cpp", ".kt"];
        let lower = path.to_lowercase();
        if path.contains('/') || !OTHER.iter().any(|x| lower.ends_with(x)) || h.workspace.read_file(&s(&path)).is_ok() {
            return None;
        }
        let entry = self.delivered_entry(h).filter(|e| e.to_lowercase().ends_with(".html") || e.to_lowercase().ends_with(".htm"))?;
        if self.with_state(|st| st.tl.second_refused.contains(&path)) {
            self.delivery_note(trf!("il progetto contiene anche {}, un\u{2019}altra versione: quella da aprire è {}", path, entry));
            return None;
        }
        self.tl(|t| {
            t.second_refused.insert(path.clone());
        });
        self.history_push(json!({"step": turn, "phase": "second_implementation", "path": path, "entry": entry}));
        Some(Value::from_iter([
            ("ok", json!(false)),
            ("reason", Reason::SecondImplementation.value()),
            ("detail", Value::String(format!("The person opens {entry}: the request is delivered there, as one page. Do not write a second version of it in another language; make the change in {entry} (apply_edit). If this file is really a separate part the request asks for, call write_file again."))),
        ]))
    }

    pub fn save_memory(&self, h: &Host<'_>, turn: i64) -> JR<()> {
        if !h.workspace.has("write_memory") {
            return Ok(());
        }
        let outcome = (|| -> JR<()> {
            let previous = if py::truthy(self.inputs.field(Field::Continues)) {
                Value::Object(earendel_core::developer_memory::parse(&h.workspace.read_memory()?).map_err(JobError::value)?)
            } else {
                json!({})
            };
            let open = self.delivered_entry(h).map(|p| s(&p)).unwrap_or(Value::Null);
            let (note, summary, run, output, review) = self.with_state(|st| {
                let run = st.tl.input_run.as_ref().map(|r| s(&dt::shown(py::list(get(r, "argv"))))).unwrap_or(Value::Null);
                (st.tl.memory_note.clone(), st.tl.finish_summary.clone(), run, st.tl.input_output.clone(), get(&st.review_report, "summary").clone())
            });
            let mut fields = Map::new();
            for (key, value) in [("open", open), ("note", note), ("summary", summary), ("run", run), ("output", output), ("review", review)] {
                let value = if py::truthy(&value) { value } else { get(&previous, key).clone() };
                fields.insert(key.into(), value);
            }
            let corrections = if py::has(&previous, "corrections") { py::list(&previous["corrections"]).to_vec() } else { Vec::new() };
            let rendered = earendel_core::developer_memory::render(&Value::Object(fields), &corrections).map_err(JobError::value)?;
            h.workspace.write_memory(&rendered)?;
            self.history_push(json!({"step": turn, "phase": "memory", "ok": true, "wrote": "delivery"}));
            Ok(())
        })();
        match outcome {
            Ok(()) => Ok(()),
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                self.history_push(Value::from_iter([("step", json!(turn)), ("phase", s("memory")), ("ok", json!(false)), ("reason", s(error.message()))]));
                Ok(())
            }
            Err(error) => Err(error),
        }
    }

    /// The person's language and formats, derived by the host from the request and kept per
    /// account.
    pub fn load_preferences(&self) -> JR<()> {
        let path = self.with_state(|st| st.tl.preferences_path.clone());
        if !py::truthy(&path) {
            return Ok(());
        }
        let path = py::str_of(&path);
        let stored = crate::jobs_bridge::read_preferences(&path);
        let request = self.inputs.optional(Field::Request).cloned().unwrap_or_else(|| s(""));
        let language = crate::developer_brief::request_language(&request).map(s).unwrap_or(Value::Null);
        let preferences = earendel_core::developer_memory::derive_preferences(&language, &stored);
        self.tl(|t| t.preferences = preferences.clone());
        if py::truthy(&preferences) && !py::eq(&preferences, &stored) {
            if let Err(error) = crate::jobs_bridge::write_preferences(&path, &preferences) {
                if error.is("OSError") || error.is("ValueError") {
                    self.history_push(Value::from_iter([("phase", s("preferences")), ("ok", json!(false)), ("reason", s(error.message()))]));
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
        let name = match self.inputs.runtime() {
            Some(Runtime::Python) => "leggi_dati.py",
            Some(Runtime::Node) => "leggi_dati.js",
            _ => return Ok(()),
        };
        let request = self.inputs.optional(Field::Request).map(py::str_of).unwrap_or_default();
        if self.with_state(|st| st.tl.inputs.is_empty()) && !dt::file_words(&request) {
            return Ok(());
        }
        let rows = h.workspace.list_files()?;
        // Even a file with the helper's name can be the person's existing source.
        if !py::list(&rows).is_empty() {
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
}
