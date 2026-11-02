//! Impostazioni › Sicurezza › Oscura i segreti: before a request leaves for a cloud model, keys,
//! tokens, passwords and private keys in its text become `[segreto]`. On unless the person turns
//! it off (`redact_secrets` in arc-settings.json, beside cloud.json); local models see the text
//! as it is, since nothing leaves the Mac.

use fancy_regex::Regex;
use serde_json::Value;
use std::path::Path;
use std::sync::OnceLock;

pub const MARK: &str = "[segreto]";

/// The person's switch, read at each request: on unless the person turned it off (a missing or
/// damaged file is on; founder decision 2026-11-02, as in Hermes).
pub fn enabled(dir: &Path) -> bool {
    std::fs::read_to_string(dir.join("arc-settings.json"))
        .ok()
        .and_then(|t| serde_json::from_str::<Value>(t.trim_start_matches('\u{feff}')).ok())
        .and_then(|v| v.get("redact_secrets").and_then(Value::as_bool))
        .unwrap_or(true)
}

fn patterns() -> &'static [(Regex, &'static str)] {
    static PATTERNS: OnceLock<Vec<(Regex, &'static str)>> = OnceLock::new();
    PATTERNS.get_or_init(|| {
        [
            // Private keys, whole.
            (r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", MARK),
            // Providers' key shapes: OpenAI/Anthropic, GitHub, Slack, AWS, Google, xAI, Stripe, Hugging Face.
            (r"\b(?:sk-(?:ant-)?[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xai-[A-Za-z0-9]{20,}|[rs]k_live_[A-Za-z0-9]{16,}|hf_[A-Za-z0-9]{30,})\b", MARK),
            // Authorization headers.
            (r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}", "$1 [segreto]"),
            // A password in an address: https://user:password@host.
            (r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^/\s@]+@", "$1[segreto]@"),
            // name = value, name: value, "name": "value" for secret-like names.
            (r#"(?i)\b((?:[a-z0-9_]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)[a-z0-9_]*)["']?\s*[:=]\s*["']?)[^\s"',;]{4,}"#, "$1[segreto]"),
        ]
        .into_iter()
        .map(|(p, r)| (Regex::new(p).expect("a valid pattern"), r))
        .collect()
    })
}

/// `text` with every secret replaced.
pub fn text(text: &str) -> String {
    let mut out = text.to_string();
    for (pattern, with) in patterns() {
        out = pattern.replace_all(&out, *with).into_owned();
    }
    out
}

/// Every string of the request's messages (and a generate prompt or system), redacted in place.
pub fn request(body: &mut Value) {
    fn walk(v: &mut Value) {
        match v {
            Value::String(s) => *s = text(s),
            Value::Array(a) => a.iter_mut().for_each(walk),
            Value::Object(o) => o.iter_mut().filter(|(k, _)| k.as_str() != "images").for_each(|(_, v)| walk(v)),
            _ => {}
        }
    }
    for key in ["messages", "prompt", "system"] {
        if let Some(v) = body.get_mut(key) {
            walk(v);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn secrets_become_marks_and_ordinary_text_stays() {
        let said = "La mia chiave è sk-ant-api03-AbCdEfGhIjKlMnOpQrStUv e il token ghp_abcdefghijklmnopqrstuvwxyz0123 \
                    con OPENAI_API_KEY=abc123def456, password: \"hunter22\", Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.x.y \
                    e https://ada:pw1234@example.com/repo e AKIAIOSFODNN7EXAMPLE";
        let out = text(said);
        for gone in ["sk-ant-api03", "ghp_abc", "abc123def456", "hunter22", "eyJhbGci", "pw1234", "AKIAIOSFODNN7EXAMPLE"] {
            assert!(!out.contains(gone), "{gone} in {out}");
        }
        assert!(out.contains("OPENAI_API_KEY=[segreto]") && out.contains("Bearer [segreto]") && out.contains("https://ada:[segreto]@example.com"), "{out}");
        let ordinary = "Il passaggio è facile: apri il file token.rs e leggi la funzione parse_token alla riga 12.";
        assert_eq!(text(ordinary), ordinary);
        let key = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk\n-----END OPENSSH PRIVATE KEY-----";
        assert_eq!(text(key), MARK);
    }

    #[test]
    fn the_whole_request_is_redacted_but_images_and_options_stay() {
        let mut body = json!({"model": "cloud/anthropic/x", "messages": [
            {"role": "system", "content": "api_key: sk-proj-1234567890abcdefXYZ"},
            {"role": "user", "content": [{"type": "text", "text": "token=abcd1234efgh"}], "images": ["c2stcHJvai0xMjM0NTY3ODkwYWJjZGVm"]}
        ], "options": {"temperature": 0.2}});
        request(&mut body);
        let text = body.to_string();
        assert!(!text.contains("sk-proj-1234567890") && !text.contains("abcd1234efgh"), "{text}");
        assert!(text.contains("c2stcHJvai0xMjM0NTY3ODkwYWJjZGVm") && body["options"]["temperature"] == json!(0.2));
    }

    /// On from the start (founder decision 2026-11-02, as in Hermes): only the person's «off» stops it.
    #[test]
    fn on_unless_the_person_turns_it_off() {
        let dir = std::env::temp_dir().join(format!("redact-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(enabled(&dir));
        std::fs::write(dir.join("arc-settings.json"), r#"{"redact_secrets": false}"#).unwrap();
        assert!(!enabled(&dir));
        std::fs::write(dir.join("arc-settings.json"), "rotto").unwrap();
        assert!(enabled(&dir));
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
