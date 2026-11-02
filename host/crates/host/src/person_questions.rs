//! A job's questions to the person (`ask_person`, docs/design/tool-parity.md G5), shown by the app
//! as a card like a command approval: the options, and «Decidi tu» first (the default).
//!
//! - `GET /earendel/questions` → `{"pending": [{id, question, options, chat_id, seconds_left}]}`
//! - `POST /earendel/questions/<id>` with `{"choice": n}` (0-based option) or `{"choice": null}`
//!   («Decidi tu»)
//!
//! A question waits at most the approval wait (Impostazioni › Sicurezza, 2 to 30 minutes); then it
//! counts as «Decidi tu». The signed-in person only, as the command route.

use crate::arc_settings::ArcSettings;
use earendel_job::person_questions::Questions;
use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

pub const ROUTE: &str = "/earendel/questions";
/// Questions kept at once: more are answered «Decidi tu» at once.
const MAX_PENDING: usize = 10;

struct Pending {
    id: String,
    question: String,
    options: Vec<String>,
    chat: String,
    at: Instant,
    /// None waiting; Some(None) «Decidi tu» or expired; Some(Some(i)) option i.
    answer: Option<Option<usize>>,
}

pub struct Store {
    /// arc-settings.json, for the wait; None uses the default wait.
    file: Option<PathBuf>,
    pending: Mutex<Vec<Pending>>,
}

impl Store {
    pub fn new(file: Option<PathBuf>) -> Store {
        Store { file, pending: Mutex::new(Vec::new()) }
    }

    fn wait(&self) -> Duration {
        let settings = self.file.as_deref().map(ArcSettings::read_at).unwrap_or_default();
        Duration::from_secs(settings.approval_minutes * 60)
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Vec<Pending>> {
        self.pending.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn expire(&self, list: &mut [Pending]) {
        let wait = self.wait();
        for p in list.iter_mut().filter(|p| p.answer.is_none() && p.at.elapsed() >= wait) {
            p.answer = Some(None);
        }
    }

    pub fn listing(&self) -> Value {
        let mut list = self.lock();
        self.expire(&mut list);
        let wait = self.wait().as_secs();
        let rows: Vec<Value> = list
            .iter()
            .filter(|p| p.answer.is_none())
            .map(|p| json!({"id": p.id, "question": p.question, "options": p.options, "chat_id": p.chat, "seconds_left": wait.saturating_sub(p.at.elapsed().as_secs())}))
            .collect();
        json!({"pending": rows})
    }

    /// `GET /earendel/questions` and `POST /earendel/questions/<id>`.
    pub fn answer_route(&self, method: &str, route: &str, body: &[u8]) -> (i64, Value) {
        match (method, route.strip_prefix(ROUTE).unwrap_or(route)) {
            ("GET", "") => (200, self.listing()),
            ("POST", rest) if rest.len() > 1 && rest.starts_with('/') => {
                let v = serde_json::from_slice::<Value>(body).unwrap_or(Value::Null);
                let choice = match v.get("choice") {
                    Some(Value::Null) => None,
                    Some(n) => match n.as_u64() {
                        Some(n) => Some(n as usize),
                        None => return (400, json!({"reason": "choice_required"})),
                    },
                    None => return (400, json!({"reason": "choice_required"})),
                };
                let mut list = self.lock();
                self.expire(&mut list);
                let Some(p) = list.iter_mut().find(|p| p.id == rest[1..] && p.answer.is_none()) else { return (404, json!({"reason": "not_found"})) };
                if choice.is_some_and(|i| i >= p.options.len()) {
                    return (400, json!({"reason": "no_such_option"}));
                }
                p.answer = Some(choice);
                (200, json!({"id": p.id, "choice": choice}))
            }
            _ => (404, json!({})),
        }
    }
}

impl Questions for Store {
    fn ask(&self, question: &str, options: &[String], chat: &str) -> String {
        let mut list = self.lock();
        self.expire(&mut list);
        // Answered questions stay a minute for the asker to read, then go.
        let keep = self.wait() + Duration::from_secs(60);
        list.retain(|p| p.answer.is_none() || p.at.elapsed() < keep);
        let id = format!("ask-{}", &crate::resident_model::io::uuid4_hex()[..12]);
        let full = list.iter().filter(|p| p.answer.is_none()).count() >= MAX_PENDING;
        list.push(Pending {
            id: id.clone(),
            question: question.to_string(),
            options: options.to_vec(),
            chat: chat.to_string(),
            at: Instant::now(),
            answer: if full { Some(None) } else { None },
        });
        id
    }

    fn answer(&self, id: &str) -> Option<Option<usize>> {
        let mut list = self.lock();
        self.expire(&mut list);
        list.iter().find(|p| p.id == id).map(|p| p.answer).unwrap_or(Some(None))
    }

    fn withdraw(&self, id: &str) {
        let mut list = self.lock();
        if let Some(p) = list.iter_mut().find(|p| p.id == id && p.answer.is_none()) {
            p.answer = Some(None);
        }
    }
}

/// The host's one store, read by the jobs and the app's route.
pub fn shared() -> &'static Store {
    static SHARED: OnceLock<Store> = OnceLock::new();
    SHARED.get_or_init(|| Store::new(crate::arc_settings::path()))
}

/// At the host's start: jobs ask through [`shared`].
pub fn install() {
    earendel_job::person_questions::install(shared());
}

#[cfg(test)]
mod tests {
    use super::*;

    fn options(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn a_question_is_listed_with_its_chat_and_answered_once() {
        let store = Store::new(None);
        let id = store.ask("Il file ha l'intestazione?", &options(&["Sì", "No"]), "chat-1");
        assert!(id.starts_with("ask-"));
        let row = store.listing()["pending"][0].clone();
        assert_eq!((row["question"].clone(), row["options"].clone(), row["chat_id"].clone()), (json!("Il file ha l'intestazione?"), json!(["Sì", "No"]), json!("chat-1")));
        assert_eq!(Questions::answer(&store, &id), None, "waiting");
        assert_eq!(store.answer_route("POST", &format!("{ROUTE}/{id}"), br#"{"choice": 5}"#).0, 400, "no such option");
        assert_eq!(store.answer_route("POST", &format!("{ROUTE}/{id}"), br#"{}"#).0, 400);
        assert_eq!(store.answer_route("POST", &format!("{ROUTE}/{id}"), br#"{"choice": 1}"#).0, 200);
        assert_eq!(Questions::answer(&store, &id), Some(Some(1)));
        assert_eq!(store.answer_route("POST", &format!("{ROUTE}/{id}"), br#"{"choice": 0}"#).0, 404, "answered once");
        assert_eq!(store.listing()["pending"], json!([]));
    }

    #[test]
    fn decidi_tu_expiry_and_withdraw_leave_the_choice_to_arc() {
        let store = Store::new(None);
        let id = store.ask("q", &options(&["a", "b"]), "");
        assert_eq!(store.answer_route("POST", &format!("{ROUTE}/{id}"), br#"{"choice": null}"#).0, 200);
        assert_eq!(Questions::answer(&store, &id), Some(None));
        let late = store.ask("q", &options(&["a", "b"]), "");
        store.lock().iter_mut().for_each(|p| p.at -= Duration::from_secs(31 * 60));
        assert_eq!(Questions::answer(&store, &late), Some(None), "expired");
        let gone = store.ask("q", &options(&["a", "b"]), "");
        store.withdraw(&gone);
        assert_eq!(Questions::answer(&store, &gone), Some(None));
        assert_eq!(Questions::answer(&store, "ask-unknown"), Some(None));
    }
}
