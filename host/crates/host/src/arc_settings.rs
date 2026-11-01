//! Impostazioni of Arc that the host applies (packaging/ArcSettings.swift writes them): one JSON
//! file, `arc-settings.json`, beside developer-settings.json, read at each job, each connector
//! write and each chat request (the chat's filter reads the same file through
//! [`ENV`]). A missing file, key or a damaged value is today's behaviour; numbers are clamped to the
//! ranges the app offers, so no value outside them reaches a job.

use serde_json::Value;
use std::path::{Path, PathBuf};

pub const FILE: &str = "arc-settings.json";
/// The chat's environment names the file here (scripts/context_budget.py `arc_choices`).
pub const ENV: &str = "EARENDEL_ARC_SETTINGS";

/// One short line of tone per choice, after Arc's own instructions; the chat's filter keeps the
/// same lines (`PERSONALITIES` in context_budget.py, checked by a test below).
pub const PERSONALITIES: [(&str, &str); 4] = [
    ("concisa", "Tono: conciso, frasi brevi, solo l'essenziale."),
    ("calorosa", "Tono: caloroso e incoraggiante, sempre preciso."),
    ("didattica", "Tono: didattico, spiega il perché passo per passo."),
    ("tecnica", "Tono: tecnico e diretto, con i termini esatti."),
];

/// (key, lowest, highest, today's value).
pub const LIMITS: [(&str, i64, i64, i64); 5] = [
    ("max_turns", 20, 200, earendel_job::developer_tools::MAX_TURNS),
    ("generation_retries", 0, 3, earendel_job::developer_tools::GENERATION_RETRIES as i64),
    ("read_limit_kb", 8, 128, (earendel_job::developer_tools::READ_LIMIT_BYTES / 1024) as i64),
    ("output_excerpt_bytes", 1024, 16384, earendel_job::developer_tools::OUTPUT_EXCERPT_BYTES as i64),
    ("max_helpers", 1, 4, 4),
];

#[derive(Debug, Clone, PartialEq)]
pub struct ArcSettings {
    pub personality: String,
    /// An IANA zone; "" is the Mac's.
    pub time_zone: String,
    pub redact_secrets: bool,
    /// How long a connector write waits for a yes (connectors.rs `PENDING_TTL`), 2 to 30 minutes.
    pub approval_minutes: u64,
    /// "never" (default, as before), "risky" or "always" (command_approval.rs).
    pub approval_mode: String,
    /// Commands the person allowed for good («Consenti sempre»), as command_approval::shown writes them.
    pub allow_commands: Vec<String>,
    pub max_turns: i64,
    pub generation_retries: usize,
    pub read_limit_bytes: usize,
    pub output_excerpt_bytes: usize,
    pub max_helpers: usize,
}

impl Default for ArcSettings {
    fn default() -> Self {
        ArcSettings::from_value(&Value::Null)
    }
}

impl ArcSettings {
    pub fn from_value(v: &Value) -> ArcSettings {
        let number = |key: &str| {
            let (_, low, high, standard) = LIMITS.iter().find(|l| l.0 == key).copied().unwrap_or((key, 0, 0, 0));
            v.get(key).and_then(Value::as_i64).map(|n| n.clamp(low, high)).unwrap_or(standard)
        };
        let personality = v.get("personality").and_then(Value::as_str).filter(|p| PERSONALITIES.iter().any(|(id, _)| id == p)).unwrap_or("");
        let zone = v.get("time_zone").and_then(Value::as_str).unwrap_or("");
        let zone = if earendel_job::developer_tools::zone_offset(zone, 0).is_some() { zone } else { "" };
        ArcSettings {
            personality: personality.to_string(),
            time_zone: zone.to_string(),
            redact_secrets: v.get("redact_secrets").and_then(Value::as_bool).unwrap_or(false),
            approval_minutes: v.get("approval_minutes").and_then(Value::as_u64).map(|n| n.clamp(2, 30)).unwrap_or(30),
            approval_mode: v.get("approval_mode").and_then(Value::as_str).filter(|m| ["never", "risky", "always"].contains(m)).unwrap_or("never").to_string(),
            allow_commands: v.get("allow_commands").and_then(Value::as_array)
                .map(|a| a.iter().filter_map(Value::as_str).filter(|c| !c.is_empty() && c.chars().count() <= 300).take(100).map(str::to_string).collect())
                .unwrap_or_default(),
            max_turns: number("max_turns"),
            generation_retries: number("generation_retries") as usize,
            read_limit_bytes: number("read_limit_kb") as usize * 1024,
            output_excerpt_bytes: number("output_excerpt_bytes") as usize,
            max_helpers: number("max_helpers") as usize,
        }
    }

