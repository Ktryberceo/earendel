//! How the external servers reach Arc: requests to the running host on 127.0.0.1:47321 with the
//! client's token, which the host's gateway exchanges for the app's login (`clients::gate`).
//! Everything Arc does for an external client therefore goes through the same routing, jobs,
//! checks and stores as the app's own chat; nothing here talks to a model directly.
//!
//! [`Host`] is the seam: [`HostApi`] is the real one, tests give a fake that records requests.

use super::http;
use serde_json::{json, Value};
use std::net::SocketAddr;
use std::path::{Path, PathBuf};
use std::time::Duration;

pub const DEFAULT_HOST: &str = "127.0.0.1:47321";

#[derive(Debug, Clone, PartialEq)]
pub enum Body {
    None,
    Json(Value),
    /// One file as `multipart/form-data` field `file` (Open WebUI's upload).
    File { name: String, mime: String, bytes: Vec<u8> },
}

#[derive(Debug, Clone, PartialEq)]
pub struct Reply {
    pub status: u16,
    pub content_type: String,
    pub body: Vec<u8>,
}

impl Reply {
    pub fn json(&self) -> Value {
        serde_json::from_slice(&self.body).unwrap_or(Value::Null)
    }
    pub fn ok(&self) -> bool {
        (200..300).contains(&self.status)
    }
}

pub trait Host: Send + Sync {
    fn send(&self, method: &str, path: &str, body: Body, timeout: Duration) -> Result<Reply, String>;
}

/// The real host, with the client's token.
pub struct HostApi {
    pub addr: SocketAddr,
    pub token: String,
}

const BOUNDARY: &str = "earendel-external-7f3a9c";

pub fn multipart(name: &str, mime: &str, bytes: &[u8]) -> Vec<u8> {
    let safe: String = name.chars().filter(|c| !matches!(c, '"' | '\r' | '\n' | '\\')).collect();
    let mut out = format!("--{BOUNDARY}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{safe}\"\r\nContent-Type: {mime}\r\n\r\n").into_bytes();
    out.extend_from_slice(bytes);
    out.extend_from_slice(format!("\r\n--{BOUNDARY}--\r\n").as_bytes());
    out
}

impl Host for HostApi {
    fn send(&self, method: &str, path: &str, body: Body, timeout: Duration) -> Result<Reply, String> {
        let mut headers = vec![("Authorization", format!("Bearer {}", self.token)), ("Accept", "application/json".to_string())];
        let payload = match &body {
            Body::None => None,
            Body::Json(v) => {
                headers.push(("Content-Type", "application/json".into()));
                Some(serde_json::to_vec(v).map_err(|e| e.to_string())?)
            }
            Body::File { name, mime, bytes } => {
                headers.push(("Content-Type", format!("multipart/form-data; boundary={BOUNDARY}")));
                Some(multipart(name, mime, bytes))
            }
        };
        let res = http::request(self.addr, method, path, &headers, payload.as_deref(), timeout).map_err(|e| match e.kind() {
            std::io::ErrorKind::ConnectionRefused => crate::language::tr("Earendel non è aperto su questo Mac: aprilo e riprova.").to_string(),
            _ => format!("host unreachable: {e}"),
        })?;
        let content_type = res.headers.iter().find(|(k, _)| k == "content-type").map(|(_, v)| v.clone()).unwrap_or_default();
        Ok(Reply { status: res.status, content_type, body: res.body })
    }
}

/// `EARENDEL_HOST_URL` (`127.0.0.1:47321`), loopback only.
pub fn host_addr() -> Result<SocketAddr, String> {
    parse_host_addr(&std::env::var("EARENDEL_HOST_URL").unwrap_or_else(|_| DEFAULT_HOST.into()))
}

pub fn parse_host_addr(text: &str) -> Result<SocketAddr, String> {
    let text = text.trim_start_matches("http://").trim_end_matches('/');
    let addr: SocketAddr = text.parse().map_err(|_| format!("EARENDEL_HOST_URL must be 127.0.0.1:PORT, got {text}"))?;
    if !http::is_loopback(&addr) {
        return Err("EARENDEL_HOST_URL must be a loopback address".into());
    }
    Ok(addr)
}

