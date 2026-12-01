//! What each pinned model's download is doing, for the setup screen and the work window's bar
//! (`GET /earendel/downloads`): the whole model's bytes, speed and time left, and its state.
//! Startup's `/api/pull` and the background downloads share one lock per model, so a model is
//! never downloaded twice at once.

use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap, VecDeque};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    Queued,
    Downloading,
    /// Stopped by the person; its partial files are kept.
    Paused,
    Failed,
    Downloaded,
}

impl State {
    pub fn as_str(self) -> &'static str {
        match self {
            State::Queued => "queued",
            State::Downloading => "downloading",
            State::Paused => "paused",
            State::Failed => "failed",
            State::Downloaded => "downloaded",
        }
    }
}

/// Speed over the last few seconds of samples.
const SPEED_WINDOW: Duration = Duration::from_secs(15);

#[derive(Debug, Clone)]
pub struct Progress {
    pub state: State,
    /// Bytes of the whole model (all layers), as far as announced.
    pub done: u64,
    pub total: u64,
    pub speed_bps: f64,
    pub eta_s: Option<f64>,
    pub error: Option<String>,
    /// Why it downloads (again): a model whose file failed its checksum says so while it is
    /// repaired; cleared once it is downloaded.
    pub note: Option<String>,
    /// When it finished downloading in this run (seconds since the epoch).
    pub ready_at: Option<f64>,
    chosen_at: Option<Instant>,
    layers: BTreeMap<String, (u64, u64)>,
    samples: VecDeque<(Instant, u64)>,
}

impl Progress {
    fn new(state: State) -> Progress {
        Progress { state, done: 0, total: 0, speed_bps: 0.0, eta_s: None, error: None, note: None, ready_at: None, chosen_at: None, layers: BTreeMap::new(), samples: VecDeque::new() }
    }

    pub fn percent(&self) -> Option<f64> {
        (self.total > 0).then(|| (100.0 * self.done as f64 / self.total as f64).min(100.0))
    }

    /// One row of `/earendel/downloads` (bytes, bytes per second, seconds).
    pub fn to_json(&self, name: &str, label: &str, role: &str) -> Value {
        json!({
            "name": name,
            "label": label,
            "role": role,
            "state": self.state.as_str(),
            "done_bytes": self.done,
            "total_bytes": (self.total > 0).then_some(self.total),
            "percent": self.percent(),
            "speed_bps": self.speed_bps.round(),
            "eta_s": self.eta_s.map(f64::round),
            "error": self.error,
            "note": self.note,
            "ready_at": self.ready_at,
        })
    }
}

#[derive(Default)]
pub struct Downloads {
    map: Mutex<BTreeMap<String, Progress>>,
    locks: Mutex<HashMap<String, Arc<Mutex<()>>>>,
    /// Background downloads stop between chunks while set (startup's Light never pauses).
    pub pause: AtomicBool,
}

impl Downloads {
    pub fn new() -> Arc<Downloads> {
        Arc::new(Downloads::default())
    }

    fn with<T>(&self, name: &str, f: impl FnOnce(&mut Progress) -> T) -> T {
        let mut map = self.map.lock().unwrap_or_else(|e| e.into_inner());
        f(map.entry(name.to_string()).or_insert_with(|| Progress::new(State::Queued)))
    }

    /// The lock a download of `name` holds while it runs.
    pub fn lock_for(&self, name: &str) -> Arc<Mutex<()>> {
        self.locks.lock().unwrap_or_else(|e| e.into_inner()).entry(name.to_string()).or_default().clone()
    }

    pub fn set_state(&self, name: &str, state: State) {
        self.with(name, |p| {
            p.state = state;
            if state != State::Failed {
                p.error = None;
            }
            if state == State::Downloaded {
                p.note = None;
                p.ready_at = Some(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_secs_f64());
            }
            if state != State::Downloading {
                p.speed_bps = 0.0;
                p.eta_s = None;
                p.samples.clear();
            }
        });
    }

    /// Why `name` downloads (again), shown on its row until it is downloaded; `None` clears it.
    pub fn set_note(&self, name: &str, note: Option<&str>) {
        self.with(name, |p| p.note = note.map(str::to_string));
    }

    pub fn fail(&self, name: &str, error: &str) {
        self.set_state(name, State::Failed);
        self.with(name, |p| p.error = Some(error.to_string()));
    }

    pub fn get(&self, name: &str) -> Option<Progress> {
        self.map.lock().unwrap_or_else(|e| e.into_inner()).get(name).cloned()
    }

    pub fn on_event(&self, name: &str, ev: &Value) {
        self.on_event_at(name, ev, Instant::now());
    }

    /// One of `/api/pull`'s events (`digest`, `total`, `completed` per layer).
    pub fn on_event_at(&self, name: &str, ev: &Value, now: Instant) {
        let (Some(digest), Some(total)) = (ev["digest"].as_str(), ev["total"].as_u64()) else { return };
        let completed = ev["completed"].as_u64().unwrap_or(0);
        self.with(name, |p| {
            p.state = State::Downloading;
            p.error = None;
            p.layers.insert(digest.to_string(), (completed, total));
            p.done = p.layers.values().map(|l| l.0).sum();
            p.total = p.layers.values().map(|l| l.1).sum();
            p.samples.push_back((now, p.done));
            while p.samples.len() > 2 && p.samples.front().is_some_and(|(t, _)| now.duration_since(*t) > SPEED_WINDOW) {
                p.samples.pop_front();
            }
            let (t0, d0) = *p.samples.front().unwrap_or(&(now, p.done));
            let secs = now.duration_since(t0).as_secs_f64();
            p.speed_bps = if secs > 0.0 { p.done.saturating_sub(d0) as f64 / secs } else { 0.0 };
            p.eta_s = (p.speed_bps > 0.0).then(|| p.total.saturating_sub(p.done) as f64 / p.speed_bps);
        });
    }

