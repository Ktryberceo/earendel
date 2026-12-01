//! `ask_person`: a job stops to let the person choose between a few options (docs/design/tool-parity.md
//! G5, Claude Code's AskUserQuestion, Codex's request_user_input). The host installs the gate at
//! start (earendel-host's person_questions.rs, a card in the app like a command approval); without
//! it (bench runner, bridge, tests) the tool is not offered and the tools stay as they were.
//!
//! The answer is one of the options, the person's own words (the card's free field) or «Decidi tu»;
//! a question nobody answers in time is «Decidi tu».
//! At most [`PER_JOB`] questions a job: a model that asks instead of working is stopped.

use crate::refusals::Reason;
use serde_json::{json, Value};
use std::sync::OnceLock;

pub const NAME: &str = "ask_person";
/// (required, optional); `options` is a list of strings.
pub const ARGUMENTS: (&[&str], &[&str]) = (&["question", "options"], &[]);
pub const PER_JOB: usize = 3;
pub const MAX_OPTIONS: usize = 3;
pub const QUESTION_CHARS: usize = 500;
pub const OPTION_CHARS: usize = 80;
/// The longest answer the person may write in the card's free field.
pub const ANSWER_CHARS: usize = 500;

/// The person's answer to a question.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Answer {
    /// The option at this index.
    Choice(usize),
    /// The person's own words, from the card's free field.
    Text(String),
    /// «Decidi tu», no answer in time, or the question withdrawn.
    Arc,
}

pub trait Questions: Send + Sync {
    /// A new question for the person; its id. `chat` is the chat the job belongs to, when known.
    fn ask(&self, question: &str, options: &[String], chat: &str) -> String;
    /// None while waiting, then the person's answer ([`Answer::Arc`] when left to Arc or expired).
    fn answer(&self, id: &str) -> Option<Answer>;
    /// The asker stopped waiting (cancelled, deadline): the card goes.
    fn withdraw(&self, id: &str);
}

static GATE: OnceLock<&'static dyn Questions> = OnceLock::new();

/// The host's gate, once at start.
pub fn install(gate: &'static dyn Questions) {
    let _ = GATE.set(gate);
}

pub fn installed() -> Option<&'static dyn Questions> {
    GATE.get().copied()
}

pub fn tool() -> &'static Value {
    static CELL: OnceLock<Value> = OnceLock::new();
    CELL.get_or_init(|| {
        json!({"type": "function", "function": {
            "name": NAME,
            "description": "Ask the person to choose when the request leaves a choice only they can make (a format, a behaviour, which of two readings), never for what you can find out yourself. The job waits for the answer. With no answer, choose yourself and say which and why in finish.",
            "parameters": {"type": "object", "properties": {
                "question": {"type": "string", "description": "One short question in the person's language."},
                "options": {"type": "array", "items": {"type": "string"}, "description": "2 or 3 short answers to choose from."}
            }, "required": ["question", "options"]}}})
    })
}

/// The options as the card shows them: a list of strings (or one string split on `|` or new
/// lines), trimmed, without empties and repeats; Err with the reason the model reads.
pub fn options(value: &Value) -> Result<Vec<String>, &'static str> {
    validated_options(value).map_err(Reason::as_str)
}

pub(crate) fn validated_options(value: &Value) -> Result<Vec<String>, Reason> {
    let raw: Vec<String> = match value {
        Value::Array(items) => items.iter().map(|v| v.as_str().map(str::to_string).ok_or(Reason::OptionsNotStrings)).collect::<Result<_, _>>()?,
        Value::String(text) => text.split(['|', '\n']).map(str::to_string).collect(),
        _ => return Err(Reason::OptionsNotStrings),
    };
    let mut out: Vec<String> = Vec::new();
    for option in raw {
        let option = option.trim().to_string();
        if !option.is_empty() && !out.contains(&option) {
            out.push(option);
        }
    }
    if out.len() < 2 || out.len() > MAX_OPTIONS {
        return Err(Reason::TwoOrThreeOptions);
    }
    if out.iter().any(|o| o.chars().count() > OPTION_CHARS) {
        return Err(Reason::OptionTooLong);
    }
    Ok(out)
}

/// Waits for `gate`'s answer: an option within `options`, the person's words, or [`Answer::Arc`]
/// (left to Arc, expired, withdrawn). `left` is the seconds the job may wait; `cancelled` is
/// checked every second.
pub async fn wait(gate: &dyn Questions, question: &str, options: &[String], chat: &str, left: f64, cancelled: &dyn Fn() -> bool) -> Answer {
    let id = gate.ask(question, options, chat);
    let started = std::time::Instant::now();
    loop {
        if let Some(answer) = gate.answer(&id) {
            return match answer {
                Answer::Choice(i) if i < options.len() => Answer::Choice(i),
                Answer::Text(text) if !text.trim().is_empty() => Answer::Text(text.trim().chars().take(ANSWER_CHARS).collect()),
                _ => Answer::Arc,
            };
        }
        if cancelled() || started.elapsed().as_secs_f64() >= left {
            gate.withdraw(&id);
            return Answer::Arc;
        }
        tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn options_are_two_or_three_short_distinct_strings() {
        assert_eq!(options(&json!([" CSV ", "JSON", "CSV"])), Ok(vec!["CSV".to_string(), "JSON".to_string()]));
        assert_eq!(options(&json!("una riga | due righe")), Ok(vec!["una riga".to_string(), "due righe".to_string()]));
        assert_eq!(options(&json!(["solo"])), Err("two_or_three_options"));
        assert_eq!(options(&json!(["a", "b", "c", "d"])), Err("two_or_three_options"));
        assert_eq!(options(&json!(["a", 2])), Err("options_not_strings"));
        assert_eq!(options(&json!(["a", "x".repeat(81)])), Err("option_too_long"));
    }
}
