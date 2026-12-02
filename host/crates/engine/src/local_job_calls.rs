//! Serialize local inference between jobs across models. Helpers of the same registered job
//! can use its model slots together while no earlier request from another job waits. A caller that
//! disconnects leaves its place; the active caller holds its permit through its response stream.
use std::collections::VecDeque;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

#[derive(Default)]
pub(crate) struct Queue {
    state: Mutex<State>,
    changed: Condvar,
}

#[derive(Default)]
struct State {
    active: usize,
    owner: Option<String>,
    next: u64,
    waiting: VecDeque<u64>,
}

pub(crate) struct Permit(Arc<Queue>);

impl Queue {
    pub(crate) fn acquire(self: &Arc<Self>, owner: Option<&str>, connected: impl Fn() -> bool) -> Option<Permit> {
        let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let ticket = state.next;
        state.next = state.next.wrapping_add(1);
        state.waiting.push_back(ticket);
        loop {
            if !connected() {
                state.waiting.retain(|&t| t != ticket);
                self.changed.notify_all();
                return None;
            }
            let same_job = owner.is_some() && owner == state.owner.as_deref();
            if state.waiting.front() == Some(&ticket) && (state.active == 0 || same_job) {
                state.waiting.pop_front();
                if state.active == 0 { state.owner = owner.map(str::to_owned); }
                state.active += 1;
                self.changed.notify_all();
                return Some(Permit(self.clone()));
            }
            state = self.changed.wait_timeout(state, Duration::from_millis(100)).unwrap_or_else(|e| e.into_inner()).0;
        }
    }
}

impl Drop for Permit {
    fn drop(&mut self) {
        let mut state = self.0.state.lock().unwrap_or_else(|e| e.into_inner());
        state.active -= 1;
        if state.active == 0 { state.owner = None; }
        self.0.changed.notify_all();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{sync::atomic::{AtomicBool, Ordering}, sync::mpsc, thread};

    #[test]
    fn cancelled_middle_waiter_leaves_the_two_other_jobs_in_order() {
        let q = Arc::new(Queue::default());
        let active = q.acquire(None, || true).unwrap();
        let cancel = Arc::new(AtomicBool::new(false));
        let (entered, entered_rx) = mpsc::channel();
        let (got, got_rx) = mpsc::channel();
        let mut workers = Vec::new();
        for index in 0..3 {
            let (q, cancel, entered, got) = (q.clone(), cancel.clone(), entered.clone(), got.clone());
            workers.push(thread::spawn(move || {
                let first = AtomicBool::new(true);
                let permit = q.acquire(None, || {
                    if first.swap(false, Ordering::SeqCst) { entered.send(index).unwrap(); }
                    index != 1 || !cancel.load(Ordering::SeqCst)
                });
                got.send((index, permit.is_some())).unwrap();
            }));
            assert_eq!(entered_rx.recv_timeout(Duration::from_secs(3)).unwrap(), index);
        }
        cancel.store(true, Ordering::SeqCst);
        assert_eq!(got_rx.recv_timeout(Duration::from_secs(3)).unwrap(), (1,false));
        drop(active);
        assert_eq!(got_rx.recv_timeout(Duration::from_secs(3)).unwrap(), (0,true));
        assert_eq!(got_rx.recv_timeout(Duration::from_secs(3)).unwrap(), (2,true));
        for w in workers { w.join().unwrap(); }
    }
    #[test]
    fn later_helpers_cannot_overtake_a_fallback_waiting_for_the_last_active_helper() {
        let q = Arc::new(Queue::default());
        let actor = q.acquire(Some("local"), || true).unwrap();
        let helper = q.acquire(Some("local"), || true).unwrap();
        let (entered, observed) = mpsc::channel();
        let (got, results) = mpsc::channel();
        let mut threads = Vec::new();
        for owner in [None, Some("local")] {
            let (q, entered, got) = (q.clone(), entered.clone(), got.clone());
            threads.push(thread::spawn(move || {
                let first = AtomicBool::new(true);
                let _permit = q.acquire(owner, || {
                    if first.swap(false, Ordering::SeqCst) { entered.send(owner).unwrap(); }
                    true
                }).unwrap();
                got.send(owner).unwrap();
            }));
            assert_eq!(observed.recv_timeout(Duration::from_secs(3)).unwrap(), owner);
        }
        drop(actor);
        assert!(results.try_recv().is_err());
        drop(helper);
        assert_eq!(results.recv_timeout(Duration::from_secs(3)).unwrap(), None);
        assert_eq!(results.recv_timeout(Duration::from_secs(3)).unwrap(), Some("local"));
        for t in threads { t.join().unwrap(); }
    }

}
