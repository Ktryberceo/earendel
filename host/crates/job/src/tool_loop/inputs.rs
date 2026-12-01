use super::*;

impl Job {
    pub(super) fn root_prefix(&self, h: &Host<'_>) -> JR<String> {
        Ok(format!("{}/", text::rstrip_chars(&h.workspace.root()?.unwrap_or_default(), "/")))
    }

    // The person's files (M1.13) -------------------------------------------

    /// Copy the files attached to the request into build/in/ before the job runs.
    ///
    /// files: [(name, bytes or None when unreadable or past the count)]. Names are made safe, a link
    /// a program left in build/ is removed and never followed (Workspace.write_output /
    /// remove_output), files over the size limit or past the count limit are named in the opening
    /// but not copied.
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
        for (index, entry) in entries.into_iter().enumerate() {
            let (name, data) = match py::items(&entry) {
                Some(pair) if pair.len() == 2 => (pair[0].clone(), pair[1].clone()),
                _ => return Err(JobError::value("not enough values to unpack (expected 2)")),
            };
            let safe = dj::safe_name(&name, &taken);
            taken.push(safe.clone());
            let path = format!("{}/{}", a.input_dir, safe);
            if index >= a.max_input_files {
                // Named, never copied (audit 2026-11-29: the files past the count were named nowhere).
                // A .zip up to max_input_bytes is copied into build/in/ like any file.
                let reason = format!("more than {} files in one request; ask the person to put them in one .zip archive of at most {} MB and attach it",
                    a.max_input_files, a.max_input_bytes / (1024 * 1024));
                inputs.push(json!({"name": safe, "path": path, "bytes": 0, "skipped": reason}));
                continue;
            }
            let bytes = py::bytes_of(&data);
            let size = if data.is_null() { 0 } else { bytes.as_ref().map(|b| b.len()).unwrap_or_else(|| py::str_of(&data).chars().count()) };
            let mut item = json!({"name": safe, "path": path, "bytes": size});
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
                item["media"] = s(kind.name());
                item["reference"] = json!(true);
            }
            if data.is_null() || size > limit {
                let reason = if data.is_null() { "unreadable".to_string() } else { format!("larger than {} KB", limit / 1024) };
                item["skipped"] = s(&reason);
            } else if size > a.max_input_bytes {
                // Too large for build/in/ (the workspace's 1 MiB output limit): read_file only.
                item["data"] = data.clone();
                item["memory_only"] = json!(true);
                let raw = bytes.as_deref().unwrap_or_default();
                if let Some(doc) = describe_document(&mut item, document, raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(text::sha256_hex(raw), doc);
                }
            } else {
                let written = if ready { h.workspace.write_output(&path, &data) } else { Err(JobError::value("unsafe_path")) };
                match written {
                    Ok(()) => {}
                    Err(e) if e.is("OSError") || e.is("ValueError") => {
                        item["skipped"] = s("copy failed");
                        inputs.push(item);
                        continue;
                    }
                    Err(e) => return Err(e),
                }
                item["data"] = data.clone();
                let raw = bytes.unwrap_or_default();
                let decoded = earendel_documents::attachment_text(&safe, &raw).map(Value::String).unwrap_or(Value::Null);
                item["text"] = decoded;
                if let Some(doc) = describe_document(&mut item, document, &raw, a.input_preview_lines, a.input_preview_chars) {
                    documents.insert(text::sha256_hex(&raw), doc);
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
        self.with_state(|st| {
            st.tl.inputs = inputs;
            st.tl.documents = documents;
            st.history.push(Value::from_iter([("phase", s("inputs")), ("files", Value::Array(listed))]));
            Ok(())
        })
    }

    /// A follow-up without new attachments keeps the person's earlier files from build/in/
    /// (regular files only, never through a link, same limits as add_inputs).
    pub fn reuse_inputs(&self, h: &Host<'_>) -> JR<()> {
        let has_inputs = !self.with_state(|st| st.tl.inputs.is_empty());
        if has_inputs || !py::truthy(self.inputs.field(Field::Continues)) {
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
        // Every file is handed on: add_inputs names the ones past the count instead of losing them.
        for entry in entries {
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
        self.with_state(|st| st.tl.inputs.iter().filter(|item| py::has(item, "data") && !py::truthy(get(item, "memory_only"))).cloned().collect())
    }

    /// Every attached file read_file can return, copied or kept in memory.
    pub(super) fn readable_inputs(&self) -> Vec<Value> {
        self.with_state(|st| st.tl.inputs.iter().filter(|item| py::has(item, "data")).cloned().collect())
    }

    /// The copied files a program is expected to take as input: not reference documents.
    pub(super) fn data_inputs(&self) -> Vec<Value> {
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
    pub(super) async fn read_input(&self, path: &str, page: &Value) -> Option<Value> {
        let item = self.readable_inputs().into_iter().find(|item| py::str_of(get(item, "path")) == path)?;
        let bytes = py::bytes_of(get(&item, "data")).unwrap_or_default();
        let sha = text::sha256_hex(&bytes);
        let Some(kind) = earendel_documents::Kind::of(path) else {
            if earendel_media::is_image(path) {
                let read = tokio::task::spawn_blocking(move || earendel_media::ocr_image_bytes(&bytes)).await;
                return Some(match read {
                    Ok(Ok(text)) if !text.trim().is_empty() => {
                        let limit = self.tcfg().read_limit_bytes;
                        json!({"ok": true, "path": path, "sha256": sha, "source": "image OCR",
                               "content": dt::excerpt(&text, limit), "truncated": text.len() > limit})
                    }
                    Ok(Ok(_)) => json!({"ok": false, "path": path, "reason": Reason::NoImageText.as_str(), "detail": "OCR found no readable text in this image."}),
                    _ => json!({"ok": false, "path": path, "reason": Reason::ImageUnreadable.as_str(), "detail": "The image could not be read by OCR."}),
                });
            }
            let Some(t) = get(&item, "text").as_str() else {
                return Some(json!({"ok": false, "path": path, "reason": Reason::BinaryFile.as_str(), "detail": "read_file returns text; this attached file is binary."}));
            };
            let limit = self.tcfg().read_limit_bytes;
            let mut out = Value::from_iter([("ok", json!(true)), ("path", s(path)), ("sha256", s(&sha)), ("content", s(&dt::excerpt(t, limit)))]);
            if t.len() > limit {
                out["truncated"] = json!(true);
            }
            return Some(out);
        };
        let start = if page.is_null() { Some(1) } else { text::strip(&py::str_of(page)).parse::<usize>().ok() };
        let Some(start) = start else {
            return Some(json!({"ok": false, "path": path, "reason": Reason::InvalidPage.as_str(), "detail": "page is a page number, such as \"2\"."}));
        };
        let cached = self.with_state(|st| st.tl.documents.get(&sha).cloned());
        let doc = match cached.map(Ok).unwrap_or_else(|| earendel_documents::extract(kind, &bytes)) {
            Ok(doc) => doc,
            Err(reason) => return Some(Value::from_iter([("ok", json!(false)), ("path", s(path)), ("reason", Reason::DocumentUnreadable.value()), ("detail", s(earendel_documents::error_detail(&reason)))])),
        };
        self.tl(|t| {
            t.documents.insert(sha.clone(), doc.clone());
        });
        Some(document_reply(path, &sha, &doc, start, self.with_state(|st| st.tl.cfg.num_ctx_for(&py::str_of(&st.model)))))
    }

    pub fn person_files_block(&self) -> String {
        let previews: HashMap<String, String> = self.input_previews().into_iter().collect();
        let mut rows = Vec::new();
        let inputs = self.with_state(|st| st.tl.inputs.clone());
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
                    format!("{head}. {}", earendel_documents::error_detail(reason))
                } else if !py::truthy(get(&item, "has_text")) {
                    format!("{head}, no text found (scanned images?)")
                } else if py::truthy(get(&item, "reference")) {
                    format!("{head}, a document to read with read_file (by page), not the program's input.{kept} Page 1 begins:\n{preview}")
                } else {
                    format!("{head}; read_file shows it as text, one sheet per page. The first sheet begins:\n{preview}")
                });
            } else if earendel_media::is_image(&path) {
                rows.push(format!("- {} ({} bytes): binary image; read_file returns its text using OCR.", path, py::fstr(get(&item, "bytes"))));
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
        let memory = self.with_state(|st| st.tl.memory_text.clone());
        if !py::truthy(self.inputs.field(Field::Continues)) || self.copied_inputs().is_empty() || !py::truthy(&memory) {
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
        // A preview of the person's program on their file, bounded like the one after an edit.
        let timeout = py_min(json!(PREVIEW_S), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, Value::Null).await?;
        let printed = py::str_or_empty(get(&result, "stdout"));
        let ok = py::truthy(get(&result, "ok")) && !text::strip(&printed).is_empty();
        self.history_push(Value::from_iter([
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
        let previous = self.with_state(|st| st.tl.previous_output.clone());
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
        Some(Value::from_iter([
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
        let source = self.with_state(|st| st.tl.input_run.clone().or_else(|| st.tl.program_run.clone()));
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
        let timeout = py_min(json!(PREVIEW_S), py::float(self.remaining(h)?));
        let result = self.run_argv(h, &argv, timeout, stdin_bytes).await?;
        if h.cancel.is_set() || py::truthy(get(&result, "cancelled")) {
            return Err(JobError::cancelled());
        }
        self.note_input_run(h, &argv, &stdin)?;
        let root = format!("{}/", text::rstrip_chars(&if h.workspace.has("root") { h.workspace.root()?.unwrap_or_default() } else { String::new() }, "/"));
        let mut shown = Value::from_iter([
            ("command", s(&dt::shown(&argv))),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if py::truthy(get(&result, "stdout")) {
            shown["stdout"] = s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1536));
        }
        if py::truthy(get(&result, "stderr")) {
            shown["stderr"] = s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1200));
        }
        if py::truthy(get(&result, "timed_out")) {
            // The host's own preview, bounded so a slow program is not run to its end after every edit
            // (it is no limit on the model's commands, which have none: audit 2026-11-29).
            shown["note"] = Value::String(format!(
                "This is the host's own preview after your edit, stopped at its {PREVIEW_S} s; it is not a limit of your program. To see the program run to its end, run it with run_command."
            ));
        }
        if py::truthy(get(&result, "ok")) {
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                if py::plain_dict(&change).is_some_and(|m| m.values().any(py::truthy)) {
                    shown["compared_to_before"] = change;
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
        // A cargo package with crates: rustc alone does not see them, and every write came back
        // with «cannot find crate» (live 2026-11-27: the same right file written six times, 5 min).
        // Its errors come from cargo build, which the model runs.
        if language == "rust" && h.workspace.read_file(&s("Cargo.toml")).ok().is_some_and(|text| earendel_sandbox::runs::declares_dependencies(&py::str_or_empty(&text))) {
            return Ok(None);
        }
        let over = self.with_state(|st| st.tl.diagnose_over_budget.get(language).copied().unwrap_or(0));
        if over >= wd::OVER_BUDGET_LIMIT {
            return Ok(Some(Value::from_iter([("tool", s(wd::tool(language))), ("skipped", s("over_budget_earlier")), ("budget_seconds", json!(wd::BUDGET_S))])));
        }
        if self.remaining(h)? < 60.0 {
            return Ok(None);
        }
        let started = monotonic();
        let report = h.workspace.run(s(CheckProfile::Diagnose.as_str()), s(path), h.cancel.as_value(), py::float(wd::BUDGET_S)).await?;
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
            self.tl(|t| t.input_run = Some(Value::from_iter([("state", s(&state)), ("argv", Value::Array(argv.to_vec())), ("stdin", stdin_value)])));
        }
        Ok(())
    }

    /// Finish refusal while the current source has not run on the person's file, else None.
    /// Window apps are observed instead (observe_required); they take no command-line input.
    pub fn real_input_gate(&self, h: &Host<'_>) -> JR<Option<Value>> {
        // A datasheet or a manual is read, not run on (no offline parser in the sandbox).
        let copied = self.data_inputs();
        if copied.is_empty() || py::truthy(self.inputs.field(Field::NeedsLaunch)) {
            return Ok(None);
        }
        let run = self.with_state(|st| st.tl.input_run.clone());
        if let Some(run) = run {
            if py::eq(get(&run, "state"), &s(&self.source_state(h)?)) {
                return Ok(None);
            }
        }
        Ok(Some(Value::from_iter([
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
        let run = self.with_state(|st| st.tl.input_run.clone());
        if self.real_input_gate(h)?.is_some() || run.is_none() {
            return Ok(None);
        }
        let run = run.expect("input run");
        self.phase(h, earendel_i18n::tr("Progetto: provo il programma sul file della persona.")).await?;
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
            // No wall clock of its own (founder decision 2026-11-29): the sandbox's idle stop ends a hang.
            Ok(remaining) => self.run_argv(h, &argv, py::float(remaining), stdin.clone()).await,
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
        let mut row = Value::from_iter([
            ("step", json!(turn)),
            ("phase", s("real_input")),
            ("ok", json!(reason.is_none())),
            ("program", argv[0].clone()),
            ("exit_code", get(&result, "exit_code").clone()),
            ("timed_out", json!(py::truthy(get(&result, "timed_out")))),
        ]);
        if let Some(reason) = &reason {
            row["reason"] = reason.clone();
        }
        self.history_push(row);
        let Some(reason) = reason else {
            let first = earendel_core::developer_memory::first_lines(get(&result, "stdout"), 4).map_err(JobError::value)?;
            self.tl(|t| t.input_output = s(&first));
            if let Some(change) = self.output_change(get(&result, "stdout")) {
                let gone = change["gone"].clone();
                let (shown, refusals) = self.with_state(|st| (st.tl.change_shown.clone(), st.tl.change_refusals));
                if py::truthy(&gone) && !py::eq(&gone, &shown) && refusals < 2 {
                    self.tl(|t| {
                        t.change_shown = gone.clone();
                        t.change_refusals = refusals + 1;
                    });
                    let n = |k: &str| json!(py::list(&change[k]).len());
                    self.history_push(Value::from_iter([
                        ("step", json!(turn)),
                        ("phase", s("output_changed")),
                        ("removed", n("removed")),
                        ("added", n("added")),
                        ("gone", n("gone")),
                        ("new", n("new")),
                    ]));
                    let mut refusal = json!({"ok": false, "verified": false, "stage": "output_changed"});
                    for (k, v) in change.as_object().expect("dict") {
                        refusal[k] = v.clone();
                    }
                    refusal["note"] = s(dt::OUTPUT_CHANGED_NOTE);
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
        let mut refusal = Value::from_iter([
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
            refusal["stderr"] = s(&tail(&dt::failure_focus(&without_root(get(&result, "stderr"), &root)), 1500));
        }
        if py::truthy(get(&result, "stdout")) {
            refusal["stdout"] = s(&dt::excerpt(&without_root(get(&result, "stdout"), &root), 1024));
        }
        Ok(Some(refusal))
    }

    // Conversation -------------------------------------------------------
}
