//! Project jobs share one local slot, one cloud slot, and exclusive access to each workspace.
//! Earlier waiters take precedence on every resource they need.

use crate::language::trf;
use serde_json::Value;
use std::sync::{Arc, Mutex, MutexGuard};

#[derive(Default)]
struct Queue(Mutex<Vec<Arc<Entry>>>);

static QUEUE: Queue = Queue(Mutex::new(Vec::new()));

struct Entry {
    legacy_key: Option<String>,
    local_inference: bool,
    project_root: Option<String>,
}

impl Entry {
    fn conflicts(&self, other: &Self) -> bool {
        self.project_root.is_none() || other.project_root.is_none()
            || self.project_root == other.project_root || self.local_inference == other.local_inference
    }
}

/// Holds the project's resources until the job and its cleanup have both finished.
#[must_use]
pub struct Lease<'a> {
    queue: &'a Queue,
    entry: Arc<Entry>,
}

impl Drop for Lease<'_> {
    fn drop(&mut self) {
        self.queue.entries().retain(|e| !Arc::ptr_eq(e, &self.entry));
    }
}

impl Queue {
    fn entries(&self) -> MutexGuard<'_, Vec<Arc<Entry>>> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn reserve(&self, local_inference: bool, project_root: Option<&str>) -> Lease<'_> {
        let entry = Arc::new(Entry {
            legacy_key: None,
            local_inference,
            project_root: project_root.filter(|root| !root.is_empty()).map(str::to_owned),
        });
        self.entries().push(Arc::clone(&entry));
        Lease { queue: self, entry }
    }

    fn blockers(&self, ticket: &Arc<Entry>) -> usize {
        self.entries().iter().take_while(|entry| !Arc::ptr_eq(entry, ticket)).filter(|entry| ticket.conflicts(entry)).count()
    }

    // Legacy callers keep a single process-wide line and idempotent membership by key.
    fn join(&self, key: &str) -> usize {
        let mut entries = self.entries();
        if let Some(at) = entries.iter().position(|e| e.legacy_key.as_deref() == Some(key)) {
            return at;
        }
        let at = entries.len();
        entries.push(Arc::new(Entry { legacy_key: Some(key.to_owned()), local_inference: true, project_root: None }));
        at
    }

    fn place(&self, key: &str) -> Option<usize> {
        self.entries().iter().position(|e| e.legacy_key.as_deref() == Some(key))
    }

    fn leave(&self, key: &str) {
        self.entries().retain(|e| e.legacy_key.as_deref() != Some(key));
    }

    fn wait<E>(&self, key: &str, stopped: impl Fn() -> Result<bool, E>, show: impl FnMut(usize) -> Result<(), E>, pause: impl FnMut() -> Result<(), E>) -> Result<bool, Option<E>> {
        self.join(key);
        let result = wait_until(|| self.place(key).unwrap_or(0), stopped, show, pause);
        if result.is_err() { self.leave(key); }
        result
    }

    fn wait_for<E>(&self, local_inference: bool, project_root: Option<&str>, stopped: impl Fn() -> Result<bool, E>, show: impl FnMut(usize) -> Result<(), E>, pause: impl FnMut() -> Result<(), E>) -> Result<(Lease<'_>, bool), Option<E>> {
        let lease = self.reserve(local_inference, project_root);
        let waited = wait_until(|| self.blockers(&lease.entry), stopped, show, pause)?;
        Ok((lease, waited))
    }
}

fn wait_until<E>(position: impl Fn() -> usize, stopped: impl Fn() -> Result<bool, E>, mut show: impl FnMut(usize) -> Result<(), E>, mut pause: impl FnMut() -> Result<(), E>) -> Result<bool, Option<E>> {
    let mut shown = None;
    loop {
        let at = position();
        if at == 0 { return Ok(shown.is_some()); }
        if stopped().map_err(Some)? { return Err(None); }
        if shown != Some(at) {
            show(at).map_err(Some)?;
            shown = Some(at);
        }
        pause().map_err(Some)?;
    }
}

