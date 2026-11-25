//! One project job at a time, the others in line (final2, 2026-11-25: a job in another chat was
//! refused with «C'è già un lavoro in corso in un'altra chat» while the first one ran). A job joins
//! the line when it starts (`run_owned`), runs when it is first, and leaves when it ends, whatever
//! ended it; meanwhile its chat says its place in line.

use crate::language::trf;
use serde_json::Value;
use std::sync::Mutex;

static LINE: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn line() -> std::sync::MutexGuard<'static, Vec<String>> {
    LINE.lock().unwrap_or_else(|e| e.into_inner())
}

/// Puts `key` (the job's assistant message id) at the end of the line, once; its place, 0 = it runs.
pub fn join(key: &str) -> usize {
    let mut line = line();
    if let Some(i) = line.iter().position(|k| k == key) {
        return i;
    }
    line.push(key.to_string());
    line.len() - 1
}

/// `key`'s place in line (0 = it runs), `None` once it left.
pub fn place(key: &str) -> Option<usize> {
    line().iter().position(|k| k == key)
}

/// Takes `key` out of the line: the next one runs.
pub fn leave(key: &str) {
    line().retain(|k| k != key);
}

/// What the waiting job's chat says: its place among the waiting jobs (1 = next).
pub fn waiting_text(place: usize) -> String {
    trf!("In coda: posizione {} tra i lavori in attesa. Parto appena finisce il lavoro in corso in un'altra chat; puoi fermarmi anche adesso.", place)
}

/// A busy job of another chat does not refuse this project request: it waits in line. A request in
/// the job's own chat, or with no chat named on either side, is still refused as before.
pub fn waits_beside(chat: &Value, other_chat: &Value) -> bool {
    let named = |v: &Value| v.as_str().is_some_and(|s| !s.is_empty());
    named(chat) && named(other_chat) && chat != other_chat
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn jobs_run_in_the_order_they_came_and_a_leaving_one_lets_the_next_run() {
        let (a, b, c) = ("queue-test-a", "queue-test-b", "queue-test-c");
        for k in [a, b, c] {
            leave(k);
        }
        let base = line().len();
        assert_eq!(join(a), base);
        assert_eq!(join(b), base + 1);
        assert_eq!(join(c), base + 2);
        assert_eq!(join(b), base + 1, "joining twice keeps the place");
        leave(a);
        assert_eq!((place(b), place(c)), (Some(base), Some(base + 1)));
        leave(c);
        assert_eq!(place(c), None, "a stopped job leaves the line");
        leave(b);
        assert_eq!(place(b), None);
    }

    #[test]
    fn a_job_of_another_chat_waits_in_line_instead_of_being_refused() {
        assert!(waits_beside(&json!("chat-b"), &json!("chat-a")));
        assert!(!waits_beside(&json!("chat-a"), &json!("chat-a")), "the job's own chat is not a second job");
        assert!(!waits_beside(&json!(""), &json!("chat-a")));
        assert!(!waits_beside(&Value::Null, &json!("chat-a")));
        let text = waiting_text(2);
        assert!(text.contains("posizione 2") && text.contains("fermarmi"), "{text}");
    }
}