    pub fn paused(&self) -> bool {
        self.pause.load(Ordering::SeqCst)
    }

    /// Pause: the download running in the background stops at its next chunk.
    pub fn set_paused(&self, paused: bool) {
        self.pause.store(paused, Ordering::SeqCst);
        if paused {
            let mut map = self.map.lock().unwrap_or_else(|e| e.into_inner());
            for p in map.values_mut().filter(|p| p.state == State::Downloading) {
                p.state = State::Paused;
                p.speed_bps = 0.0;
                p.eta_s = None;
                p.samples.clear();
            }
        }
    }

    /// A model chosen in the menu or Settings takes precedence on the bar over background transfers.
    pub fn mark_chosen(&self, name: &str) {
        self.with(name, |p| p.chosen_at = Some(Instant::now()));
    }

    pub fn active(&self) -> Option<String> {
        self.map.lock().unwrap_or_else(|e| e.into_inner()).iter()
            .filter(|(_, p)| p.state == State::Downloading)
            .min_by_key(|(_, p)| std::cmp::Reverse(p.chosen_at))
            .map(|(name, _)| name.clone())
    }
}

/// The engine follows the app (`EARENDEL_ENGINE_FOLLOW=Earendel`): it stops when the app has been
/// gone for `limit` checks in a row (Quit, a crash or Force Quit), so nothing keeps using memory,
/// network or GPU after the person closed Earendel. One miss is tolerated (a restart).
pub struct AppWatch {
    misses: u32,
    limit: u32,
}

impl AppWatch {
    pub fn new(limit: u32) -> AppWatch {
        AppWatch { misses: 0, limit: limit.max(1) }
    }

    /// `alive`: the app was seen at this check. True: stop now.
    pub fn observe(&mut self, alive: bool) -> bool {
        self.misses = if alive { 0 } else { self.misses + 1 };
        self.misses >= self.limit
    }
}

/// The engine's own app runs (the app of its bundle, [`earendel_host::app_watch::app_running`]); an
/// error counts as running (never stop on a failed check).
pub fn app_running(name: &str) -> bool {
    earendel_host::app_watch::app_running(name)
}

/// The background's order: the models of `models` (plan::download_order: Light, the working model,
/// then the rest) with `pieces` right after the `working` model, never before it (first start
/// 2026-12-01: the package copy and the voice came between Light and the working model). Which
/// pieces are fetched is the person's choice ([`crate::pieces::Piece::wanted`]), asked as it goes.
pub fn background_order(models: &[String], working: Option<&str>, pieces: &[String]) -> Vec<String> {
    let at = working.and_then(|w| models.iter().position(|m| m == w)).map_or(models.len().min(1), |i| i + 1);
    let mut out = models.to_vec();
    out.splice(at..at, pieces.iter().cloned());
    out
}

/// The next model of `order` to download: the first `missing` one that has not failed in the last
/// `retry_after` (`failed`: when each last failed). A failed model never holds the ones after it.
pub fn next_to_download<'a>(order: &'a [String], missing: impl Fn(&str) -> bool, failed: &HashMap<String, Instant>, now: Instant, retry_after: Duration) -> Option<&'a str> {
    order.iter().map(String::as_str).filter(|n| missing(n)).find(|n| failed.get(*n).is_none_or(|t| now.saturating_duration_since(*t) >= retry_after))
}

/// Why a download of `need_gb` must not start on a disk with `free_gb` free, keeping `floor_gb`
/// free beside it; `None` when it may (or the disk cannot be read). The setup window's sentence for
/// a full disk, `who` being the level and its model.
pub fn disk_short(who: &str, need_gb: f64, free_gb: Option<f64>, floor_gb: f64) -> Option<String> {
    let free = free_gb?;
    (free - need_gb < floor_gb).then(|| {
        format!(
            "Spazio insufficiente per {who}: servono circa {:.0} GB liberi, sul disco ne restano {:.0}. Libera spazio e premi Riprova: i dati già scaricati vengono riutilizzati.",
            (need_gb + floor_gb).ceil(),
            free.floor()
        )
    })
}

/// What the setup window shows for a level's failed Hugging Face file (`file`, the fetch's `err`):
/// a network failure or a stall is the registry's sentence (where, why, what to do, nothing lost),
/// which the window translates; anything else names the file.
pub fn hf_failure(file: &str, err: &str) -> String {
    // Either language: the fetch errors follow Earendel's language (offer_downloads.rs, model_search.rs).
    for lead in ["Hugging Face non ha risposto: ", "download interrotto: ", "Hugging Face did not answer: ", "download cut off: "] {
        if let Some(why) = err.strip_prefix(lead) {
            return format!("huggingface.co non raggiungibile ({}). Controlla la connessione a internet e premi Riprova: i dati già scaricati vengono riutilizzati.", why.trim());
        }
    }
    format!("{file}: {err}")
}