/// Each invocation gets its own ticket. Earlier waiters also reserve their place on each
/// conflicting resource. A missing workspace identity makes the reservation exclusive.
pub fn wait_for<E>(local_inference: bool, project_root: Option<&str>, stopped: impl Fn() -> Result<bool, E>, show: impl FnMut(usize) -> Result<(), E>, pause: impl FnMut() -> Result<(), E>) -> Result<(Lease<'static>, bool), Option<E>> {
    QUEUE.wait_for(local_inference, project_root, stopped, show, pause)
}

pub fn join(key: &str) -> usize { QUEUE.join(key) }

pub fn place(key: &str) -> Option<usize> { QUEUE.place(key) }

pub fn leave(key: &str) { QUEUE.leave(key); }

pub fn wait<E>(key: &str, stopped: impl Fn() -> Result<bool, E>, show: impl FnMut(usize) -> Result<(), E>, pause: impl FnMut() -> Result<(), E>) -> Result<bool, Option<E>> {
    QUEUE.wait(key, stopped, show, pause)
}

/// Admission freezes the actor after checking the project and its cloud budget.
pub(crate) fn uses_local_inference(actor: &Value) -> bool {
    !actor.as_str().is_some_and(|id| id.starts_with("cloud/"))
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
        let queue = Queue::default();
        let (a, b, c) = ("queue-test-a", "queue-test-b", "queue-test-c");
        for k in [a, b, c] {
            queue.leave(k);
        }
        let base = 0;
        assert_eq!(queue.join(a), base);
        assert_eq!(queue.join(b), base + 1);
        assert_eq!(queue.join(c), base + 2);
        assert_eq!(queue.join(b), base + 1, "joining twice keeps the place");
        queue.leave(a);
        assert_eq!((queue.place(b), queue.place(c)), (Some(base), Some(base + 1)));
        queue.leave(c);
        assert_eq!(queue.place(c), None, "a stopped job leaves the line");
        queue.leave(b);
        assert_eq!(queue.place(b), None);
    }

    #[test]
    fn a_queued_job_shows_its_place_runs_when_the_one_ahead_ends_and_a_stop_takes_it_out() {
        let queue = Queue::default();
        let (ahead, me) = ("queue-wait-ahead", "queue-wait-me");
        queue.leave(ahead);
        queue.leave(me);
        queue.join(ahead);
        let shown = std::cell::RefCell::new(Vec::new());
        let pauses = std::cell::Cell::new(0);
        let waited = queue.wait::<()>(me, || Ok(false), |at| Ok(shown.borrow_mut().push(at)), || {
            pauses.set(pauses.get() + 1);
            if pauses.get() == 3 {
                queue.leave(ahead); // the running job ended
            }
            Ok(())
        });
        assert_eq!(waited, Ok(true));
        assert_eq!(queue.place(me), Some(0), "it runs now");
        assert_eq!(shown.borrow().first().copied(), shown.borrow().last().copied(), "the place is said once while it does not change");
        queue.leave(me);

        queue.join(ahead);
        let stops = std::cell::Cell::new(0);
        let stopped = queue.wait::<()>(me, || { stops.set(stops.get() + 1); Ok(stops.get() > 2) }, |_| Ok(()), || Ok(()));
        assert_eq!(stopped, Err(None), "a Stop ends the wait");
        assert_eq!(queue.place(me), None, "and takes it out of the line");
        queue.leave(ahead);
        assert_eq!(queue.wait::<()>(me, || Ok(true), |_| Ok(()), || Ok(())), Ok(false), "first in line: it runs at once");
        queue.leave(me);
    }

    #[test]
    fn disjoint_projects_can_run_together_and_waiters_cannot_overtake_a_conflict() {
        let q = Queue::default();
        let local = q.reserve(true, Some("/one"));
        let cloud = q.reserve(false, Some("/two"));
        let waiting_local = q.reserve(true, Some("/three"));
        let same_root = q.reserve(false, Some("/three"));
        let waiting_cloud = q.reserve(false, Some("/four"));
        assert_eq!(q.blockers(&cloud.entry), 0);
        assert_eq!(q.blockers(&waiting_local.entry), 1);
        assert_eq!(q.blockers(&same_root.entry), 2, "the running cloud job and the older waiter on /three");
        assert_eq!(q.blockers(&waiting_cloud.entry), 2, "both earlier cloud tickets precede this one");
        drop(local);
        assert_eq!(q.blockers(&waiting_local.entry), 0);
        drop(cloud);
        assert_eq!(q.blockers(&same_root.entry), 1);
        assert_eq!(q.blockers(&waiting_cloud.entry), 1, "an older cloud waiter still takes the slot first");
        drop(waiting_local);
        assert_eq!(q.blockers(&same_root.entry), 0);
        drop(same_root);
        assert_eq!(q.blockers(&waiting_cloud.entry), 0);
    }

    #[test]
    fn an_unknown_project_and_a_legacy_job_each_wait_for_every_earlier_ticket() {
        let q = Queue::default();
        let running = q.reserve(false, Some("/one"));
        let unknown = q.reserve(false, None);
        let empty = q.reserve(false, Some(""));
        assert_eq!(q.blockers(&unknown.entry), 1);
        assert_eq!(q.blockers(&empty.entry), 2);
        assert_eq!(q.join("message"), 3);
        assert_eq!(q.join("message"), 3);
        let later = q.reserve(true, Some("/other"));
        assert_eq!(q.blockers(&later.entry), 3);
        q.leave("message");
        drop(unknown);
        drop(empty);
        assert_eq!(q.blockers(&later.entry), 0);
        assert_eq!(q.blockers(&running.entry), 0);
    }

    #[test]
    fn waiting_reports_only_conflicting_predecessors_and_lease_owns_the_running_slot() {
        let q = Queue::default();
        let mut first = Some(q.reserve(true, Some("/a")));
        let mut second = Some(q.reserve(false, Some("/b")));
        let _independent = q.reserve(false, Some("/c"));
        let mut shown = Vec::new();
        let (lease, waited) = q.wait_for::<()>(true, Some("/b"), || Ok(false), |i| {shown.push(i); Ok(())}, || {
            if first.is_some() {first.take();} else {second.take();}
            Ok(())
        }).unwrap();
        assert!(waited);
        assert_eq!(shown, [2, 1]);
        let next = q.reserve(true, Some("/d"));
        assert_eq!(q.blockers(&next.entry), 1);
        drop(lease);
        assert_eq!(q.blockers(&next.entry), 0);
    }

    #[test]
    fn a_stop_a_callback_error_or_unwind_releases_only_that_ticket() {
        let q = Queue::default();
        let running = q.reserve(true, Some("/one"));
        for failing in ["stop", "stopped_error", "show", "pause"] {
            let result = q.wait_for(true, Some("/two"),
                || if failing == "stopped_error" {Err(failing)} else {Ok(failing == "stop")},
                |_| if failing == "show" {Err(failing)} else {Ok(())}, || Err(failing));
            assert_eq!(result.err(), Some(if failing == "stop" {None} else {Some(failing)}));
            assert_eq!(q.entries().len(), 1);
        }
        let panic = std::panic::catch_unwind(|| {
            let _ = q.wait_for::<()>(true, Some("/two"), || Ok(false), |_| Ok(()), || panic!("interrupted wait"));
        });
        assert!(panic.is_err());
        assert_eq!(q.entries().len(), 1);
        drop(running);
        let panic = std::panic::catch_unwind(|| {
            let (_lease, waited) = q.wait_for::<()>(true, Some("/one"), || Ok(false), |_| Ok(()), || Ok(())).unwrap();
            assert!(!waited);
            panic!("interrupted running job");
        });
        assert!(panic.is_err());
        assert!(q.entries().is_empty());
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
