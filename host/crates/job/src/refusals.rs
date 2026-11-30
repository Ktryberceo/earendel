//! The refusals of the job's tools, in one table (docs/refactor/PLAN.md R1).
//!
//! A refused tool call answers `{"ok": false, "reason": <reason>, ...}`; the model reads the reason
//! and must be able to act on it. Each row below says what triggers the refusal, what bounds its
//! repetition (a refusal the model cannot act on must end, collaudo-f72833bb 2026-11-26: twelve
//! `edit_required` in a row), and the way out the result names. [`Reason::as_str`] is the exact
//! string the model has always read: changing one changes what the model sees.
//!
//! In the table: the file tools (`read_file`, `write_file`, `apply_edit`, `notebook_edit`,
//! `delete_file`) and the run tools (`run_check`, `run_command`, `command_status`, `observe_app`,
//! `try_input_variants`) with the per-call guards; the other families of `tool_loop.rs` follow (R1).

use serde_json::Value;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Reason {
    /// `read_file` of an attached binary file. Not bounded: every call answers the same; the detail
    /// says read_file returns text.
    BinaryFile,
    /// `read_file` with a `page` that is not a page number. Not bounded; the detail gives an example.
    InvalidPage,
    /// `read_file` of an attached document the reader could not read; the detail is the reader's error.
    DocumentUnreadable,
    /// A path that is not one of the project's files: `read_file` (neither a project file nor an
    /// attached one), `delete_file`, a command's `input` (which may also be a text file under
    /// build/). Not bounded: the result lists `files`, the way out.
    FileMissing,
    /// `apply_edit` or `notebook_edit` of a file that does not exist; the result lists `files`.
    EditFileMissing,
    /// `write_file` with the file's current content, or `apply_edit` with `old == new`. Not bounded:
    /// nothing changes either way.
    NoChange,
    /// Content holding the history's «[N bytes elided]» marker, which is never file content
    /// (2026-10-20). Not bounded; the detail says to read the file and write the real content.
    PlaceholderContent,
    /// `notebook_edit` of a file that is not `.ipynb`; the detail names apply_edit.
    NotANotebook,
    /// A whole rewrite of an existing file that should be an `apply_edit`
    /// (`tool_loop::EDIT_REQUIRED_LINES` and more). Bounded per file: refused at most
    /// `tool_loop::LONG_REWRITE_REFUSALS` times above `tool_loop::LONG_REWRITE_BYTES`,
    /// `tool_loop::SHORT_REWRITE_REFUSALS` below, then the rewrite is taken.
    EditRequired,
    /// A second implementation of a delivered page in another file. Once per path
    /// (`second_refused`); the next write of that path is taken, with a note in the delivery.
    SecondImplementation,
    /// `delete_file` of a file the delivery's example run needs. Once per file (`kept_examples`);
    /// the second call deletes it.
    FileOfTheShownRun,
    /// `delete_file` of the host's support file. Every time: the file is the host's.
    ReadOnlyHostSupport,
    /// A tool that changes files (or `delegate`) while the request only asks to run and report. Every
    /// call while the request is run-only; the detail is `developer_tools::RUN_ONLY_REFUSAL`.
    RunOnly,
    /// A call identical to an earlier one with no file changed since. Every repeat until a file
    /// changes; the result carries the earlier output (`earlier`) and says to change the code or do
    /// something different.
    RepeatedCall,
    /// A run tool while a background command runs: only `run_command` may run beside it. Until the
    /// command ends; the detail names `command_status` and its `stop`.
    BackgroundRunning,
    /// `on` other than `current` or `previous`; the result lists `allowed`.
    InvalidOn,
    /// A `run_check` profile that is neither in `developer_tools::TOOL_PROFILES` nor a step of the
    /// imported project's recipe; the result lists `allowed`.
    UnsupportedProfile,
    /// `on=previous` for a build, or for a run of build/app (built from the current files).
    PreviousOnlyForTestsAndCommands,
    /// A tool the job does not offer; the result lists `tools`.
    UnknownTool,
    /// A call beyond `max_calls_per_turn` in one turn, or after `finish`; the detail gives the limit.
    NotExecuted,
    /// `observe_app` with `seconds` that is not a number.
    InvalidSeconds,
    /// An empty command, one holding a NUL, or one that does not split into arguments.
    InvalidCommand,
    /// `stdin` that is not a string.
    InvalidCommandInput,
    /// `command_status` of an id that is not a background command; the result lists `running`.
    UnknownCommandId,
    /// `try_input_variants` with `how` other than `file` or `stdin`; the result lists `allowed`.
    InvalidHow,
    /// `try_input_variants` with `how=file` and the input path not an argument of the command; the
    /// detail says how.
    InputNotInCommand,
    /// `try_input_variants` whose input file cannot be read.
    UnreadableInput,
}

