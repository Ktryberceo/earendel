//! MCP's streamable HTTP transport, loopback only: `earendel-host mcp --http 127.0.0.1:47330`.
//!
//! One endpoint, `POST /mcp`, one JSON-RPC message per request (MCP 2025-06-18 and 2025-11-25),
//! answered as `application/json`; notifications and responses get `202 Accepted`. The server
//! sends no requests of its own, so `GET` (a server stream) and `DELETE` (a session end) answer
//! `405`, and there is no `Mcp-Session-Id`: every request stands alone.
//!
//! Who may call: a peer on this Mac (the socket is bound to a loopback address and other peers
//! are refused), from a page of this Mac or no page at all (`Origin`, against DNS rebinding), with
//! `Authorization: Bearer erc_…`, a client token the person approved in the app
//! (`earendel-host mcp pair --name …` gets one). Every request asks the host whether its token
//! is approved, so revoking it in the app stops the next request.

use super::backend::{host_addr, Body, Host, HostApi};
use super::clients::client_token;
use super::http::{self, Request};
use super::mcp_tools::ArcTools;
use crate::language::{tr, trf};
use crate::mcp::{Server, SUPPORTED};
use serde_json::{json, Value};
use std::io::BufReader;
use std::net::{SocketAddr, TcpListener};
use std::sync::Arc;
use std::time::Duration;

pub const DEFAULT_ADDR: &str = "127.0.0.1:47330";
pub const PATH: &str = "/mcp";

/// An `Origin` the server accepts: none (a native client), or a page served from this Mac.
pub fn origin_ok(origin: Option<&str>) -> bool {
    let Some(origin) = origin else { return true };
    let rest = origin.strip_prefix("http://").or_else(|| origin.strip_prefix("https://")).unwrap_or("");
    let host = rest.split('/').next().unwrap_or("");
    let name = if host.starts_with('[') { host.split(']').next().map(|h| format!("{h}]")).unwrap_or_default() } else { host.split(':').next().unwrap_or("").to_string() };
    matches!(name.as_str(), "127.0.0.1" | "localhost" | "[::1]")
}

/// Whether a token is approved, asked of the host (`GET /earendel/clients/self`).
pub trait Approvals: Send + Sync {
    fn approved(&self, token: &str) -> Result<bool, String>;
    /// The Arc tools acting with `token`.
    fn tools(&self, token: &str) -> ArcTools;
}

pub struct HostApprovals {
    pub addr: SocketAddr,
}

impl Approvals for HostApprovals {
    fn approved(&self, token: &str) -> Result<bool, String> {
        let api = HostApi { addr: self.addr, token: token.to_string() };
        let reply = api.send("GET", "/earendel/clients/self", Body::None, Duration::from_secs(5))?;
        Ok(reply.ok() && reply.json().get("state").and_then(Value::as_str) == Some("approved"))
    }
    fn tools(&self, token: &str) -> ArcTools {
        ArcTools::new(Arc::new(HostApi { addr: self.addr, token: token.to_string() }))
    }
}

fn json_reply(status: u16, body: &Value) -> (u16, Vec<(&'static str, String)>, Vec<u8>) {
    (status, vec![("Content-Type", "application/json".into())], serde_json::to_vec(body).unwrap_or_default())
}

/// One HTTP request → (status, headers, body). `arc`: whether the Arc tools are offered.
pub fn respond(server: &Server, approvals: &dyn Approvals, req: &Request, arc: bool) -> (u16, Vec<(&'static str, String)>, Vec<u8>) {
    if !origin_ok(req.header("origin")) {
        return json_reply(403, &json!({"error": "origin not allowed"}));
    }
    let path = req.path.split('?').next().unwrap_or("");
    if path != PATH {
        return json_reply(404, &json!({"error": "the MCP endpoint is /mcp"}));
    }
    if req.method != "POST" {
        return (405, vec![("Allow", "POST".into())], Vec::new());
    }
    if let Some(version) = req.header("mcp-protocol-version") {
        if !SUPPORTED.contains(&version) {
            return json_reply(400, &json!({"error": format!("unsupported MCP-Protocol-Version {version}")}));
        }
    }
    let Some(token) = req.header("authorization").and_then(client_token).map(str::to_string) else {
        return json_reply(401, &json!({"error": "a client token is required: run `earendel-host mcp pair --name <client>` and approve it in Earendel"}));
    };
    match approvals.approved(&token) {
        Ok(true) => {}
        Ok(false) => return json_reply(401, &json!({"error": "this client is not approved: approve it in Earendel, menu Earendel › App collegate"})),
        Err(e) => return json_reply(503, &json!({"error": e})),
    }
    if !req.header("content-type").unwrap_or("").starts_with("application/json") {
        return json_reply(415, &json!({"error": "Content-Type must be application/json"}));
    }
    let message: Value = match serde_json::from_slice(&req.body) {
        Ok(v) => v,
        Err(_) => return json_reply(400, &json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32700, "message": "parse error"}})),
    };
    if !message.is_object() {
        return json_reply(400, &json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32600, "message": "one JSON-RPC message per request"}}));
    }
    if message.get("method").is_none() && (message.get("result").is_some() || message.get("error").is_some()) {
        return (202, Vec::new(), Vec::new()); // a response to the server: it sends no requests, nothing to do
    }
    let tools = arc.then(|| approvals.tools(&token));
    match server.handle_with(&message, tools.as_ref()) {
        Some(response) => json_reply(200, &response),
        None => (202, Vec::new(), Vec::new()),
    }
}

