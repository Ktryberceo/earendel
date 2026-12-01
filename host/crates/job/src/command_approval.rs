//! Impostazioni › Sicurezza › Approvazione dei comandi: before a command runs, the host may ask the
//! person (earendel-host's command_approval.rs decides from the chosen mode, the command's risk
//! and the commands always allowed). A job waits for the answer, in steps of a second, within its
//! deadline; a no, an expired request, a cancelled job or a deadline reached is a no. Without an
//! installed gate (bench runner, bridge, tests) every command runs as before.

use crate::refusals::Reason;
use std::sync::OnceLock;

/// The host's answer to "may this command run?".
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Ask {
    Run,
    /// A request the person sees; its id.
    Pending(String),
}

pub trait CommandApprovals: Send + Sync {
    /// `origin` is "lavoro" or "chat"; `chat` the chat the command belongs to, when known.
    fn ask(&self, argv: &[String], origin: &str, chat: &str) -> Ask;
    /// Impostazioni › Sicurezza › Terminale di Arc, «Chiedi»: this command goes outside the project
    /// (the network, another folder, an install) and would run without the sandbox. Asked whatever
    /// the approval mode says, unless the person allowed this very command for good; `why` is the
    /// sentence the card shows.
    fn ask_outside(&self, argv: &[String], why: &str, origin: &str, chat: &str) -> Ask;
    /// None while waiting; Some(true) allowed; Some(false) denied or expired.
    fn answer(&self, id: &str) -> Option<bool>;
    /// The asker stopped waiting (cancelled, deadline): the request leaves the list as a no.
    fn withdraw(&self, id: &str);
}

static GATE: OnceLock<&'static dyn CommandApprovals> = OnceLock::new();

/// The host's gate, once at start.
pub fn install(gate: &'static dyn CommandApprovals) {
    let _ = GATE.set(gate);
}

pub fn installed() -> Option<&'static dyn CommandApprovals> {
    #[cfg(test)]
    if let Some(gate) = TEST_GATE.with(|g| g.get()) {
        return Some(gate);
    }
    GATE.get().copied()
}

#[cfg(test)]
thread_local! {
    /// A gate for the test running on this thread only (the process-wide one stays unset).
    pub static TEST_GATE: std::cell::Cell<Option<&'static dyn CommandApprovals>> = const { std::cell::Cell::new(None) };
}

/// What the model reads when the person said no (or did not answer in time).
pub const DENIED: &str = Reason::CommandDenied.as_str();
pub const DENIED_DETAIL: &str = "La persona non ha approvato questo comando (o non ha risposto in tempo). Non riprovarlo uguale: trova un'altra strada che non cancelli né sovrascriva file, oppure spiega perché serve.";

/// Waits for `gate`'s answer about `argv`: true when it may run. `left` is the seconds the asker
/// may wait; `cancelled` is checked every second.
pub async fn approved_with(gate: &dyn CommandApprovals, argv: &[String], origin: &str, chat: &str, left: f64, cancelled: &dyn Fn() -> bool) -> bool {
    waited(gate, gate.ask(argv, origin, chat), left, cancelled).await
}

/// The same wait for a command that goes outside the project ([`CommandApprovals::ask_outside`]).
pub async fn approved_outside(gate: &dyn CommandApprovals, argv: &[String], why: &str, origin: &str, chat: &str, left: f64, cancelled: &dyn Fn() -> bool) -> bool {
    waited(gate, gate.ask_outside(argv, why, origin, chat), left, cancelled).await
}

async fn waited(gate: &dyn CommandApprovals, asked: Ask, left: f64, cancelled: &dyn Fn() -> bool) -> bool {
    let id = match asked {
        Ask::Run => return true,
        Ask::Pending(id) => id,
    };
    let started = std::time::Instant::now();
    loop {
        if let Some(answer) = gate.answer(&id) {
            return answer;
        }
        if cancelled() || started.elapsed().as_secs_f64() >= left {
            gate.withdraw(&id);
            return false;
        }
        tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
    }
}