impl Reason {
    pub const ALL: [Reason; 27] = [
        Reason::BinaryFile,
        Reason::InvalidPage,
        Reason::DocumentUnreadable,
        Reason::FileMissing,
        Reason::EditFileMissing,
        Reason::NoChange,
        Reason::PlaceholderContent,
        Reason::NotANotebook,
        Reason::EditRequired,
        Reason::SecondImplementation,
        Reason::FileOfTheShownRun,
        Reason::ReadOnlyHostSupport,
        Reason::RunOnly,
        Reason::RepeatedCall,
        Reason::BackgroundRunning,
        Reason::InvalidOn,
        Reason::UnsupportedProfile,
        Reason::PreviousOnlyForTestsAndCommands,
        Reason::UnknownTool,
        Reason::NotExecuted,
        Reason::InvalidSeconds,
        Reason::InvalidCommand,
        Reason::InvalidCommandInput,
        Reason::UnknownCommandId,
        Reason::InvalidHow,
        Reason::InputNotInCommand,
        Reason::UnreadableInput,
    ];

    /// The `"reason"` the model reads.
    pub const fn as_str(self) -> &'static str {
        match self {
            Reason::BinaryFile => "binary_file",
            Reason::InvalidPage => "invalid_page",
            Reason::DocumentUnreadable => "document_unreadable",
            Reason::FileMissing => "file_missing",
            Reason::EditFileMissing => "edit_file_missing",
            Reason::NoChange => "no_change",
            Reason::PlaceholderContent => "placeholder_content",
            Reason::NotANotebook => "not_a_notebook",
            Reason::EditRequired => "edit_required",
            Reason::SecondImplementation => "second_implementation",
            Reason::FileOfTheShownRun => "file_of_the_shown_run",
            Reason::ReadOnlyHostSupport => "read_only_host_support",
            Reason::RunOnly => "run_only",
            Reason::RepeatedCall => "repeated_call",
            Reason::BackgroundRunning => "background_running",
            Reason::InvalidOn => "invalid_on",
            Reason::UnsupportedProfile => "unsupported_profile",
            Reason::PreviousOnlyForTestsAndCommands => "previous_only_for_tests_and_commands",
            Reason::UnknownTool => "unknown_tool",
            Reason::NotExecuted => "not_executed",
            Reason::InvalidSeconds => "invalid_seconds",
            Reason::InvalidCommand => "invalid_command",
            Reason::InvalidCommandInput => "invalid_command_input",
            Reason::UnknownCommandId => "unknown_command_id",
            Reason::InvalidHow => "invalid_how",
            Reason::InputNotInCommand => "input_not_in_command",
            Reason::UnreadableInput => "unreadable_input",
        }
    }

    /// The reason as the JSON string a tool result carries.
    pub fn value(self) -> Value {
        Value::String(self.as_str().to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    /// The strings are what the model has always read (tool_loop.rs before R1): none may change.
    #[test]
    fn reasons_keep_the_strings_the_model_reads() {
        let expected = [
            "binary_file", "invalid_page", "document_unreadable", "file_missing", "edit_file_missing",
            "no_change", "placeholder_content", "not_a_notebook", "edit_required", "second_implementation",
            "file_of_the_shown_run", "read_only_host_support", "run_only", "repeated_call",
            "background_running", "invalid_on", "unsupported_profile",
            "previous_only_for_tests_and_commands", "unknown_tool", "not_executed", "invalid_seconds",
            "invalid_command", "invalid_command_input", "unknown_command_id", "invalid_how",
            "input_not_in_command", "unreadable_input",
        ];
        let got: Vec<&str> = Reason::ALL.iter().map(|r| r.as_str()).collect();
        assert_eq!(got, expected);
        assert_eq!(Reason::ALL.iter().map(|r| r.as_str()).collect::<BTreeSet<_>>().len(), Reason::ALL.len());
    }

    /// A result built with the table is byte-identical to the one built with the literal, key order
    /// included, for every reason.
    #[test]
    fn a_result_with_the_table_is_byte_identical() {
        use serde_json::json;
        for reason in Reason::ALL {
            let old = crate::jobs_py::dict(vec![("ok", json!(false)), ("reason", crate::jobs_py::s(reason.as_str())), ("path", json!("a.py"))]);
            let new = crate::jobs_py::dict(vec![("ok", json!(false)), ("reason", reason.value()), ("path", json!("a.py"))]);
            assert_eq!(serde_json::to_string(&old).unwrap(), serde_json::to_string(&new).unwrap(), "{reason:?}");
        }
        let new = crate::jobs_py::dict(vec![("ok", json!(false)), ("reason", Reason::NoChange.value()), ("path", json!("a.py"))]);
        assert_eq!(serde_json::to_string(&new).unwrap(), r#"{"ok":false,"reason":"no_change","path":"a.py"}"#);
    }
}
