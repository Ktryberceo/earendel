//! The memory policy (docs/design/memory-plan.md): who loads, who leaves and who answers, decided
//! from a [`View`] of the models and of what macOS reads, with no I/O. The facade builds the view and
//! carries out the decision; `tests/memory_sim.rs` runs the same decisions over recorded memory
//! timelines and checks the invariants on every step. One rule for every load:
//!
//! - it fits: the model (and Light still to load beside it) plus [`AVAILABLE_MARGIN_GB`] within the
//!   reading (macOS's own figure while swap is steady, the strict one alone while it grows) plus what
//!   idle models that may leave free, within the fixed budget; or it takes the place of idle models at
//!   least as large. Swap growing stops only what the strict figure cannot hold (final27v);
//! - only idle models leave: outside the plan always, residents only for the person's explicit
//!   choice (never Light), and Light for Heavy when the two do not fit together (Heavy first);
//!   Light's requests then go to the chat model loaded in its place, so roles never go back and
//!   forth while memory stays the same;
//! - otherwise a loaded chat model answers and says so, or the request is refused with the reason.
//!   Nothing waits for memory: a resident that does not fit is loaded later by [`Policy::tick`].
//! - the reading is the lowest room outside the engine of the last [`ROOM_WINDOW`] ([`Settle`]):
//!   room that appears for a moment, while an app restarts, is not room; what the engine frees is.

use earendel_i18n::{tr, trf};
use std::collections::{HashMap, HashSet, VecDeque};
use std::time::{Duration, Instant};

use crate::catalog::{heavy_slots_sized, Role, AVAILABLE_MARGIN_GB};
use crate::plan::{Plan, Wait};

/// A kept model this large (Heavy) never leaves for a smaller one unless the person asks.
pub const BIG_KEPT_GB: f64 = 20.0;
/// After this long a waiting resident's note stops saying «aspetta» (final27g: Heavy waited for good).
pub const WAIT_MAX: Duration = Duration::from_secs(600);

const EPS: f64 = 1e-9;

/// A model of the catalog as the decision sees it.
#[derive(Debug, Clone, PartialEq)]
pub struct Model {
    /// The router id.
    pub id: String,
    pub role: Role,
    /// GB it takes at the slots it has, or will load with; 0 on the CPU.
    pub gb: f64,
    /// GB it takes in memory on the CPU (0 on the GPU, where `gb` counts): outside the budget, but
    /// while swap grows it must fit the strict figure (final28b: judged as 0.0 GB, «servono 0,0 GB»).
    pub cpu_gb: f64,
    pub loaded: bool,
    /// A request runs on it now.
    pub busy: bool,
    /// In the plan's resident set.
    pub resident: bool,
    /// Kept loaded with no deadline.
    pub kept: bool,
    /// It reads images.
    pub projector: bool,
    pub last_used: Option<Instant>,
}

/// What macOS reads now: the engine's strict figure beside the loaded models, macOS's own estimate,
/// and swap's growth in the recent window when it is past the stop threshold.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Reading {
    pub strict_gb: Option<f64>,
    pub macos_gb: Option<f64>,
    pub swap_growth_gb: Option<f64>,
}

impl Reading {
    /// The room a load is judged by ([`fit`]): the larger of the strict figure and macOS's own while
    /// swap is steady, the strict figure alone while it grows.
    pub fn room(&self) -> Option<f64> {
        match (self.strict_gb, self.macos_gb) {
            (Some(a), Some(b)) if self.swap_growth_gb.is_none() => Some(a.max(b)),
            (None, b) if self.swap_growth_gb.is_none() => b,
            (a, _) => a,
        }
    }
}

/// How long room outside the engine must have been there before a load counts on it ([`Settle`]).
pub const ROOM_WINDOW: Duration = Duration::from_secs(120);
/// After the engine's own memory changes (a load, an unload), readings wait this long before they
/// are recorded: macOS shows the change a moment later.
pub const ENGINE_SETTLE: Duration = Duration::from_secs(20);

/// The readings of the last [`ROOM_WINDOW`], each recorded with what the engine's models held then:
/// decisions take the lowest room outside the engine, less what the engine holds now. So memory free
/// for a moment outside it does not count, and what the engine itself frees counts at once.
/// final27s, «Riavvia ora»: the old app, host and Open WebUI quit, the reaper saw room and loaded
/// Light («back beside Heavy … 20.9 left»), the new copies took their memory back and swap grew
/// 15.6 -> 21.5 GB. final27u: a job unloaded Light and Heavy (36.5 GB) so Heavy loads again with two
/// slots, and Heavy waited 2 min 15 s on the readings taken while both were loaded («macOS ne ha
/// liberi 7,6»). Swap's growth is the current one.
#[derive(Debug, Clone)]
pub struct Settle {
    window: Duration,
    /// [`ENGINE_SETTLE`], shorter in tests.
    lag: Duration,
    seen: VecDeque<(Instant, Reading)>,
    /// The engine's GB and since when they hold.
    engine: Option<(f64, Instant)>,
}

