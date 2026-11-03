//! Routine schedules: parsed from a short Italian or English phrase without a model, stored as
//! JSON, and turned into the next run in local wall time (the Mac's zone; DST-safe).

use crate::language::{tr, trf};
use serde_json::{json, Value};

/// When a routine runs. Minutes are minutes after local midnight; weekday 0 is Monday.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Schedule {
    Daily { minute: u32 },
    Weekdays { minute: u32 },
    Weekly { weekday: u32, minute: u32 },
    EveryHours { hours: u32 },
}

pub const MAX_HOURS: u32 = 168;
const DAYS_IT: [&str; 7] = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"];
const DAYS_EN: [&str; 7] = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const DAY_NAMES: [&str; 7] = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"];

/// A local time zone: UTC ↔ local wall time.
pub trait Zone {
    /// Seconds east of UTC at this instant.
    fn offset(&self, utc: i64) -> i64;

    /// (days since 1970-01-01, minute of the day) in local time.
    fn to_local(&self, utc: i64) -> (i64, u32) {
        let local = utc + self.offset(utc);
        (local.div_euclid(86400), (local.rem_euclid(86400) / 60) as u32)
    }

    /// The instant a local wall time happens. Twice (clocks back): the first. Never (clocks
    /// forward): the first instant after the gap, as the clock before the change would read it.
    fn to_utc(&self, days: i64, minute: u32) -> i64 {
        let wall = days * 86400 + i64::from(minute) * 60;
        let before = self.offset(wall - 14 * 3600);
        let after = self.offset(wall + 14 * 3600);
        [before, after]
            .into_iter()
            .map(|off| wall - off)
            .filter(|&t| t + self.offset(t) == wall)
            .min()
            .unwrap_or(wall - before)
    }
}

/// This Mac's zone, through `localtime_r`.
pub struct System;

impl Zone for System {
    fn offset(&self, utc: i64) -> i64 {
        let secs = utc as libc::time_t;
        // SAFETY: localtime_r only writes into the tm we own.
        let mut tm: libc::tm = unsafe { std::mem::zeroed() };
        unsafe { libc::localtime_r(&secs, &mut tm) };
        tm.tm_gmtoff
    }
}

/// Europe/Rome by its EU rules (CET, CEST from the last Sunday of March to the last Sunday of
/// October at 01:00 UTC): the zone tests run in, whatever the machine's.
pub struct Rome;

impl Zone for Rome {
    fn offset(&self, utc: i64) -> i64 {
        let (year, _, _) = civil::date(utc.div_euclid(86400));
        // March and October both have 31 days; Sunday is weekday 6.
        let last_sunday = |month: u32| {
            let end = civil::days(year, month, 31);
            end - i64::from((weekday(end) + 1) % 7)
        };
        let start = last_sunday(3) * 86400 + 3600;
        let end = last_sunday(10) * 86400 + 3600;
        if (start..end).contains(&utc) {
            7200
        } else {
            3600
        }
    }
}

/// Monday = 0.
pub fn weekday(days: i64) -> u32 {
    (days + 3).rem_euclid(7) as u32
}

pub mod civil {
    //! Proleptic Gregorian dates ↔ days since 1970-01-01 (H. Hinnant's algorithms).

    pub fn days(year: i64, month: u32, day: u32) -> i64 {
        let y = if month <= 2 { year - 1 } else { year };
        let era = y.div_euclid(400);
        let yoe = y - era * 400;
        let m = i64::from(month);
        let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + i64::from(day) - 1;
        let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
        era * 146_097 + doe - 719_468
    }

    pub fn date(days: i64) -> (i64, u32, u32) {
        let z = days + 719_468;
        let era = z.div_euclid(146_097);
        let doe = z - era * 146_097;
        let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146_096) / 365;
        let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
        let mp = (5 * doy + 2) / 153;
        let day = (doy - (153 * mp + 2) / 5 + 1) as u32;
        let month = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
        (yoe + era * 400 + i64::from(month <= 2), month, day)
    }
}

fn hhmm(minute: u32) -> String {
    format!("{:02}:{:02}", minute / 60, minute % 60)
}

/// "HH:MM" → minutes after midnight.
fn parse_hhmm(text: &str) -> Option<u32> {
    let (h, m) = text.split_once(':')?;
    if h.len() != 2 || m.len() != 2 {
        return None;
    }
    let (h, m): (u32, u32) = (h.parse().ok()?, m.parse().ok()?);
    (h < 24 && m < 60).then_some(h * 60 + m)
}

impl Schedule {
    pub fn describe(&self) -> String {
        match self {
            Schedule::Daily { minute } => trf!("Ogni giorno alle {}", hhmm(*minute)),
            Schedule::Weekdays { minute } => trf!("Dal lunedì al venerdì alle {}", hhmm(*minute)),
            Schedule::Weekly { weekday, minute } => {
                trf!("Ogni {} alle {}", tr(DAY_NAMES[*weekday as usize]), hhmm(*minute))
            }
            Schedule::EveryHours { hours: 1 } => tr("Ogni ora").into(),
            Schedule::EveryHours { hours } => trf!("Ogni {} ore", hours),
        }
    }

    pub fn to_json(&self) -> Value {
        match self {
            Schedule::Daily { minute } => json!({"kind": "daily", "time": hhmm(*minute)}),
            Schedule::Weekdays { minute } => json!({"kind": "weekdays", "time": hhmm(*minute)}),
            Schedule::Weekly { weekday, minute } => {
                json!({"kind": "weekly", "weekday": weekday, "time": hhmm(*minute)})
            }
            Schedule::EveryHours { hours } => json!({"kind": "hours", "hours": hours}),
        }
    }