/// Serves until the process ends; one thread per connection.
pub fn main(server: Server, addr: &str, arc: bool) -> i32 {
    let addr: SocketAddr = match addr.parse() {
        Ok(a) if http::is_loopback(&a) => a,
        _ => {
            eprintln!("earendel-host mcp: --http needs a loopback address such as {DEFAULT_ADDR}");
            return 2;
        }
    };
    let host = match host_addr() {
        Ok(h) => h,
        Err(e) => {
            eprintln!("earendel-host mcp: {e}");
            return 2;
        }
    };
    let listener = match TcpListener::bind(addr) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("earendel-host mcp: cannot listen on {addr}: {e}");
            return 1;
        }
    };
    eprintln!("[earendel-host] MCP over HTTP on http://{addr}{PATH}");
    let server = Arc::new(server);
    let approvals: Arc<dyn Approvals> = Arc::new(HostApprovals { addr: host });
    for stream in listener.incoming().flatten() {
        let peer_ok = stream.peer_addr().map(|p| http::is_loopback(&p)).unwrap_or(false);
        if !peer_ok {
            continue;
        }
        let (server, approvals) = (server.clone(), approvals.clone());
        std::thread::spawn(move || {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));
            let Ok(mut writer) = stream.try_clone() else { return };
            let mut reader = BufReader::new(stream);
            let (status, headers, body) = match http::read_request(&mut reader) {
                Ok(req) => respond(&server, approvals.as_ref(), &req, arc),
                Err(_) => json_reply(400, &json!({"error": "bad request"})),
            };
            let _ = http::write_response(&mut writer, status, &headers, &body);
        });
    }
    0
}

/// `earendel-host mcp pair --name NAME`: asks the app for a token for an HTTP client, prints it,
/// and waits (up to ten minutes) for the person to approve it in the app.
pub fn pair(args: &[String]) -> i32 {
    let mut name = None;
    let mut rest = args.iter();
    while let Some(arg) = rest.next() {
        match arg.as_str() {
            "--name" => name = rest.next().cloned(),
            other => {
                eprintln!("earendel-host mcp pair: unknown argument {other}");
                return 2;
            }
        }
    }
    let Some(name) = name.as_deref().and_then(super::clients::clean_name) else {
        eprintln!("usage: earendel-host mcp pair --name \"Cursor\"");
        return 2;
    };
    let addr = match host_addr() {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    // The token is saved where `earendel-host mcp --name <name>` reads it, so a stdio client
    // configured with that name uses this pairing instead of asking again.
    let host = |token: &str| -> Box<dyn super::backend::Host> { Box::new(HostApi { addr, token: token.to_string() }) };
    let token = match super::backend::token_from(&super::backend::token_file(&super::support_dir(), &name), &name, "mcp", &host) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("{e}");
            return 1;
        }
    };
    let code = super::clients::pairing_code(&token);
    let exe = std::env::current_exe().map(|p| p.display().to_string()).unwrap_or_else(|_| "/Applications/Earendel.app/Contents/Resources/earendel-host".into());
    println!("{token}");
    eprintln!("{}", snippets(&exe, &name, &token));
    eprintln!("{}", trf!("Approva \"{}\" in Earendel quando lo chiede, se il codice è {}; attendo…", name, code));
    let approvals = HostApprovals { addr };
    for _ in 0..300 {
        if approvals.approved(&token).unwrap_or(false) {
            eprintln!("{}", tr("Approvato."));
            return 0;
        }
        std::thread::sleep(Duration::from_secs(2));
    }
    eprintln!("{}", tr("Non ancora approvato: il token funzionerà quando lo approvi."));
    3
}

/// What `mcp pair` prints: the client's configuration with this pairing, stdio and HTTP.
pub fn snippets(exe: &str, name: &str, token: &str) -> String {
    let stdio = json!({"mcpServers": {"earendel": {"command": exe, "args": ["mcp", "--name", name]}}});
    let http = json!({"mcpServers": {"earendel": {"url": "http://127.0.0.1:47330/mcp", "headers": {"Authorization": format!("Bearer {token}")}}}});
    trf!(
        "Configurazione stdio (il token è già salvato per \"{}\"):\n{}\n\nOppure HTTP (con `{} mcp --http 127.0.0.1:47330` avviato):\n{}",
        name,
        serde_json::to_string_pretty(&stdio).unwrap_or_default(),
        exe,
        serde_json::to_string_pretty(&http).unwrap_or_default()
    )
}

#[cfg(test)]
mod tests {
    use super::super::backend::fake::{reply, rule, FakeHost};
    use super::*;
    use crate::mcp::{Builds, JobOutcome, Progress, Runner};
    use std::path::Path;

