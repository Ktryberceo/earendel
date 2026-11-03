//! Test tooling only (not built into the app: build-mac-app.sh names its binaries): the host's real
//! `POST /earendel/tables` (tables_route.rs) and its real chat routing (chat_agent::route_request)
//! on a local port, so `tests/test_big_tables_end_to_end.py` drives an attached table through the
//! chat filter, the chat's tools, the routing and the table engine without a model.
//!
//!   earendel-tables-check <uploads folder> <key>
//! prints `port N` once listening on 127.0.0.1. Routes:
//! - `POST /earendel/tables`: exactly the host's handler (local key, uploads folder only);
//! - `POST /route` `{"body", "history"?, "classifier"}`: route_request on the chat request `body`
//!   with a classifier that answers `classifier` (`run_command`, `start_project` or `reply`), as a
//!   model might; the answer is the route the host would take.

use earendel_host::chat_agent::{route_request, AgentError, ModelStream, StreamError};
use earendel_host::web_search::Caller;
use serde_json::{json, Map, Value};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::path::PathBuf;

struct NoModel;

impl ModelStream for NoModel {
    fn start(&mut self, _payload: &Value, _timeout: f64) -> Result<(), StreamError> {
        Err(StreamError::Os("no model in the check".into()))
    }
    fn next_chunk(&mut self) -> Result<Option<Value>, StreamError> {
        Ok(None)
    }
}

fn action(classifier: &str) -> Value {
    let mut out = Map::new();
    let route = match classifier {
        "run_command" => "command",
        "start_project" => "develop",
        _ => "chat",
    };
    for (key, value) in [("route", json!(route)), ("runtime", Value::Null), ("graphical", json!(false)), ("desktop", json!(false)),
                         ("file_format", json!("")), ("task", json!("analizza il file"))] {
        out.insert(key.into(), value);
    }
    if route == "command" {
        out.insert("command".into(), json!("python3 in/analisi.py"));
    }
    if route == "chat" {
        out.insert("reply".into(), json!("answer"));
    }
    Value::Object(out)
}

fn route(request: &Value) -> Value {
    let mut body = request["body"].clone();
    let history = request.get("history").cloned();
    let classifier = request["classifier"].as_str().unwrap_or("reply").to_string();
    let mut asked = 0;
    let mut decide = |_: Value, _: bool| -> Result<Value, AgentError> {
        asked += 1;
        Ok(action(&classifier))
    };
    let mut routes = earendel_core::developer_intent::Routes::new();
    match route_request(&mut body, false, history.as_ref(), Some(&mut decide), &mut routes, None, &mut NoModel) {
        Ok(Some(route)) => json!({"route": route, "classifier_asked": asked}),
        Ok(None) => json!({"route": null, "classifier_asked": asked}),
        Err(e) => json!({"error": format!("{e:?}")}),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let (uploads, key) = match args.as_slice() {
        [_, uploads, key] => (PathBuf::from(uploads), key.clone()),
        _ => {
            eprintln!("usage: earendel-tables-check <uploads folder> <key>");
            std::process::exit(2);
        }
    };
    let listener = TcpListener::bind("127.0.0.1:0").expect("bind");
    println!("port {}", listener.local_addr().expect("addr").port());
    std::io::stdout().flush().ok();
    for stream in listener.incoming().flatten() {
        let mut reader = BufReader::new(stream.try_clone().expect("clone"));
        let mut line = String::new();
        if reader.read_line(&mut line).is_err() {
            continue;
        }
        let mut parts = line.split_whitespace();
        let (method, path) = (parts.next().unwrap_or("").to_string(), parts.next().unwrap_or("").to_string());
        let mut caller = Caller::default();
        let mut length = 0usize;
        loop {
            let mut header = String::new();
            if reader.read_line(&mut header).is_err() || header.trim().is_empty() {
                break;
            }
            let (name, value) = header.split_once(':').map(|(n, v)| (n.trim().to_ascii_lowercase(), v.trim().to_string())).unwrap_or_default();
            match name.as_str() {
                "content-length" => length = value.parse().unwrap_or(0),
                "host" => caller.host = value,
                "origin" => caller.origin = value,
                "sec-fetch-site" => caller.fetch_site = value,
                "authorization" => caller.authorization = value,
                _ => {}
            }
        }
        let mut body = vec![0u8; length];
        let _ = reader.read_exact(&mut body);
        let (code, answer) = match path.as_str() {
            earendel_host::tables_route::ROUTE => earendel_host::tables_route::answer(&method, &body, &caller, Some(&key), &uploads),
            "/route" => (200, route(&serde_json::from_slice(&body).unwrap_or(Value::Null)).to_string()),
            _ => (404, "{}".to_string()),
        };
        let mut out = stream;
        let _ = write!(out, "HTTP/1.1 {code} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{answer}", answer.len());
    }
}