impl Settle {
    pub fn new(window: Duration, lag: Duration) -> Settle {
        Settle { window, lag, seen: VecDeque::new(), engine: None }
    }

    /// Records `now`'s reading, taken while the engine's models hold `engine_gb`, and returns the
    /// lowest of the window as room beside them. A reading taken within `lag` of a change
    /// of `engine_gb` is used only when there is no other.
    pub fn reading(&mut self, now: Instant, r: Reading, engine_gb: f64) -> Reading {
        if self.engine.is_none_or(|(gb, _)| (gb - engine_gb).abs() > 0.05) {
            self.engine = Some((engine_gb, now));
        }
        let steady = self.engine.is_some_and(|(_, since)| now.saturating_duration_since(since) >= self.lag);
        let outside = |g: Option<f64>| g.map(|g| g + engine_gb);
        if steady {
            self.seen.push_back((now, Reading { strict_gb: outside(r.strict_gb), macos_gb: outside(r.macos_gb), swap_growth_gb: None }));
        }
        while self.seen.front().is_some_and(|(t, _)| now.saturating_duration_since(*t) > self.window) {
            self.seen.pop_front();
        }
        if self.seen.is_empty() {
            return r;
        }
        let low = |f: fn(&Reading) -> Option<f64>| self.seen.iter().filter_map(|(_, r)| f(r)).reduce(f64::min).map(|g| (g - engine_gb).max(0.0));
        Reading { strict_gb: low(|r| r.strict_gb), macos_gb: low(|r| r.macos_gb), swap_growth_gb: r.swap_growth_gb }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct View {
    pub budget_gb: Option<f64>,
    pub models: Vec<Model>,
    pub reading: Reading,
    /// A developer job keeps Light out.
    pub light_held: bool,
}

impl View {
    pub fn model(&self, id: &str) -> Option<&Model> {
        self.models.iter().find(|m| m.id == id)
    }

    pub fn role(&self, role: Role) -> Option<&Model> {
        self.models.iter().find(|m| m.role == role)
    }

    fn used_gb(&self, except: &str) -> f64 {
        self.models.iter().filter(|m| m.loaded && m.id != except).map(|m| m.gb).sum()
    }

    /// No rule: neither a budget nor a reading.
    fn unruled(&self) -> bool {
        self.budget_gb.is_none() && self.reading.strict_gb.is_none() && self.reading.macos_gb.is_none()
    }
}

/// Whether a load fits, the numbers that decided, and who leaves first.
#[derive(Debug, Clone, PartialEq)]
pub struct Fit {
    pub ok: bool,
    pub need_gb: f64,
    /// GB left for it once every idle model that may leave has left: the smaller of the budget's room
    /// and the reading's less the margin. When it does not fit, `need_gb > left_gb` (or it runs on the
    /// CPU and swap grows).
    pub left_gb: f64,
    /// Idlest first, only as many as it takes; empty when it does not fit.
    pub unload: Vec<String>,
    pub swap_growth_gb: Option<f64>,
}

/// The one rule for a load of `need` GB for `want` (see the module's doc). The room is the larger of
/// the strict reading and macOS's own estimate while swap is steady, the strict reading while it grows:
/// growth caused earlier, by another app or the engine's own unloads, does not stop a load the strict
/// figure holds with the margin (final27v: «lo swap è cresciuto di 0,9 GB … macOS ne ha liberi 36,4»,
/// and a job waited for Heavy's 34.0).
/// `explicit` (the person chose it) no longer changes the reading; it is kept for the callers.
pub fn fit(v: &View, want: &str, need: f64, explicit: bool, may_leave: impl Fn(&Model) -> bool) -> Fit {
    let growth = v.reading.swap_growth_gb;
    // macOS's own figure counts while swap is steady, for every load (final27r: the strict reading said
    // 3.8 GB with `memory_pressure` at 53 % free and swap still, and Heavy waited).
    let _ = explicit;
    let room = v.reading.room();
    let used = v.used_gb(want);
    let mut leaving: Vec<&Model> = v.models.iter().filter(|m| m.loaded && !m.busy && m.id != want && may_leave(m)).collect();
    leaving.sort_by(|a, b| a.kept.cmp(&b.kept).then(a.gb.total_cmp(&b.gb)).then(a.last_used.cmp(&b.last_used)));
    // Nothing to load on the GPU (a CPU model) fits while swap is steady; while swap grows its own size
    // must fit the strict figure with the margin, without anything leaving for it. While swap grows a
    // load needs the strict reading: what leaves goes to the apps paging out.
    let cpu = if need <= EPS { v.model(want).map_or(0.0, |m| m.cpu_gb) } else { 0.0 };
    let by_room = |freed: f64| match room {
        Some(a) => need + AVAILABLE_MARGIN_GB <= a + freed + EPS || (growth.is_none() && need <= freed + EPS),
        None => growth.is_none(),
    };
    let fits_with = |freed: f64| {
        if need <= EPS {
            return growth.is_none() || room.is_some_and(|a| cpu + AVAILABLE_MARGIN_GB <= a + EPS);
        }
        by_room(freed) && v.budget_gb.is_none_or(|b| used - freed + need <= b + EPS)
    };
    let mut freed = 0.0;
    let mut unload = Vec::new();
    for m in &leaving {
        if fits_with(freed) {
            break;
        }
        freed += m.gb;
        unload.push(m.id.clone());
    }
    let ok = fits_with(freed);
    let all: f64 = leaving.iter().map(|m| m.gb).sum();
    if need <= EPS {
        return Fit { ok, need_gb: cpu, left_gb: room.map_or(cpu, |a| (a - AVAILABLE_MARGIN_GB).max(0.0)), unload: Vec::new(), swap_growth_gb: growth };
    }
    let left = [v.budget_gb.map(|b| b - used + all), room.map(|a| a + all - AVAILABLE_MARGIN_GB)].into_iter().flatten().fold(f64::INFINITY, f64::min);
    Fit { ok, need_gb: need, left_gb: if left.is_finite() { left.max(0.0) } else { need }, unload: if ok { unload } else { Vec::new() }, swap_growth_gb: growth }
}

/// Heavy's slots for a load now, at most `cap`: as many as fit in `available_gb` (the settled strict
/// figure) beside `pending_gb` and the margin, and one while swap grows. final27v: Heavy loaded with two
/// slots a minute after swap grew 0.9 GB, and ran a job for 11 minutes under held pressure.
pub fn heavy_slots(cap: u32, available_gb: f64, pending_gb: f64, swap_growth_gb: Option<f64>) -> u32 {
    heavy_slots_for(|n| crate::catalog::memory_gb(Role::Heavy, n), cap, available_gb, pending_gb, swap_growth_gb)
}

/// [`heavy_slots`] for a Heavy of `gb_at(slots)` GB (its own file's size, [`crate::catalog::entry_memory_gb`]).
pub fn heavy_slots_for(gb_at: impl Fn(u32) -> f64, cap: u32, available_gb: f64, pending_gb: f64, swap_growth_gb: Option<f64>) -> u32 {
    heavy_slots_sized(gb_at, if swap_growth_gb.is_some() { 1 } else { cap }, available_gb, pending_gb)
}

/// Why a model does not answer itself: the numbers of its [`Fit`].
#[derive(Debug, Clone, PartialEq)]
pub struct Note {
    pub asked: Role,
    pub need_gb: f64,
    pub left_gb: f64,
    pub swap_growth_gb: Option<f64>,
    /// A resident: it loads by itself later ([`Policy::tick`]).
    pub resident: bool,
    /// It has waited longer than [`Policy::wait_max`]: the note no longer says it waits.
    pub waited_long: bool,
}

impl Note {
    fn of(asked: Role, f: &Fit, resident: bool, waited_long: bool) -> Note {
        Note { asked, need_gb: f.need_gb, left_gb: f.left_gb, swap_growth_gb: f.swap_growth_gb, resident, waited_long }
    }

    fn wait(&self) -> Wait {
        Wait { need_gb: self.need_gb + AVAILABLE_MARGIN_GB, available_gb: self.left_gb + AVAILABLE_MARGIN_GB, swap_growth_gb: self.swap_growth_gb }
    }

    /// The same sentence for the chat's note (`by` answers) and engine.log, or for a refusal (`None`).
    pub fn why(&self, budget_gb: f64) -> String {
        let p = Plan { budget_gb, resident: Vec::new() };
        if self.resident && !self.waited_long {
            return p.wait_why(self.asked, &self.wait());
        }
        let w = self.wait();
        match (self.resident, self.swap_growth_gb) {
            (true, None) => {
                let (need, free) = crate::plan::need_and_free(w.need_gb, w.available_gb);
                trf!("{} non entra in memoria con quello che il Mac ha aperto adesso (servono {} GB compreso il margine, macOS ne ha liberi {})", self.asked.label(), need, free)
            }
            (true, Some(_)) => p.wait_why(self.asked, &w),
            (false, Some(g)) => {
                let name = if self.asked.chat() { self.asked.label().to_string() } else { trf!("Il modello {}", self.asked.label()) };
                let (need, left) = crate::plan::need_and_free(self.need_gb, self.left_gb);
                trf!("{} non entra adesso in memoria: lo swap è cresciuto di {} GB di recente (servono {} GB, ne restano {})", name, crate::plan::shown_gb(g, 1), need, left)
            }
            (false, None) => p.why(self.asked, self.need_gb, self.left_gb),
        }
    }

    /// [`Note::why`] for engine.log: English in either language (final28b: the Italian note in a log
    /// whose other lines are English).
    pub fn log_line(&self, budget_gb: f64) -> String {
        earendel_i18n::in_english(|| self.why(budget_gb))
    }

    /// The note that opens an answer given by `by`.
    pub fn text(&self, budget_gb: f64, by: Role) -> String {
        let tail = if self.resident && self.waited_long { tr(" finché non si libera memoria") } else { "" };
        trf!("_{}: rispondo con {}{}._\n\n", self.why(budget_gb), by.label(), tail)
    }

    /// The reason of a refusal (no model can answer).
    pub fn refusal(&self, budget_gb: f64) -> String {
        if self.resident {
            trf!("{}. Non lo carico per non mandare il Mac in swap: si carica da solo appena c'è spazio.", self.why(budget_gb))
        } else {
            trf!("{}. Non lo carico per non mandare il Mac in swap: aspetto che un modello non residente lasci la memoria. Riprova tra qualche minuto.", self.why(budget_gb))
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Decision {
    /// Answer with `id` (the asked model, or a stand-in when `note` says why) once `unload` left.
    /// `note` is `None` for Light's requests while it yields to Heavy: they go as they are.
    Use { id: String, unload: Vec<String>, note: Option<Note> },
    /// No model can answer without swap.
    Refuse(Note),
    /// A preload of a resident that does not fit now: it loads by itself later.
    Defer(Option<Note>),
}

/// What [`Policy::tick`] does: at most one model a tick.
#[derive(Debug, Clone, PartialEq)]
pub enum Action {
    /// Load `id` once `unload` (an idle Light yielding to Heavy) left.
    Load { id: String, unload: Vec<String> },
}

/// The decisions that depend on time: Light yielding to Heavy, residents waiting.
#[derive(Debug, Clone)]
pub struct Policy {
    pub wait_max: Duration,
    pub light_return_after: Duration,
    yields_since: Option<Instant>,
    waiting: HashMap<String, Instant>,
    told_long: HashSet<String>,
    /// Lines for engine.log, taken by the caller ([`Policy::take_log`]).
    log: Vec<String>,
    /// One model in memory ([`crate::plan::MemoryMode`]): Light yields for good.
    one_model: bool,
    /// One model in memory: the level loaded in place of the planned one while that one does not fit
    /// (or is not on disk yet), which gives its place back once it fits ([`Policy::tick`]). `None` once
    /// the person chooses the level loaded.
    standing_in: Option<String>,
}

impl Policy {
    pub fn new(light_return_after: Duration) -> Policy {
        Policy::with_mode(light_return_after, false)
    }

    /// [`Policy::new`]; with `one_model` Light never loads for the classifier and never comes back
    /// beside the working level: its requests go to the level loaded in its place.
    pub fn with_mode(light_return_after: Duration, one_model: bool) -> Policy {
        Policy { wait_max: WAIT_MAX, light_return_after, yields_since: None, waiting: HashMap::new(), told_long: HashSet::new(), log: Vec::new(), one_model, standing_in: None }
    }

    /// Whether Light has yielded its room to Heavy: its requests go to Heavy.
    pub fn light_yields(&self) -> bool {
        self.one_model || self.yields_since.is_some()
    }

    /// The level loaded in place of the planned one ([`Policy::tick`]), if any.
    pub fn standing_in(&self) -> Option<&str> {
        self.standing_in.as_deref()
    }

    pub fn take_log(&mut self) -> Vec<String> {
        std::mem::take(&mut self.log)
    }

    /// Heavy first at a start (final27h): Light not loaded yet, Heavy kept and not loaded, and the two do not fit
    /// together while Heavy fits alone: Light yields before it loads, so it is not loaded to be sent
    /// away a moment later.
    fn heavy_first_at_start(&self, v: &View, tick: bool) -> bool {
        let (Some(l), Some(h)) = (v.role(Role::Light), v.role(Role::Heavy)) else { return false };
        if l.loaded || h.loaded || !h.resident || !h.kept || v.light_held || v.reading.swap_growth_gb.is_some() {
            return false;
        }
        let rule = self.leaves_for(v, h, false);
        let leaves = |m: &Model| !tick && rule(m);
        !fit(v, &h.id, h.gb + l.gb, false, leaves).ok && fit(v, &h.id, h.gb, false, leaves).ok
    }

    /// Who may leave for `want` on a request: idle models outside the plan (a big kept one only for a
    /// larger model or the person's choice); with the person's choice, idle residents but Light; and
    /// Light for Heavy while it yields. `v` is the view `want` is asked in.
    fn leaves_for<'a>(&self, v: &View, want: &'a Model, explicit: bool) -> impl Fn(&Model) -> bool + 'a {
        let yields = self.light_yields();
        let one = self.one_model;
        let held = v.light_held;
        move |m: &Model| {
            // One model in memory: the idle level leaves for a photo too, when the images model does
            // not fit beside it ([`fit`] sends away only what it takes). The level has no projector to
            // read the photo itself, so before this every photo on the 64 GB default was refused
            // (audit 2026-11-29: Medium 32.67 + images 26.73 > 45.0). Never while a job is open: its
            // level looks idle between two turns. The level comes back at the next chat on it, or by
            // itself once the images model's keep_alive ends ([`Policy::tick`]).
            if one && want.role == Role::Vision && m.role.chat() && !held {
                return true;
            }
            // One model in memory: the level asked replaces an idle level, resident or kept (2026-11-24,
            // the trottola: Qwen3.6 35B answered turns 1-8 of a job that named Qwen3.8 27B).
            if one && want.role.chat() && m.role.chat() {
                return true;
            }
            // The working levels replace each other in «two» too: the level asked gets its model, the
            // idle previous one leaves (collaudo-app build 20: Medium, kept and larger, stayed loaded
            // and answered Heavy's job, which failed in 46 s).
            let working = |r: Role| matches!(r, Role::Medium | Role::Heavy);
            if working(want.role) && working(m.role) {
                return true;
            }
            if m.resident {
                (explicit && m.role != Role::Light) || (yields && want.role == Role::Heavy && m.role == Role::Light)
            } else {
                explicit || !m.kept || m.gb <= want.gb || m.gb < BIG_KEPT_GB
            }
        }
    }

    /// The idle models that leave so `id` loads now, for a caller that did not ask [`Policy::admit`]
    /// (the facade's `make_room`); empty when it does not fit: it loads beside them or not at all.
    pub fn room_for(&self, v: &View, id: &str, explicit: bool) -> Vec<String> {
        let Some(want) = v.model(id) else { return Vec::new() };
        if want.loaded || v.unruled() {
            return Vec::new();
        }
        let explicit = explicit && !want.resident;
        fit(v, id, want.gb, explicit, self.leaves_for(v, want, explicit)).unload
    }

    /// Light still to load beside `want`: it always stays beside Heavy unless a job holds it out or
    /// it yields.
    fn light_pending(&self, v: &View, want: &Model) -> f64 {
        match v.role(Role::Light) {
            Some(l) if want.role != Role::Light && want.resident && l.resident && !l.loaded && !v.light_held && !self.light_yields() => l.gb,
            _ => 0.0,
        }
    }

    /// A resident `want`, not loaded: it loads now (with who leaves), or it waits with the numbers.
    /// `tick`: no request asks for it, so nothing leaves for it but Light for Heavy.
    fn place(&mut self, v: &View, want: &Model, now: Instant, tick: bool) -> Result<Vec<String>, Note> {
        let rule = self.leaves_for(v, want, false);
        let leaves = |m: &Model| !tick && rule(m);
        let f = fit(v, &want.id, want.gb + self.light_pending(v, want), false, leaves);
        if f.ok {
            if self.waiting.remove(&want.id).is_some() {
                self.log.push(format!("{} was waiting for memory: it loads now ({:.1} GB compreso il margine, {:.1} GB left)", want.id, f.need_gb + AVAILABLE_MARGIN_GB, f.left_gb + AVAILABLE_MARGIN_GB));
            }
            self.told_long.remove(&want.id);
            return Ok(f.unload);
        }
        // Heavy first (final27h): Heavy does not fit beside Light but fits once an idle Light yields.
        if want.role == Role::Heavy && f.swap_growth_gb.is_none() && !v.light_held {
            if let Some(light) = v.role(Role::Light).filter(|l| !l.busy) {
                let alone = fit(v, &want.id, want.gb, false, |m: &Model| m.id == light.id || leaves(m));
                if alone.ok {
                    self.yields_since = Some(now);
                    self.waiting.remove(&want.id);
                    self.log.push(format!(
                        "roles swapped: {} stays resident and {} yields its room ({:.1} GB with Light, {:.1} left; {:.1} GB alone); Light's requests go to {} until both fit",
                        want.id, light.id, f.need_gb, f.left_gb, want.gb, want.id
                    ));
                    return Ok(alone.unload);
                }
            }
        }
        let since = *self.waiting.entry(want.id.clone()).or_insert(now);
        let long = now.duration_since(since) >= self.wait_max;
        if long && self.told_long.insert(want.id.clone()) {
            self.log.push(format!("{} has waited {:.0} min for memory: it stops waiting, the resident model answers until memory frees", want.id, self.wait_max.as_secs_f64() / 60.0));
        }
        Err(Note::of(want.role, &f, true, long))
    }

    /// A chat model already loaded (one that reads images for `asked` Vision), else a resident one
    /// that fits now, answers for `asked` with `note`; else the request is refused.
    fn stand_in(&mut self, v: &View, asked: &Model, note: Note, now: Instant) -> Decision {
        if !asked.role.chat() && asked.role != Role::Vision {
            return Decision::Refuse(note);
        }
        // A job holds Light out: Heavy, its level (the host sends the person's Heavy chats to Light
        // during a job), is refused with the reason, never answered by another level (a job run by a
        // model it did not ask for fails without saying why).
        if v.light_held && asked.role == Role::Heavy {
            self.log.push(format!("{} not loaded for a job: refused with the reason, no other level answers it", asked.id));
            return Decision::Refuse(note);
        }
        let can = |m: &&Model| m.id != asked.id && m.role.chat() && (asked.role != Role::Vision || m.projector);
        let order = [Role::Heavy, Role::Light, Role::Medium];
        if let Some(m) = order.iter().filter_map(|r| v.role(*r)).filter(can).find(|m| m.loaded) {
            return Decision::Use { id: m.id.clone(), unload: Vec::new(), note: Some(note) };
        }
        for role in [Role::Light, Role::Heavy] {
            let Some(m) = v.role(role).filter(can).filter(|m| m.resident && !(m.role == Role::Light && self.light_yields())) else { continue };
            let m = m.clone();
            let waiting = self.waiting.contains_key(&m.id);
            match self.place(v, &m, now, false) {
                Ok(unload) => return Decision::Use { id: m.id, unload, note: Some(note) },
                Err(_) if !waiting => {
                    self.waiting.remove(&m.id);
                }
                Err(_) => {}
            }
        }
        Decision::Refuse(note)
    }

    /// A request for `asked`: `explicit` when the person chose it (a chat naming a model outside the
    /// plan, a preload), `preload` for Ollama's empty request.
    pub fn admit(&mut self, v: &View, asked: &str, explicit: bool, preload: bool, now: Instant) -> Decision {
        self.admit_level(v, asked, false, explicit, preload, now)
    }

    /// [`Policy::admit`]; `chosen` when the request is the person's own chat on a level (not the
    /// classifier, not a preload). With one model in memory (2026-11-25, founder: the three levels are
    /// three models the person chooses, one at a time on 64 GB) a chosen Light takes the place of the
    /// idle level loaded, as Medium and Heavy do; the classifier's requests still go to the level
    /// loaded, and so do Light's while a job holds it out.
    pub fn admit_level(&mut self, v: &View, asked: &str, chosen: bool, explicit: bool, preload: bool, now: Instant) -> Decision {
        let mut d = self.decide(v, asked, chosen, explicit, preload, now);
        // One model in memory: a chat level that loads sends every idle loaded level away, also when
        // there would be room beside it (one level at a time, whatever the Mac has free).
        if let (true, Decision::Use { id, unload, .. }) = (self.one_model, &mut d) {
            if v.model(id).is_some_and(|m| m.role.chat() && !m.loaded) {
                for m in v.models.iter().filter(|m| m.loaded && !m.busy && m.role.chat() && m.id != *id) {
                    if !unload.contains(&m.id) {
                        unload.push(m.id.clone());
                    }
                }
            }
        }
        // One model in memory: a level the person chose is theirs; a level that loads for anything
        // else in place of the planned one stands in for it until the planned one fits.
        if let (true, Decision::Use { id, .. }) = (self.one_model, &d) {
            if let Some(m) = v.model(id).filter(|m| m.role.chat()) {
                // The person's pick: their own chat, or an explicit preload of the level (Settings,
                // Verifica), which the classifier's calls never are.
                if (chosen || (explicit && preload)) && *id == asked {
                    if self.standing_in.take().is_some_and(|s| s == *id) {
                        self.log.push(format!("{id} chosen by the person: it no longer stands in for the planned level"));
                    }
                } else if !m.resident && !m.loaded {
                    self.standing_in = Some(id.clone());
                }
            }
        }
        d
    }

    /// One model in memory, the reaper's turn: the planned level takes a stand-in's place once it fits
    /// with the stand-in gone; with no level loaded and the planned one not fitting, the largest level
    /// on disk that fits now loads in its place (2026-11-26 00:43: Heavy did not fit, every request was
    /// refused with its numbers, and the setup stopped with no chat).
    fn stand_in_tick(&mut self, v: &View) -> Option<Action> {
        if self.standing_in.as_ref().is_some_and(|s| !v.model(s).is_some_and(|m| m.loaded)) {
            self.standing_in = None;
        }
        let planned = v.models.iter().find(|m| m.resident && m.kept && m.role.chat() && !m.loaded)?.clone();
        if let Some(s) = self.standing_in.clone() {
            let f = fit(v, &planned.id, planned.gb, false, |m: &Model| m.id == s);
            if !f.ok {
                return None;
            }
            // `standing_in` stays until the stand-in is gone ([`Policy::tick`]'s first check): if
            // the caller drops this load, the swap is tried again at the next tick.
            self.waiting.remove(&planned.id);
            self.log.push(format!("{} fits now ({:.1} GB with the margin, {:.1} left once {s} leaves): it takes the place of {s}, which stood in for it", planned.id, planned.gb + AVAILABLE_MARGIN_GB, f.left_gb + AVAILABLE_MARGIN_GB));
            return Some(Action::Load { id: planned.id, unload: vec![s] });
        }
        if v.light_held || v.models.iter().any(|m| m.loaded && m.role.chat()) {
            return None;
        }
        let wanted = fit(v, &planned.id, planned.gb, false, |_: &Model| false);
        if wanted.ok {
            return None;
        }
        // A model loaded for a moment outside the plan (the images model after a photo) is in the
        // planned level's room: the level comes back when that leaves, by its keep_alive or at the
        // next chat. No other level loads beside it meanwhile, to be sent away a moment later.
        let visitor = |m: &Model| !m.role.chat() && !m.resident && !m.kept;
        if v.models.iter().any(|m| m.loaded && visitor(m)) && fit(v, &planned.id, planned.gb, false, visitor).ok {
            return None;
        }
        let mut others: Vec<&Model> = v.models.iter().filter(|m| m.role.chat() && m.id != planned.id && !m.loaded && m.gb < planned.gb).collect();
        others.sort_by(|a, b| b.gb.total_cmp(&a.gb));
        let m = others.into_iter().find(|m| fit(v, &m.id, m.gb, false, |_: &Model| false).ok)?.clone();
        self.standing_in = Some(m.id.clone());
        self.log.push(format!(
            "{} stands in for {}: {} does not fit in the memory free now ({:.1} GB with the margin, {:.1} free); {} is the largest level that fits, and gives its place back once {} fits",
            m.id, planned.id, planned.id, wanted.need_gb + AVAILABLE_MARGIN_GB, wanted.left_gb + AVAILABLE_MARGIN_GB, m.id, planned.id
        ));
        Some(Action::Load { id: m.id, unload: Vec::new() })
    }

    fn decide(&mut self, v: &View, asked: &str, chosen: bool, explicit: bool, preload: bool, now: Instant) -> Decision {
        let Some(m) = v.model(asked).cloned() else { return Decision::Use { id: asked.to_string(), unload: Vec::new(), note: None } };
        if m.loaded || v.unruled() {
            return Decision::Use { id: m.id, unload: Vec::new(), note: None };
        }
        // Light yielded its room: its requests (the classifier's among them) go as they are to the chat
        // model loaded in its place, Heavy or the person's Medium; reloading Light for them would send
        // that model away at the next answer (the simulator: Medium, Light, Heavy, Light, ...).
        if m.role == Role::Light && !self.light_yields() && self.heavy_first_at_start(v, false) {
            self.yields_since = Some(now);
            self.log.push(format!("{} yields its room before it loads: it does not fit beside Heavy, Heavy fits alone", m.id));
        }
        if m.role == Role::Light && self.light_yields() {
            if preload {
                return Decision::Defer(None);
            }
            if chosen && self.one_model && !v.light_held {
                let f = fit(v, &m.id, m.gb, true, self.leaves_for(v, &m, true));
                if f.ok {
                    self.log.push(format!("{} chosen by the person: it takes the place of the level loaded (one model in memory)", m.id));
                    return Decision::Use { id: m.id, unload: f.unload, note: None };
                }
            }
            if let Some(h) = [Role::Heavy, Role::Medium].iter().filter_map(|r| v.role(*r)).find(|h| h.loaded) {
                return Decision::Use { id: h.id.clone(), unload: Vec::new(), note: None };
            }
            // No chat model loaded in its place: Heavy, when it fits, rather than Light sent away later.
            if let Some(h) = v.role(Role::Heavy).filter(|h| h.resident).cloned() {
                if let Ok(unload) = self.place(v, &h, now, false) {
                    return Decision::Use { id: h.id, unload, note: None };
                }
                // One model in memory: Light never loads, not even while Heavy waits for memory (collaudo-app
                // build 8: the classifier loaded Light at the start). Its request is Heavy's, with Heavy's
                // numbers when it is refused.
                if self.one_model {
                    return self.admit(v, &h.id, false, false, now);
                }
                self.waiting.remove(&h.id);
            }
        }
        if m.resident {
            return match self.place(v, &m, now, false) {
                Ok(unload) => {
                    if m.role == Role::Light && self.yields_since.take().is_some() {
                        self.log.push(format!("{} loads again for a request: no chat model is loaded in its place", m.id));
                    }
                    Decision::Use { id: m.id, unload, note: None }
                }
                Err(note) if preload => Decision::Defer(Some(note)),
                Err(note) if m.role == Role::Light && v.role(Role::Heavy).is_some_and(|h| h.loaded) => {
                    // Light does not fit beside a loaded Heavy: it yields, its requests go to Heavy.
                    self.yields_since = Some(now);
                    self.waiting.remove(&m.id);
                    self.log.push(format!("{} yields its room: {:.1} GB do not fit beside the loaded models ({:.1} left); Heavy answers", m.id, note.need_gb, note.left_gb));
                    let h = v.role(Role::Heavy).map(|h| h.id.clone()).unwrap_or_default();
                    Decision::Use { id: h, unload: Vec::new(), note: None }
                }
                Err(note) => self.stand_in(v, &m, note, now),
            };
        }
        let explicit = explicit && m.role.chat() || preload;
        let f = fit(v, &m.id, m.gb, explicit, self.leaves_for(v, &m, explicit));
        if f.ok {
            return Decision::Use { id: m.id, unload: f.unload, note: None };
        }
        let note = Note::of(m.role, &f, false, false);
        if preload {
            return Decision::Refuse(note);
        }
        self.stand_in(v, &m, note, now)
    }

    /// The reaper's turn, when no request runs: Light back beside a loaded Heavy after it yielded for
    /// [`Policy::light_return_after`] and fits (with Heavy not loaded, Heavy loads first); else the first kept resident not loaded that fits,
    /// Light first. Nothing leaves for them but Light for Heavy (Heavy first).
    pub fn tick(&mut self, v: &View, now: Instant) -> Option<Action> {
        if v.models.iter().any(|m| m.busy) || v.unruled() {
            return None;
        }
        if self.one_model {
            if let Some(a) = self.stand_in_tick(v) {
                return Some(a);
            }
        }
        let light = v.role(Role::Light).cloned();
        if light.as_ref().is_some_and(|l| l.kept) && !self.light_yields() && self.heavy_first_at_start(v, true) {
            self.yields_since = Some(now);
            self.log.push("Light yields its room before it loads: it does not fit beside Heavy, Heavy fits alone".to_string());
        }
        if let (Some(since), Some(l)) = (self.yields_since, &light) {
            if l.loaded {
                self.yields_since = None;
            } else if !v.light_held && now.duration_since(since) >= self.light_return_after && v.role(Role::Heavy).is_some_and(|h| h.loaded) {
                let f = fit(v, &l.id, l.gb, false, |_: &Model| false);
                if f.ok {
                    self.yields_since = None;
                    self.log.push(format!("{} back beside Heavy ({:.1} GB with the margin fit in {:.1} left)", l.id, l.gb + AVAILABLE_MARGIN_GB, f.left_gb + AVAILABLE_MARGIN_GB));
                    return Some(Action::Load { id: l.id.clone(), unload: Vec::new() });
                }
            }
        }
        // Without a plan every kept model comes back the same way.
        let planned = v.models.iter().any(|m| m.resident);
        // One model in memory: the level the person chose stays alone; no other level comes back
        // beside it, whatever room there is (2026-11-25: one level at a time).
        let level_loaded = self.one_model && v.models.iter().any(|m| m.loaded && m.role.chat());
        let mut order: Vec<Model> = v.models.iter().filter(|m| m.kept && (m.resident || !planned) && !m.loaded).filter(|m| !(m.role == Role::Light && (v.light_held || self.light_yields()))).filter(|m| !(level_loaded && m.role.chat())).cloned().collect();
        order.sort_by_key(|m| m.role != Role::Light);
        for m in order {
            if let Ok(unload) = self.place(v, &m, now, true) {
                return Some(Action::Load { id: m.id, unload });
            }
        }
        None
    }

    /// Light still yields after a load of Light done by someone else: clear the state.
    pub fn loaded(&mut self, v: &View) {
        if v.role(Role::Light).is_some_and(|l| l.loaded) {
            self.yields_since = None;
        }
    }
}