    struct NoJob;
    impl Runner for NoJob {
        fn run(&self, _: &str, _: &str, _: &Path, _: &str, _: Progress) -> JobOutcome {
            Ok(json!({"ok": false}))
        }
    }

    struct Fixed {
        approved: bool,
        host: Arc<FakeHost>,
    }
    impl Approvals for Fixed {
        fn approved(&self, token: &str) -> Result<bool, String> {
            Ok(self.approved && token == "erc_good")
        }
        fn tools(&self, _token: &str) -> ArcTools {
            ArcTools::new(self.host.clone())
        }
    }

    fn post(body: &str, headers: &[(&str, &str)]) -> Request {
        let mut h: Vec<(String, String)> = vec![("content-type".into(), "application/json".into())];
        h.extend(headers.iter().map(|(k, v)| (k.to_string(), v.to_string())));
        Request { method: "POST".into(), path: PATH.into(), headers: h, body: body.as_bytes().to_vec() }
    }

    fn server() -> Server {
        Server::new(Builds::new(Arc::new(NoJob), Some("/tmp/earendel-mcp-http"), Some("m")))
    }

    #[test]
    fn requests_need_this_mac_an_approved_token_and_json() {
        let host = Arc::new(FakeHost::new(vec![rule(|m, p, _| (m == "GET" && p == "/earendel/agents").then(|| reply(200, json!({"agents": []}))))]));
        let ok = Fixed { approved: true, host: host.clone() };
        let srv = server();
        let ping = r#"{"jsonrpc":"2.0","id":1,"method":"ping"}"#;
        let auth = ("authorization", "Bearer erc_good");
        assert_eq!(respond(&srv, &ok, &post(ping, &[auth]), true).0, 200);
        assert_eq!(respond(&srv, &ok, &post(ping, &[]), true).0, 401, "no token");
        assert_eq!(respond(&srv, &ok, &post(ping, &[("authorization", "Bearer erc_bad")]), true).0, 401);
        assert_eq!(respond(&srv, &Fixed { approved: false, host: host.clone() }, &post(ping, &[auth]), true).0, 401, "pending");
        assert_eq!(respond(&srv, &ok, &post(ping, &[auth, ("origin", "https://evil.example")]), true).0, 403);
        assert_eq!(respond(&srv, &ok, &post(ping, &[auth, ("origin", "http://localhost:5173")]), true).0, 200);
        assert_eq!(respond(&srv, &ok, &post(ping, &[auth, ("mcp-protocol-version", "1999-01-01")]), true).0, 400);
        let mut get = post("", &[auth]);
        get.method = "GET".into();
        assert_eq!(respond(&srv, &ok, &get, true).0, 405);
        let mut other = post(ping, &[auth]);
        other.path = "/other".into();
        assert_eq!(respond(&srv, &ok, &other, true).0, 404);
        let note = r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#;
        assert_eq!(respond(&srv, &ok, &post(note, &[auth]), true).0, 202);
        assert_eq!(respond(&srv, &ok, &post(r#"{"jsonrpc":"2.0","id":9,"result":{}}"#, &[auth]), true).0, 202, "a response");
        assert_eq!(respond(&srv, &ok, &post("[1]", &[auth]), true).0, 400, "no batches");
        let call = r#"{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"agents_status","arguments":{}}}"#;
        let (status, _, body) = respond(&srv, &ok, &post(call, &[auth]), true);
        let body: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!((status, body["result"]["isError"].clone()), (200, json!(false)));
        // The Arc tools act with the request's own token; builds-only leaves them out.
        let list = r#"{"jsonrpc":"2.0","id":3,"method":"tools/list"}"#;
        let (_, _, body) = respond(&srv, &ok, &post(list, &[auth]), false);
        assert_eq!(serde_json::from_slice::<Value>(&body).unwrap()["result"]["tools"].as_array().unwrap().len(), 2);
    }

    #[test]
    fn origins_of_this_mac_only() {
        assert!(origin_ok(None));
        assert!(origin_ok(Some("http://127.0.0.1:3000")) && origin_ok(Some("http://[::1]:80")) && origin_ok(Some("http://localhost")));
        assert!(!origin_ok(Some("http://localhost.evil.com")) && !origin_ok(Some("http://127.0.0.1.nip.io")) && !origin_ok(Some("null")));
    }

    #[test]
    fn pair_prints_a_stdio_config_that_finds_the_saved_token() {
        let text = snippets("/A/earendel-host", "Claude Desktop", "erc_x");
        let stdio: Value = serde_json::from_str(text.split("\n\n").next().unwrap().split_once('\n').unwrap().1).unwrap();
        assert_eq!(stdio["mcpServers"]["earendel"]["args"], json!(["mcp", "--name", "Claude Desktop"]));
        assert_eq!(stdio["mcpServers"]["earendel"]["command"], json!("/A/earendel-host"));
        assert!(!text.split("\n\n").next().unwrap().contains("erc_x"), "stdio reads the saved token; it is not pasted");
        assert!(text.contains("\"Authorization\": \"Bearer erc_x\""), "{text}");
    }
}