    pub fn from_json(value: &Value) -> Result<Schedule, &'static str> {
        let time = || value["time"].as_str().and_then(parse_hhmm).ok_or("invalid_schedule_time");
        match value["kind"].as_str() {
            Some("daily") => Ok(Schedule::Daily { minute: time()? }),
            Some("weekdays") => Ok(Schedule::Weekdays { minute: time()? }),
            Some("weekly") => match value["weekday"].as_u64() {
                Some(day) if day < 7 => Ok(Schedule::Weekly { weekday: day as u32, minute: time()? }),
                _ => Err("invalid_schedule_weekday"),
            },
            Some("hours") => match value["hours"].as_u64() {
                Some(h) if (1..=u64::from(MAX_HOURS)).contains(&h) => Ok(Schedule::EveryHours { hours: h as u32 }),
                _ => Err("invalid_schedule_hours"),
            },
            _ => Err("invalid_schedule"),
        }
    }

    /// The first run strictly after `t`. `anchor` is where "every N hours" counts from.
    pub fn next_after(&self, t: i64, anchor: i64, zone: &dyn Zone) -> i64 {
        let (minute, days_ok): (u32, fn(u32, u32) -> bool) = match *self {
            Schedule::EveryHours { hours } => {
                let step = i64::from(hours) * 3600;
                return if t < anchor { anchor } else { anchor.saturating_add(((t - anchor) / step + 1).saturating_mul(step)) };
            }
            Schedule::Daily { minute } => (minute, |_, _| true),
            Schedule::Weekdays { minute } => (minute, |day, _| day < 5),
            Schedule::Weekly { minute, .. } => (minute, |day, want| day == want),
        };
        let want = if let Schedule::Weekly { weekday, .. } = *self { weekday } else { 0 };
        let (today, _) = zone.to_local(t);
        for days in today..today + 9 {
            if days_ok(weekday(days), want) {
                let at = zone.to_utc(days, minute);
                if at > t {
                    return at;
                }
            }
        }
        // Every schedule has a day within nine; a day later keeps the scheduler alive regardless.
        t.saturating_add(86400)
    }
}

/// Lowercase, accents off (lunedì → lunedi), punctuation to spaces except ':' and '.'.
fn normalize(text: &str) -> String {
    text.to_lowercase()
        .chars()
        .map(|c| match c {
            'à' | 'á' => 'a',
            'è' | 'é' => 'e',
            'ì' | 'í' => 'i',
            'ò' | 'ó' => 'o',
            'ù' | 'ú' => 'u',
            c if c.is_alphanumeric() || c == ':' || c == '.' => c,
            _ => ' ',
        })
        .collect()
}

/// The time after "alle"/"at"/"ore": "9", "09:30", "9.30".
fn find_time(words: &[&str]) -> Result<Option<u32>, &'static str> {
    for pair in words.windows(2) {
        if ["alle", "at", "ore", "all"].contains(&pair[0]) {
            let raw = pair[1].trim_end_matches('.');
            let (h, m) = raw.split_once([':', '.']).unwrap_or((raw, "0"));
            let (Ok(h), Ok(m)) = (h.parse::<u32>(), m.parse::<u32>()) else { continue };
            if h > 23 || m > 59 {
                return Err("invalid_schedule_time");
            }
            return Ok(Some(h * 60 + m));
        }
    }
    Ok(None)
}

/// A schedule from a short phrase ("ogni giorno alle 9", "nei giorni feriali alle 8:15",
/// "ogni lunedì alle 10", "ogni 3 ore", or the same in English). Unclear text is refused.
pub fn parse(text: &str) -> Result<Schedule, &'static str> {
    let text = normalize(text);
    let words: Vec<&str> = text.split_whitespace().collect();
    let has = |w: &str| words.contains(&w);
    let phrase = format!(" {} ", words.join(" "));
    // Every N hours.
    for (i, word) in words.iter().enumerate() {
        if ["ogni", "every"].contains(word) {
            match (words.get(i + 1), words.get(i + 2)) {
                (Some(&"ora" | &"hour"), _) => return Ok(Schedule::EveryHours { hours: 1 }),
                (Some(n), Some(&"ore" | &"hours")) => {
                    let hours: u32 = n.parse().map_err(|_| "schedule_unclear")?;
                    return if (1..=MAX_HOURS).contains(&hours) {
                        Ok(Schedule::EveryHours { hours })
                    } else {
                        Err("invalid_schedule_hours")
                    };
                }
                _ => {}
            }
        }
    }
    let minute = find_time(&words)?;
    let weekdays = has("feriali")
        || has("lavorativi")
        || has("weekdays")
        || phrase.contains(" dal lunedi al venerdi ")
        || phrase.contains(" monday to friday ");
    let daily = phrase.contains(" ogni giorno ")
        || phrase.contains(" tutti i giorni ")
        || words.iter().any(|w| w.starts_with("giornalier"))
        || has("daily")
        || phrase.contains(" every day ");
    let named: Vec<u32> = (0..7u32)
        .filter(|&d| has(DAYS_IT[d as usize]) || has(DAYS_EN[d as usize]))
        .collect();
    let kind = if weekdays {
        Schedule::Weekdays { minute: 0 }
    } else if daily {
        Schedule::Daily { minute: 0 }
    } else if let [day] = named[..] {
        Schedule::Weekly { weekday: day, minute: 0 }
    } else {
        return Err("schedule_unclear");
    };
    let minute = minute.ok_or("schedule_time_missing")?;
    Ok(match kind {
        Schedule::Weekdays { .. } => Schedule::Weekdays { minute },
        Schedule::Daily { .. } => Schedule::Daily { minute },
        Schedule::Weekly { weekday, .. } => Schedule::Weekly { weekday, minute },
        other => other,
    })
}
