//! Today's cloud spending, for the daily budget and the counter in the status bar. One small file
//! (`cloud-usage.json`), reset when the local date changes.
//!
//! A call's cost is known only at its end, so before it leaves the gate takes a reservation
//! ([`Usage::reserve`]): the prompt's estimated cost plus the most its answer may cost. Calls in
//! flight hold their reservations under the same lock, so concurrent calls cannot together pass the
//! budget. The answer's bound (`max_tokens`) is lowered to what the remaining budget pays for;
//! below [`MIN_ANSWER_TOKENS`] the call is refused. At the end the reservation becomes the real cost
//! ([`Usage::settle`]).

use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub const FILE: &str = "cloud-usage.json";
/// An answer bound smaller than this is not worth a call: refused as over budget.
pub const MIN_ANSWER_TOKENS: u64 = 256;

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Day {
    pub date: String,
    pub spent_usd: f64,
    pub calls: u64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    /// The costliest call of the day (shown in Settings).
    pub largest_usd: f64,
    /// Calls in flight: their reservations, not saved.
    pub reserved_usd: f64,
}

/// What a call in flight holds against the budget.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Reservation {
    pub usd: f64,
    /// The answer's bound the reservation pays for.
    pub max_tokens: u64,
}

impl Day {
    fn to_json(&self) -> Value {
        json!({"date": self.date, "spent_usd": self.spent_usd, "calls": self.calls, "input_tokens": self.input_tokens,
               "output_tokens": self.output_tokens, "largest_usd": self.largest_usd})
    }

    fn from_json(v: &Value) -> Day {
        let n = |k: &str| v[k].as_f64().filter(|x| x.is_finite() && *x >= 0.0).unwrap_or(0.0);
        let u = |k: &str| v[k].as_u64().unwrap_or(0);
        Day { date: v["date"].as_str().unwrap_or("").to_string(), spent_usd: n("spent_usd"), calls: u("calls"),
              input_tokens: u("input_tokens"), output_tokens: u("output_tokens"), largest_usd: n("largest_usd"), reserved_usd: 0.0 }
    }
}

/// The local calendar date, `YYYY-MM-DD` (the budget is the person's day, not UTC's).
pub fn local_date() -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) as libc::time_t;
    // SAFETY: localtime_r writes only into `tm`, which lives for the whole call.
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    let ok = unsafe { !libc::localtime_r(&now, &mut tm).is_null() };
    if !ok {
        return String::new();
    }
    format!("{:04}-{:02}-{:02}", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday)
}

pub struct Usage {
    path: PathBuf,
    today: fn() -> String,
    day: Mutex<Day>,
}

impl Usage {
    pub fn open(dir: &Path) -> Usage {
        Usage::with_clock(dir, local_date)
    }