// ---------------------------------------------------------------------------------------------
// Pairing: where a client keeps its token

/// `<support>/external-clients/<name>.token`, 0600: the token a stdio client got when it first
/// asked (one per client name, so Claude Desktop and Cursor are approved separately).
pub fn token_file(support: &Path, client_name: &str) -> PathBuf {
    let slug: String = client_name.to_lowercase().chars().map(|c| if c.is_ascii_alphanumeric() { c } else { '-' }).collect();
    let slug = slug.trim_matches('-');
    support.join("external-clients").join(format!("{}.token", if slug.is_empty() { "client" } else { slug }))
}

/// The token for `client_name`: `EARENDEL_CLIENT_TOKEN`, the saved one, or a new request to the
/// host (saved for next time; it works once the person approves it in the app). `mcp pair` and the
/// stdio server share it, so a client paired by hand is found by name.
pub fn token_for(host_addr: SocketAddr, support: &Path, client_name: &str, kind: &str) -> Result<String, String> {
    if let Ok(token) = std::env::var("EARENDEL_CLIENT_TOKEN") {
        return Ok(token.trim().to_string());
    }
    let host = |token: &str| -> Box<dyn Host> { Box::new(HostApi { addr: host_addr, token: token.to_string() }) };
    token_from(&token_file(support, client_name), client_name, kind, &host)
}

/// `token_for` with the host for a token given (`""`: no token, to ask for one).
pub fn token_from(file: &Path, client_name: &str, kind: &str, host: &dyn Fn(&str) -> Box<dyn Host>) -> Result<String, String> {
    if let Ok(saved) = std::fs::read_to_string(file) {
        let saved = saved.trim().to_string();
        // A revoked token, or a request dropped while it waited, is replaced by a new request.
        let known = host(&saved).send("GET", "/earendel/clients/self", Body::None, Duration::from_secs(5)).map(|r| r.status != 401);
        match known {
            Ok(true) if !saved.is_empty() => return Ok(saved),
            Err(e) => return Err(e),
            _ => {
                let _ = std::fs::remove_file(file);
            }
        }
    }
    let reply = host("").send("POST", "/earendel/clients/request", Body::Json(json!({"name": client_name, "kind": kind})), Duration::from_secs(10))?;
    let token = reply.json().get("token").and_then(Value::as_str).map(str::to_string).ok_or_else(|| format!("pairing refused ({})", reply.status))?;
    save_token(file, &token)?;
    Ok(token)
}

/// Writes `token` to `file`, readable by this user only.
pub fn save_token(file: &Path, token: &str) -> Result<(), String> {
    if let Some(dir) = file.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    use std::os::unix::fs::OpenOptionsExt;
    let mut out = std::fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(file).map_err(|e| e.to_string())?;
    std::io::Write::write_all(&mut out, token.as_bytes()).map_err(|e| e.to_string())
}

#[cfg(test)]
pub mod fake {
    //! A host that answers from a script and records what it was asked.
    use super::*;
    use std::sync::Mutex;

    pub type Rule = Box<dyn Fn(&str, &str, &Body) -> Option<Reply> + Send + Sync>;

    pub struct FakeHost {
        pub rules: Vec<Rule>,
        pub seen: Mutex<Vec<(String, String, Body)>>,
    }

    /// A rule from a closure (the typed parameter drives the closure's signature).
    pub fn rule(f: impl Fn(&str, &str, &Body) -> Option<Reply> + Send + Sync + 'static) -> Rule {
        Box::new(f)
    }

    pub fn reply(status: u16, body: Value) -> Reply {
        Reply { status, content_type: "application/json".into(), body: serde_json::to_vec(&body).unwrap() }
    }

    impl FakeHost {
        pub fn new(rules: Vec<Rule>) -> FakeHost {
            FakeHost { rules, seen: Mutex::new(Vec::new()) }
        }
        pub fn requests(&self) -> Vec<(String, String, Body)> {
            self.seen.lock().unwrap().clone()
        }
    }

