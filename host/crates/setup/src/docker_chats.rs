//! The conversations of an install whose chat ran in Docker, brought into the chat in the app:
//! `earendel-setup docker-chats`.
//!
//! Earlier releases ran Open WebUI in Docker with Postgres (docker-compose.yml): its conversations
//! are Postgres files in Application Support/Earendel/data/postgres, which only Postgres reads, so
//! only with Docker running. When the app's own chat starts (mac-setup.sh `import_docker_chats`):
//! no such folder, nothing to do; Docker missing or not running, the window says where the
//! conversations are and that they come over by themselves at the first start with Docker open;
//! Docker running, the Postgres container is started if it was stopped (and stopped again after),
//! the conversations are read with a read-only query and given to the chat's own import
//! (`POST /api/v1/chats/import`, as the account `.env` names), and each conversation brought over
//! is remembered in `docker-chats-imported.json`, so a start that stops halfway goes on where it
//! was and none comes twice. The Docker data is never changed. What does not come over is said:
//! the files attached there and the documents' vectors (Qdrant) stay in the Docker install.

use crate::http::{self, Request};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// Which conversations came over already: `{"imported": [Docker chat ids], "complete": bool}`.
pub const MARKER: &str = "docker-chats-imported.json";
/// Conversations per import request.
const BATCH: usize = 25;

/// The read-only query: every conversation with what the chat's import takes.
/// Every column of each row (`to_jsonb`, as backup.sh reads them), so an older schema without
/// `meta`, `pinned` or `archived` still reads; what is missing takes the import's default.
const EXPORT_SQL: &str = "SELECT COALESCE(json_agg(to_jsonb(c) ORDER BY c.created_at), '[]'::json) FROM chat AS c;";

/// What a run found or did, as mac-setup.sh reads it (`docker-chats: <state> [count]`).
#[derive(Debug, Clone, PartialEq)]
pub enum Outcome {
    /// No conversations of a chat in Docker here, or all came over already.
    Nothing,
    Imported(usize),
    /// Docker Desktop is not on this Mac.
    DockerMissing,
    /// Docker is installed but not running.
    DockerStopped,
}

/// The Docker command line, by its path (tests give a fake one).
pub struct DockerCli(pub PathBuf);

impl DockerCli {
    /// Docker Desktop's command line where it installs it; `None` when it is not on this Mac.
    pub fn find() -> Option<DockerCli> {
        ["/usr/local/bin/docker", "/opt/homebrew/bin/docker", "/Applications/Docker.app/Contents/Resources/bin/docker"]
            .iter()
            .map(PathBuf::from)
            .find(|p| p.is_file())
            .map(DockerCli)
    }

    fn run(&self, args: &[&str], input: Option<&str>) -> Result<String, String> {
        let mut child = Command::new(&self.0)
            .args(args)
            .stdin(if input.is_some() { Stdio::piped() } else { Stdio::null() })
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("docker: {e}"))?;
        if let (Some(text), Some(mut stdin)) = (input, child.stdin.take()) {
            use std::io::Write;
            stdin.write_all(text.as_bytes()).map_err(|e| format!("docker: {e}"))?;
        }
        let out = child.wait_with_output().map_err(|e| format!("docker: {e}"))?;
        if out.status.success() {
            Ok(String::from_utf8_lossy(&out.stdout).into_owned())
        } else {
            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
            Err(if err.is_empty() { format!("docker {} failed", args.first().unwrap_or(&"")) } else { err })
        }
    }
}

/// The conversations of the chat in Docker, read-only. `Ok(None)`: Docker is not running.
fn export(docker: &DockerCli, support: &Path) -> Result<Option<Vec<Value>>, String> {
    if docker.run(&["info"], None).is_err() {
        return Ok(None);
    }
    let running = docker.run(&["inspect", "-f", "{{.State.Running}}", "earendel-postgres"], None);
    let started = match running.as_deref().map(str::trim) {
        Ok("true") => false,
        Ok(_) => {
            docker.run(&["start", "earendel-postgres"], None)?;
            true
        }
        // No container (removed): made again from the install's own compose file, Postgres only.
        Err(_) => {
            let compose = support.join("docker-compose.yml");
            let dir = support.to_string_lossy().into_owned();
            docker.run(&["compose", "--project-directory", &dir, "-f", &compose.to_string_lossy(), "up", "-d", "postgres"], None)?;
            true
        }
    };
    // Postgres reads its files before it answers: up to five minutes, while its container runs.
    let mut ready = false;
    for _ in 0..600 {
        if docker.run(&["exec", "earendel-postgres", "pg_isready", "-U", "earendel", "-d", "earendel"], None).is_ok() {
            ready = true;
            break;
        }
        let up = docker.run(&["inspect", "-f", "{{.State.Running}}", "earendel-postgres"], None).map(|s| s.trim() == "true").unwrap_or(false);
        if !up {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(500));
    }
    let rows = if ready {
        docker
            .run(&["exec", "-i", "earendel-postgres", "psql", "-U", "earendel", "-d", "earendel", "-v", "ON_ERROR_STOP=1", "-Atq"], Some(EXPORT_SQL))
            .and_then(|text| serde_json::from_str::<Value>(text.trim()).map_err(|e| format!("the conversations did not read as JSON: {e}")))
            .map(|v| v.as_array().cloned().unwrap_or_default())
    } else {
        Err("il database della versione precedente non si è avviato".to_string())
    };
    if started {
        let _ = docker.run(&["stop", "earendel-postgres"], None);
    }
    rows.map(Some)
}