    pub fn read_at(path: &Path) -> ArcSettings {
        let value = std::fs::read_to_string(path).ok().and_then(|t| serde_json::from_str::<Value>(t.trim_start_matches('\u{feff}')).ok());
        ArcSettings::from_value(&value.unwrap_or(Value::Null))
    }

    /// This Mac's choices (production): a missing support folder is today's behaviour.
    pub fn current() -> ArcSettings {
        path().map(|p| ArcSettings::read_at(&p)).unwrap_or_default()
    }

    /// The tone line, or None for Arc as it is.
    pub fn personality_line(&self) -> Option<&'static str> {
        PERSONALITIES.iter().find(|(id, _)| *id == self.personality).map(|(_, line)| *line)
    }

    /// Today's line for a job or a chat answer, in the chosen zone (the Mac's when "").
    pub fn today_line(&self) -> String {
        if self.time_zone.is_empty() {
            earendel_job::developer_tools::today_line()
        } else {
            earendel_job::developer_tools::today_line_in(&self.time_zone)
        }
    }
}

/// arc-settings.json in the folder of developer-settings.json.
pub fn path() -> Option<PathBuf> {
    crate::developer_settings::current_path().ok()?.parent().map(|d| d.join(FILE))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn no_file_or_damaged_values_are_todays_behaviour() {
        let today = ArcSettings::read_at(Path::new("/nonexistent/arc-settings.json"));
        assert_eq!(today, ArcSettings::default());
        assert_eq!((today.max_turns, today.generation_retries, today.read_limit_bytes, today.output_excerpt_bytes), (80, 1, 32 * 1024, 3072));
        assert_eq!((today.max_helpers, today.approval_minutes, today.redact_secrets), (4, 30, false));
        assert!(today.personality_line().is_none() && today.time_zone.is_empty());
        let odd = ArcSettings::from_value(&json!({"personality": "un prompt lungo", "time_zone": "../../etc/passwd", "max_turns": 100000,
                                                  "generation_retries": -3, "read_limit_kb": "molto", "max_helpers": 0, "approval_minutes": 9999}));
        assert_eq!((odd.personality.as_str(), odd.time_zone.as_str(), odd.max_turns, odd.generation_retries), ("", "", 200, 0));
        assert_eq!((odd.read_limit_bytes, odd.max_helpers, odd.approval_minutes), (32 * 1024, 1, 30));
    }

    #[test]
    fn choices_are_read() {
        let dir = std::env::temp_dir().join(format!("arc-settings-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let file = dir.join(FILE);
        std::fs::write(&file, r#"{"personality": "tecnica", "time_zone": "Asia/Tokyo", "max_turns": 120, "read_limit_kb": 64, "redact_secrets": true, "approval_minutes": 5}"#).unwrap();
        let s = ArcSettings::read_at(&file);
        assert_eq!(s.personality_line(), Some("Tono: tecnico e diretto, con i termini esatti."));
        assert_eq!((s.time_zone.as_str(), s.max_turns, s.read_limit_bytes, s.redact_secrets, s.approval_minutes), ("Asia/Tokyo", 120, 65536, true, 5));
        assert!(s.today_line().ends_with("time zone Asia/Tokyo.</today>"), "{}", s.today_line());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn the_chat_filter_has_the_same_tone_lines() {
        let filter = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../../scripts/context_budget.py")).unwrap();
        for (id, line) in PERSONALITIES {
            assert!(filter.contains(&format!("\"{id}\": \"{line}\"")), "{id}");
        }
        assert!(filter.contains(&format!("\"{ENV}\"")));
    }
}
