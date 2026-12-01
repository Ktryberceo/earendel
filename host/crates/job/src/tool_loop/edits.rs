use super::*;

impl Job {
    /// What a writer's refusal code means and what to do next, in plain words (audit 2026-11-29: the
    /// model read `restricted_file` alone and tried other names for several slow turns). None for a
    /// code that needs no sentence.
    pub fn write_refusal_detail(&self, reason: &str, open: bool) -> Option<String> {
        let cfg = self.cfg();
        Some(match reason {
            // At the open level only the tool folders are refused (paths::open_parts): the sentence
            // says that and where the file goes (live test 2026-11-30: it named .env, written freely there).
            "restricted_file" if open => {
                let make = if self.a().shell { ", or make it in build/ with run_command" } else { "" };
                format!("write_file never writes in build/, node_modules/, target/, __pycache__/ or .earendel/ (the commands', the tools' and the host's folders): put the file elsewhere in the project, test data in tests/data/ or samples/{make}.")
            }
            "restricted_file" => {
                let build = if self.a().shell {
                    "a file under build/ (test data, scratch output) is made with run_command, for example mkdir -p build/data && printf 'a,b\\n' > build/data/sample.csv"
                } else {
                    "files under build/ are written by your program when it runs"
                };
                format!("write_file does not write there: build/, secret-looking names (.env, .env.local, keys, credentials.json, secrets.sh, credentials.php, .npmrc), other hidden names, node_modules, target, __pycache__ and .earendel are kept for commands and for the host. Project dotfiles such as .gitignore, .editorconfig, .eslintrc*, .github/ and .env.example are written like any source. Keep sources elsewhere in the project; {build}.")
            }
            "unsafe_path" => "Give a path relative to the project folder, such as src/main.py: no leading /, no .., no ':'.".to_string(),
            // One message carries at most this much; where the project holds larger files (past the
            // strict level, up to the sandbox's TOLERANT_MAX_FILE_BYTES) the rest goes in with apply_edit.
            "file_too_large" => format!(
                "One write carries at most {} KiB: split the file into smaller files, or write its first part and add the rest with apply_edit (past the strict level a file may grow to {} MiB).",
                cfg.ws.max_file_bytes / 1024,
                earendel_sandbox::terminal::TOLERANT_MAX_FILE_BYTES >> 20
            ),
            // Only the strict level the person chose bounds what a project holds (audit 2026-11-29).
            "source_limit" => format!(
                "At the strict terminal level a project holds at most {} files and {} KiB of sources, and this write would pass it: put generated data under build/ (it is not a source) or write fewer, larger files.",
                cfg.ws.max_files,
                cfg.ws.max_source_bytes / 1024
            ),
            "edit_version_mismatch" => "The file changed since this edit was prepared: read it again, then send the edit on its current text.".to_string(),
            "edit_file_missing" => "That file does not exist yet: create it with write_file.".to_string(),
            "project_path_alias" | "project_path_conflict" => {
                "Another file or folder already has this name in different capitals, or a file stands where this path needs a folder: use the path exactly as list_files shows it.".to_string()
            }
            "workspace_busy" => "A command is still using the project: wait for it (command_status) or stop it, then try again.".to_string(),
            "source_preservation_required" => SOURCE_READONLY_REFUSAL.to_string(),
            _ => return None,
        })
    }

    pub fn write(&self, h: &Host<'_>, plan: &Value) -> JR<Option<Value>> {
        self.write_plan(h, plan, false)
    }

    /// `host_built`: the host made the plan's content itself (notebook_edit), so one message's
    /// bounds do not apply to it ([`dj::apply_host_built_changes`]).
    pub(super) fn write_plan(&self, h: &Host<'_>, plan: &Value, host_built: bool) -> JR<Option<Value>> {
        let support = self.with_state(|st| st.support.clone());
        let cfg = self.cfg();
        let readonly = self.with_state(|st| st.source_readonly);
        let apply = Apply { support: &support, require_source_change: false, migration_allowed: false, source_readonly: readonly, tool_loop: true };
        let applied = if host_built { dj::apply_host_built_changes(h.workspace, plan, &apply, &cfg) } else { dj::apply_plan_changes(h.workspace, plan, &apply, &cfg) };
        match applied {
            Ok(()) => {}
            Err(error) if error.is("OSError") || error.is("ValueError") => {
                let mut failure = Value::from_iter([("ok", json!(false)), ("reason", s(error.message()))]);
                if let Some(detail) = error.attr("plan_error") {
                    failure["detail"] = detail.clone();
                    // A content over the size of one file is caught by the plan's own limits.
                    if get(detail, "reason").as_str() == Some("limit_exceeded") && py::str_of(get(detail, "field")).ends_with(".content") {
                        if let Some(hint) = self.write_refusal_detail("file_too_large", h.workspace.terminal() == "open") {
                            failure["hint"] = s(&hint);
                        }
                    }
                } else if let Some(detail) = self.write_refusal_detail(error.message(), h.workspace.terminal() == "open") {
                    failure["detail"] = s(&detail);
                }
                return Ok(Some(failure));
            }
            Err(error) => return Err(error),
        }
        self.current_review(h)?; // a changed source invalidates any earlier review
        Ok(None)
    }
}