fn marker(support: &Path) -> (Vec<String>, bool) {
    let v: Value = std::fs::read(support.join(MARKER)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null);
    let ids = v["imported"].as_array().map(|a| a.iter().filter_map(|i| i.as_str().map(String::from)).collect()).unwrap_or_default();
    (ids, v["complete"].as_bool().unwrap_or(false))
}

fn save_marker(support: &Path, ids: &[String], complete: bool) -> Result<(), String> {
    let path = support.join(MARKER);
    let partial = support.join(format!(".{MARKER}.partial"));
    std::fs::write(&partial, serde_json::to_vec_pretty(&json!({"imported": ids, "complete": complete})).unwrap_or_default()).map_err(|e| format!("{}: {e}", partial.display()))?;
    std::fs::rename(&partial, &path).map_err(|e| format!("{}: {e}", path.display()))
}

/// The chat's session for `.env`'s account: its sign-in, else the session made on this Mac.
fn session(chat_url: &str, support: &Path) -> Result<String, String> {
    let env = std::fs::read_to_string(support.join(".env")).unwrap_or_default();
    let get = |k: &str| env.lines().filter_map(|l| l.split_once('=')).filter(|(key, _)| key.trim() == k).map(|(_, v)| v.to_string()).last().unwrap_or_default();
    let body = json!({"email": get("WEBUI_ADMIN_EMAIL"), "password": get("WEBUI_ADMIN_PASSWORD")}).to_string().into_bytes();
    let req = Request {
        url: format!("{chat_url}/api/v1/auths/signin"),
        method: Some("POST".into()),
        data: Some(body),
        headers: vec![("Content-Type".into(), "application/json".into())],
        timeout: Some(30.0),
    };
    let signed = http::urlopen(&req).and_then(|mut r| r.read_all()).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok()).and_then(|v| v["token"].as_str().map(String::from));
    match signed.filter(|t| !t.is_empty()) {
        Some(token) => Ok(token),
        None => crate::session::mint_now(&support.join(".env"), &support.join("open-webui/webui.db")).map_err(|e| format!("non riesco a entrare nella chat ({e})")),
    }
}

/// One conversation as the chat's import takes it.
fn import_form(row: &Value) -> Value {
    let mut chat = if row["chat"].is_object() { row["chat"].clone() } else { json!({}) };
    if chat.get("title").is_none() {
        chat["title"] = row["title"].clone();
    }
    json!({
        "chat": chat,
        "meta": if row["meta"].is_object() { row["meta"].clone() } else { json!({}) },
        "pinned": row["pinned"].as_bool().unwrap_or(false),
        "archived": row["archived"].as_bool().unwrap_or(false),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "folder_id": Value::Null,
    })
}

/// Brings the conversations of the chat in Docker in `support` into the chat at `chat_url`.
pub fn run(support: &Path, chat_url: &str, docker: Option<&DockerCli>) -> Result<Outcome, String> {
    if !support.join("data/postgres/PG_VERSION").is_file() {
        return Ok(Outcome::Nothing);
    }
    let (mut done, complete) = marker(support);
    if complete {
        return Ok(Outcome::Nothing);
    }
    let Some(docker) = docker else { return Ok(Outcome::DockerMissing) };
    let Some(rows) = export(docker, support)? else { return Ok(Outcome::DockerStopped) };
    let todo: Vec<&Value> = rows.iter().filter(|r| r["id"].as_str().is_some_and(|id| !done.iter().any(|d| d == id))).collect();
    if todo.is_empty() {
        save_marker(support, &done, true)?;
        return Ok(Outcome::Nothing);
    }
    let token = session(chat_url, support)?;
    let mut imported = 0;
    for batch in todo.chunks(BATCH) {
        let body = json!({"chats": batch.iter().map(|r| import_form(r)).collect::<Vec<_>>()}).to_string().into_bytes();
        let req = Request {
            url: format!("{chat_url}/api/v1/chats/import"),
            method: Some("POST".into()),
            data: Some(body),
            headers: vec![("Content-Type".into(), "application/json".into()), ("Authorization".into(), format!("Bearer {token}"))],
            timeout: Some(300.0),
        };
        http::urlopen(&req).and_then(|mut r| r.read_all()).map_err(|e| format!("la chat non ha preso le conversazioni ({})", e.message))?;
        done.extend(batch.iter().filter_map(|r| r["id"].as_str().map(String::from)));
        imported += batch.len();
        save_marker(support, &done, false)?;
    }
    save_marker(support, &done, true)?;
    Ok(Outcome::Imported(imported))
}