    pub fn with_clock(dir: &Path, today: fn() -> String) -> Usage {
        let path = dir.join(FILE);
        let day = std::fs::read_to_string(&path).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()).map(|v| Day::from_json(&v)).unwrap_or_default();
        Usage { path, today, day: Mutex::new(day) }
    }

    fn current(&self) -> std::sync::MutexGuard<'_, Day> {
        let mut day = self.day.lock().unwrap_or_else(|e| e.into_inner());
        let today = (self.today)();
        if day.date != today {
            // Calls still in flight keep their reservations across midnight.
            let reserved = day.reserved_usd;
            *day = Day { date: today, reserved_usd: reserved, ..Day::default() };
        }
        day
    }

    /// Today's figures.
    pub fn snapshot(&self) -> Day {
        self.current().clone()
    }

    /// Reserves one call: its prompt costs `input_usd`, each answer token `output_usd_per_token`,
    /// and the caller wants at most `wanted_tokens`. The reservation's `max_tokens` is the bound to
    /// send (lowered to what the budget left pays for); the error is the sentence the person reads.
    pub fn reserve(&self, budget: f64, input_usd: f64, output_usd_per_token: f64, wanted_tokens: u64) -> Result<Reservation, String> {
        let mut day = self.current();
        let refused = |day: &Day| format!("budget giornaliero raggiunto ({} di {})", dollars(day.spent_usd + day.reserved_usd), dollars(budget));
        let left = budget - day.spent_usd - day.reserved_usd - input_usd.max(0.0);
        if !(budget > 0.0) || !left.is_finite() || left <= 0.0 {
            return Err(refused(&day));
        }
        // The small epsilon keeps 0.9 / 1e-5 from flooring to 89,999 through rounding.
        let affordable = if output_usd_per_token > 0.0 { (left / output_usd_per_token + 1e-6).floor() } else { wanted_tokens as f64 };
        let max_tokens = (wanted_tokens as f64).min(affordable).max(0.0) as u64;
        if max_tokens < MIN_ANSWER_TOKENS.min(wanted_tokens.max(1)) {
            return Err(refused(&day));
        }
        let usd = input_usd.max(0.0) + max_tokens as f64 * output_usd_per_token.max(0.0);
        day.reserved_usd += usd;
        Ok(Reservation { usd, max_tokens })
    }

    /// A call ended: its reservation is released, its tokens and cost are added and saved
    /// (`counted` false: it failed before any answer, nothing to count).
    pub fn settle(&self, r: Reservation, cost_usd: f64, input_tokens: u64, output_tokens: u64, counted: bool) {
        {
            let mut day = self.current();
            day.reserved_usd = (day.reserved_usd - r.usd).max(0.0);
        }
        if counted {
            self.add(cost_usd, input_tokens, output_tokens);
        }
    }

    /// Tokens and cost added and saved.
    pub fn add(&self, cost_usd: f64, input_tokens: u64, output_tokens: u64) {
        let mut day = self.current();
        let cost = if cost_usd.is_finite() && cost_usd > 0.0 { cost_usd } else { 0.0 };
        day.spent_usd += cost;
        day.calls += 1;
        day.input_tokens += input_tokens;
        day.output_tokens += output_tokens;
        day.largest_usd = day.largest_usd.max(cost);
        let text = format!("{}\n", day.to_json());
        drop(day);
        if let Err(e) = super::write_private(&self.path, text.as_bytes()) {
            eprintln!("[earendel-engine] cloud: usage not saved: {e}");
        }
    }

    pub fn to_json(&self) -> Value {
        let day = self.snapshot();
        let mut v = day.to_json();
        v["reserved_usd"] = json!(day.reserved_usd);
        v
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn usage(name: &str) -> Usage {
        let dir = std::env::temp_dir().join(format!("earendel-usage-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        Usage::with_clock(&dir, || "2026-10-30".to_string())
    }

    #[test]
    fn calls_in_flight_cannot_pass_the_budget_together() {
        let u = usage("inflight");
        // $1 budget, prompt $0.10, answers up to 100k tokens at $10/M ($1): lowered to fit.
        let a = u.reserve(1.0, 0.10, 10.0 / 1e6, 100_000).unwrap();
        assert_eq!(a.max_tokens, 90_000);
        assert!((a.usd - 1.0).abs() < 1e-9);
        // The first holds the whole budget: a second, concurrent call is refused before it leaves.
        assert!(u.reserve(1.0, 0.10, 10.0 / 1e6, 100_000).unwrap_err().contains("budget"));
        // It cost less than reserved: the rest is free again.
        u.settle(a, 0.20, 1000, 10_000, true);
        assert!((u.snapshot().spent_usd - 0.20).abs() < 1e-9 && u.snapshot().reserved_usd == 0.0);
        let b = u.reserve(1.0, 0.10, 10.0 / 1e6, 100_000).unwrap();
        assert_eq!(b.max_tokens, 70_000);
    }

    #[test]
    fn a_failed_call_releases_its_reservation_and_counts_nothing() {
        let u = usage("failed");
        let r = u.reserve(2.0, 0.01, 1e-6, 1000).unwrap();
        u.settle(r, 0.0, 0, 0, false);
        let d = u.snapshot();
        assert_eq!((d.calls, d.reserved_usd, d.spent_usd), (0, 0.0, 0.0));
    }

    #[test]
    fn too_little_left_for_a_useful_answer_is_refused() {
        let u = usage("little");
        u.add(0.999, 0, 0);
        assert!(u.reserve(1.0, 0.0, 10.0 / 1e6, 16_384).is_err(), "100 tokens left: refused");
        assert!(u.reserve(0.0, 0.0, 0.0, 10).is_err(), "a zero budget refuses everything");
    }
}

/// `$0.12`, `$2.00` (the providers bill in dollars).
pub fn dollars(x: f64) -> String {
    format!("${:.2}", (x * 100.0).round() / 100.0)
}