    impl Host for FakeHost {
        fn send(&self, method: &str, path: &str, body: Body, _timeout: Duration) -> Result<Reply, String> {
            self.seen.lock().unwrap().push((method.into(), path.into(), body.clone()));
            for rule in &self.rules {
                if let Some(r) = rule(method, path, &body) {
                    return Ok(r);
                }
            }
            Ok(reply(404, json!({})))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn multipart_has_one_file_field_and_a_safe_name() {
        let body = String::from_utf8(multipart("a\"b\r\n.txt", "text/plain", b"hello")).unwrap();
        assert!(body.contains("name=\"file\"; filename=\"ab.txt\""), "{body}");
        assert!(body.contains("\r\n\r\nhello\r\n--"));
        assert!(body.ends_with(&format!("--{BOUNDARY}--\r\n")));
    }

    #[test]
    fn token_files_are_per_client_name() {
        let support = Path::new("/s");
        assert_eq!(token_file(support, "Claude Desktop"), Path::new("/s/external-clients/claude-desktop.token"));
        assert_eq!(token_file(support, "///"), Path::new("/s/external-clients/client.token"));
    }

    /// Hosts per token: "" asks for a token and gets `erc_new`, a known token is approved, any
    /// other is unknown (revoked). Counts the requests for a new token.
    fn pairing_hosts(known: &'static str, asked: Arc<std::sync::atomic::AtomicUsize>) -> impl Fn(&str) -> Box<dyn Host> {
        use fake::{reply, rule, FakeHost};
        move |token: &str| -> Box<dyn Host> {
            let (token, asked) = (token.to_string(), asked.clone());
            Box::new(FakeHost::new(vec![rule(move |m, p, _| match (m, p) {
                ("POST", "/earendel/clients/request") => {
                    asked.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
                    Some(reply(201, json!({"client_id": "c1", "code": "ABC123", "token": "erc_new"})))
                }
                ("GET", "/earendel/clients/self") if token == known || token == "erc_new" => Some(reply(200, json!({"state": "approved"}))),
                ("GET", "/earendel/clients/self") => Some(reply(401, json!({"state": "unknown"}))),
                _ => None,
            })]))
        }
    }

    #[test]
    fn a_client_paired_by_hand_is_found_by_its_name_without_a_second_request() {
        let support = std::env::temp_dir().join(format!("earendel-pair-{}", crate::resident_model::io::uuid4_hex()));
        let asked = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let hosts = pairing_hosts("erc_new", asked.clone());
        // `mcp pair --name Cursor`, then the stdio server started with the same name.
        let paired = token_from(&token_file(&support, "Cursor"), "Cursor", "mcp", &hosts).unwrap();
        let stdio = token_from(&token_file(&support, "cursor"), "cursor", "mcp", &hosts).unwrap();
        assert_eq!((paired.as_str(), stdio.as_str()), ("erc_new", "erc_new"));
        assert_eq!(asked.load(std::sync::atomic::Ordering::SeqCst), 1, "one pairing request, not two");
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(token_file(&support, "Cursor")).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
        let _ = std::fs::remove_dir_all(&support);
    }

    #[test]
    fn a_revoked_saved_token_is_replaced_by_a_new_request() {
        let support = std::env::temp_dir().join(format!("earendel-pair-{}", crate::resident_model::io::uuid4_hex()));
        let file = token_file(&support, "Zed");
        save_token(&file, "erc_revoked").unwrap();
        let asked = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let token = token_from(&file, "Zed", "acp", &pairing_hosts("erc_other", asked.clone())).unwrap();
        assert_eq!(token, "erc_new");
        assert_eq!(asked.load(std::sync::atomic::Ordering::SeqCst), 1);
        assert_eq!(std::fs::read_to_string(&file).unwrap(), "erc_new");
        let _ = std::fs::remove_dir_all(&support);
    }

    #[test]
    fn the_host_address_must_be_loopback() {
        assert!(parse_host_addr("http://10.0.0.2:47321").is_err());
        assert!(parse_host_addr("localhost:47321").is_err(), "an address, not a name");
        assert_eq!(parse_host_addr("http://127.0.0.1:47399/").unwrap().port(), 47399);
        assert_eq!(parse_host_addr(DEFAULT_HOST).unwrap().port(), 47321);
    }
}