fn support_dir() -> PathBuf {
    std::env::var_os("EARENDEL_ROOT")
        .filter(|r| !r.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join("Library/Application Support/Earendel"))
}

/// `earendel-setup docker-chats`: one line `docker-chats: nothing | imported N | docker-missing |
/// docker-stopped` (exit 0), or the reason on stderr (exit 1). `CHAT_URL` is the chat.
pub fn cli() -> i32 {
    let chat_url = std::env::var("CHAT_URL").unwrap_or_else(|_| "http://127.0.0.1:47321".into());
    match run(&support_dir(), chat_url.trim_end_matches('/'), DockerCli::find().as_ref()) {
        Ok(outcome) => {
            println!(
                "docker-chats: {}",
                match outcome {
                    Outcome::Nothing => "nothing".to_string(),
                    Outcome::Imported(n) => format!("imported {n}"),
                    Outcome::DockerMissing => "docker-missing".to_string(),
                    Outcome::DockerStopped => "docker-stopped".to_string(),
                }
            );
            0
        }
        Err(message) => {
            eprintln!("{message}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testing::{respond, FakeServer, TempDir};
    use std::os::unix::fs::PermissionsExt;

    /// A Docker install's leftovers: the Postgres folder, the compose file, .env.
    fn install(temp: &Path) -> PathBuf {
        let support = temp.join("Earendel");
        std::fs::create_dir_all(support.join("data/postgres")).unwrap();
        std::fs::write(support.join("data/postgres/PG_VERSION"), "16\n").unwrap();
        std::fs::write(support.join("docker-compose.yml"), "name: earendel\n").unwrap();
        std::fs::write(support.join(".env"), "WEBUI_SECRET_KEY=k\nWEBUI_ADMIN_EMAIL=a@earendel.local\nWEBUI_ADMIN_PASSWORD=pw\n").unwrap();
        support
    }

    /// A fake `docker`: `info` answers when `running` exists; the container's state is in `state`;
    /// psql prints `chats.json`; every call is logged.
    fn fake_docker(temp: &Path, rows: &Value) -> DockerCli {
        std::fs::write(temp.join("chats.json"), rows.to_string()).unwrap();
        std::fs::write(temp.join("state"), "false\n").unwrap();
        let t = temp.display();
        let script = format!(
            "#!/bin/sh\necho \"$*\" >> {t}/calls\ncase \"$1\" in\n  info) [ -f {t}/running ] ;;\n  inspect) cat {t}/state ;;\n  start) echo true > {t}/state ;;\n  stop) echo false > {t}/state ;;\n  exec) if [ \"$2\" = -i ]; then cat > {t}/query; cat {t}/chats.json; fi ;;\n  *) exit 9 ;;\nesac\n"
        );
        let path = temp.join("docker");
        std::fs::write(&path, script).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
        DockerCli(path)
    }

    fn rows(n: usize) -> Value {
        Value::Array((0..n).map(|i| json!({"id": format!("d-{i}"), "title": format!("Chat {i}"), "chat": {"history": {"messages": {}}},
                                           "meta": {}, "pinned": i == 0, "archived": false, "created_at": 1_700_000_000 + i, "updated_at": 1_700_000_100 + i})).collect())
    }

    fn chat_server() -> FakeServer {
        FakeServer::start(|seen, stream| match seen.path.as_str() {
            "/api/v1/auths/signin" => respond(stream, 200, b"{\"token\": \"t-1\"}"),
            "/api/v1/chats/import" => respond(stream, 200, b"[]"),
            _ => respond(stream, 404, b"{}"),
        })
    }

    #[test]
    fn no_docker_install_is_nothing_to_do() {
        let temp = TempDir::new("docker-chats-none");
        assert_eq!(run(temp.path(), "http://127.0.0.1:9", None), Ok(Outcome::Nothing));
    }

    /// The conversations are only readable with Docker: without it the window says so, nothing is
    /// changed and nothing is remembered as done.
    #[test]
    fn without_docker_running_it_says_where_they_are_and_changes_nothing() {
        let temp = TempDir::new("docker-chats-stopped");
        let support = install(temp.path());
        assert_eq!(run(&support, "http://127.0.0.1:9", None), Ok(Outcome::DockerMissing));
        let docker = fake_docker(temp.path(), &rows(2));
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker)), Ok(Outcome::DockerStopped));
        assert!(!support.join(MARKER).exists());
        let calls = std::fs::read_to_string(temp.path().join("calls")).unwrap();
        assert_eq!(calls.trim(), "info", "nothing but the question whether Docker runs");
    }

    /// Docker running: the stopped Postgres container is started, read with the read-only query,
    /// stopped again; every conversation goes to the chat's import as .env's account, with its title,
    /// dates, pin and archive; a second start brings nothing twice.
    #[test]
    fn with_docker_running_every_conversation_comes_over_once() {
        let temp = TempDir::new("docker-chats-run");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(30));
        std::fs::write(temp.path().join("running"), "").unwrap();
        let chat = chat_server();
        assert_eq!(run(&support, &chat.url, Some(&docker)), Ok(Outcome::Imported(30)));
        let query = std::fs::read_to_string(temp.path().join("query")).unwrap();
        let upper = query.to_uppercase();
        assert!(query.trim_start().starts_with("SELECT") && ["INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "].iter().all(|w| !upper.contains(w)), "{query}");
        let calls = std::fs::read_to_string(temp.path().join("calls")).unwrap();
        assert!(calls.contains("start earendel-postgres") && calls.trim_end().ends_with("stop earendel-postgres"), "{calls}");
        let imports: Vec<Value> = chat.requests().iter().filter(|r| r.path == "/api/v1/chats/import").map(|r| {
            assert_eq!(r.header("Authorization"), Some("Bearer t-1"));
            r.json()
        }).collect();
        assert_eq!(imports.len(), 2, "in batches");
        let first = &imports[0]["chats"][0];
        assert_eq!(first["chat"]["title"], "Chat 0");
        assert_eq!((first["pinned"].clone(), first["created_at"].clone(), first["folder_id"].clone()), (json!(true), json!(1_700_000_000), Value::Null));
        let sent: usize = imports.iter().map(|b| b["chats"].as_array().unwrap().len()).sum();
        assert_eq!(sent, 30);
        assert_eq!(marker(&support), ((0..30).map(|i| format!("d-{i}")).collect(), true));
        // The next start: nothing, and Docker is not even asked.
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        assert_eq!(run(&support, &chat.url, Some(&docker)), Ok(Outcome::Nothing));
        assert!(!temp.path().join("calls").exists());
    }

    /// A start that stopped halfway (the chat refused a batch): the next one brings only the rest.
    #[test]
    fn a_run_that_stops_halfway_goes_on_where_it_was() {
        let temp = TempDir::new("docker-chats-half");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(30));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::write(temp.path().join("state"), "true\n").unwrap();
        let refusing = FakeServer::start(|seen, stream| match seen.path.as_str() {
            "/api/v1/auths/signin" => respond(stream, 200, b"{\"token\": \"t\"}"),
            "/api/v1/chats/import" if seen.json()["chats"][0]["chat"]["title"] == "Chat 25" => respond(stream, 500, b"{\"detail\": \"busy\"}"),
            "/api/v1/chats/import" => respond(stream, 200, b"[]"),
            _ => respond(stream, 404, b"{}"),
        });
        let error = run(&support, &refusing.url, Some(&docker)).unwrap_err();
        assert!(error.starts_with("la chat non ha preso le conversazioni"), "{error}");
        assert_eq!(marker(&support), ((0..25).map(|i| format!("d-{i}")).collect(), false));
        let calls = std::fs::read_to_string(temp.path().join("calls")).unwrap();
        assert!(!calls.contains("stop earendel-postgres") && !calls.contains("start earendel-postgres"), "a running container is left running: {calls}");
        let chat = chat_server();
        assert_eq!(run(&support, &chat.url, Some(&docker)), Ok(Outcome::Imported(5)));
        let sent: Vec<Value> = chat.requests().iter().filter(|r| r.path == "/api/v1/chats/import").map(|r| r.json()).collect();
        assert_eq!(sent[0]["chats"][0]["chat"]["title"], "Chat 25");
    }
}
