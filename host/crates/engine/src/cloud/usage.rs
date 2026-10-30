//! Today's cloud spending, for the daily budget and the counter in the status bar. One small file
//! (`cloud-usage.json`), reset when the local date changes. Before a call the gate asks
//! [`Usage::admit`]: refused when what is spent plus the largest call of today would pass the
//! budget, so the budget holds even though a call's cost is known only at its end.

use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

pub const FILE: &str = "cloud-usage.json";

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Day {
    pub date: String,
    pub spent_usd: f64,
    pub calls: u64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    /// The costliest call of the day: the estimate for the next one.
    pub largest_usd: f64,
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
              input_tokens: u("input_tokens"), output_tokens: u("output_tokens"), largest_usd: n("largest_usd") }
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
            *day = Day { date: today, ..Day::default() };
        }
        day
    }

    /// Today's figures.
    pub fn snapshot(&self) -> Day {
        self.current().clone()
    }

    /// `Ok` when one more call fits in `budget`; the error is the sentence the person reads.
    pub fn admit(&self, budget: f64) -> Result<(), String> {
        let day = self.current();
        if day.spent_usd + day.largest_usd > budget || (budget <= 0.0) {
            return Err(format!("budget giornaliero raggiunto ({} di {})", dollars(day.spent_usd), dollars(budget)));
        }
        Ok(())
    }

    /// A call ended: its tokens and cost are added and saved.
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
        self.snapshot().to_json()
    }
}

/// `$0.12`, `$2.00` (the providers bill in dollars).
pub fn dollars(x: f64) -> String {
    format!("${:.2}", (x * 100.0).round() / 100.0)
}