/// The same for the chat's commands, which run on a thread of their own.
pub fn approved_blocking(gate: &dyn CommandApprovals, argv: &[String], origin: &str, chat: &str, left: f64, cancelled: &dyn Fn() -> bool) -> bool {
    let id = match gate.ask(argv, origin, chat) {
        Ask::Run => return true,
        Ask::Pending(id) => id,
    };
    let started = std::time::Instant::now();
    loop {
        if let Some(answer) = gate.answer(&id) {
            return answer;
        }
        if cancelled() || started.elapsed().as_secs_f64() >= left {
            gate.withdraw(&id);
            return false;
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Mutex;

    /// A gate that asks for every command and answers on the `after`-th look.
    struct Fake {
        after: usize,
        answer: Option<bool>,
        looks: AtomicUsize,
        withdrawn: Mutex<Vec<String>>,
    }

    impl CommandApprovals for Fake {
        fn ask(&self, argv: &[String], _: &str, _: &str) -> Ask {
            if argv[0] == "ls" { Ask::Run } else { Ask::Pending("p1".into()) }
        }
        fn ask_outside(&self, _: &[String], _: &str, _: &str, _: &str) -> Ask {
            Ask::Pending("out1".into())
        }
        fn answer(&self, _: &str) -> Option<bool> {
            if self.looks.fetch_add(1, Ordering::SeqCst) + 1 >= self.after { self.answer } else { None }
        }
        fn withdraw(&self, id: &str) {
            self.withdrawn.lock().unwrap().push(id.into());
        }
    }

    fn fake(after: usize, answer: Option<bool>) -> Fake {
        Fake { after, answer, looks: AtomicUsize::new(0), withdrawn: Mutex::new(Vec::new()) }
    }

    fn argv(v: &[&str]) -> Vec<String> {
        v.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn a_job_pauses_until_the_person_answers() {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap();
        let yes = fake(2, Some(true));
        let started = std::time::Instant::now();
        assert!(runtime.block_on(approved_with(&yes, &argv(&["rm", "x"]), "lavoro", "", 60.0, &|| false)));
        assert!(started.elapsed().as_millis() >= 900, "it waited for the second look");
        let no = fake(1, Some(false));
        assert!(!runtime.block_on(approved_with(&no, &argv(&["rm", "x"]), "lavoro", "", 60.0, &|| false)), "Nega");
        assert!(runtime.block_on(approved_with(&no, &argv(&["ls"]), "lavoro", "", 60.0, &|| false)), "nothing to ask: it runs");
    }

    /// «Chiedi»: a command that goes outside is asked even when ordinary commands run unasked.
    #[test]
    fn going_outside_is_asked_whatever_the_command() {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap();
        let yes = fake(1, Some(true));
        assert!(runtime.block_on(approved_outside(&yes, &argv(&["ls"]), "rete", "lavoro", "", 60.0, &|| false)), "yes: it may run open");
        let no = fake(1, Some(false));
        assert!(!runtime.block_on(approved_outside(&no, &argv(&["ls"]), "rete", "lavoro", "", 60.0, &|| false)));
        let silent = fake(usize::MAX, None);
        assert!(!runtime.block_on(approved_outside(&silent, &argv(&["ls"]), "rete", "lavoro", "", 1.2, &|| false)), "no answer is a no");
        assert_eq!(*silent.withdrawn.lock().unwrap(), vec!["out1".to_string()]);
    }

    #[test]
    fn no_answer_in_time_or_a_cancelled_job_is_a_no() {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap();
        let silent = fake(usize::MAX, None);
        assert!(!runtime.block_on(approved_with(&silent, &argv(&["rm", "x"]), "lavoro", "", 1.5, &|| false)), "expired");
        assert_eq!(*silent.withdrawn.lock().unwrap(), vec!["p1".to_string()]);
        let silent = fake(usize::MAX, None);
        assert!(!runtime.block_on(approved_with(&silent, &argv(&["rm", "x"]), "lavoro", "", 60.0, &|| true)), "cancelled");
        let chat = fake(usize::MAX, None);
        assert!(!approved_blocking(&chat, &argv(&["rm", "x"]), "chat", "c1", 0.5, &|| false), "the chat's wait expires too");
        assert!(approved_blocking(&fake(1, Some(true)), &argv(&["rm", "x"]), "chat", "c1", 5.0, &|| false));
    }
}
