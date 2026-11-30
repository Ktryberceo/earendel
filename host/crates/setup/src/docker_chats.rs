//! The one-time upgrade of an install whose chat ran in Docker: `earendel-setup docker-chats`.
//!
//! Releases before 0.3.1 ran Open WebUI in Docker with Postgres: its conversations are Postgres
//! files in Application Support/Earendel/data/postgres, which only Postgres reads, so only with
//! Docker running. The chat now runs inside the app; this brings those conversations over once and
//! then turns off the old chat container so it never takes the chat's port again.
//!
//! - No such folder: nothing to do, Docker is never asked.
//! - Docker missing or not running: the window says where the conversations are and offers to bring
//!   them over once Docker is open (mac-setup.sh `import_docker_chats`, EarendelWindow
//!   `offerDockerChats`). Nothing is changed and nothing is lost.
//! - Docker running: the conversations are read from the running `earendel-postgres` with a
//!   read-only query (`docker exec … psql`) and given to the chat's own import
//!   (`POST /api/v1/chats/import`, as the account `.env` names); each conversation brought over is
//!   remembered in `docker-chats-imported.json`, so a start that stops halfway goes on where it was
//!   and none comes twice. Postgres is only read: never started, stopped, made again or removed (a
//!   stopped one is said, in one sentence).
//! - Only after every conversation came over, the old chat container `earendel-open-webui`, and no
//!   other, is turned off: `docker update --restart=no earendel-open-webui`, then
//!   `docker stop earendel-open-webui` (founder decision 2026-11-29). Postgres, Qdrant and SearXNG
//!   containers and every volume are never named. A refused step is tried again at the next start
//!   ([`Mode::BeforeChat`], before the chat waits for its port), the import is never repeated.
//! - First start after the upgrade with Docker open: the old chat container usually holds the
//!   chat's port. Before the chat starts ([`Mode::BeforeChat`]) it is stopped, stop only; the import
//!   then reads Postgres, and only after it succeeded the restart policy is turned off. A failed
//!   import leaves it stopped for this session with its policy untouched; the next start tries again.
//!
//! What does not come over is said: the files attached there and the documents' vectors (Qdrant)
//! stay in the Docker install's folder.

use crate::http::{self, Request};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

/// What came over: `{"imported": [Docker chat ids], "complete": bool, "retired": bool}`.
pub const MARKER: &str = "docker-chats-imported.json";
/// The only container this upgrade changes: the old chat.
pub const OLD_CHAT: &str = "earendel-open-webui";
/// The chat's port, which the old chat container published too.
const CHAT_PORT: u16 = 47322;
/// The old chat's database: only read, while it runs.
const DATABASE: &str = "earendel-postgres";
/// Conversations per import request.
const BATCH: usize = 25;

/// The read-only query: every conversation with what the chat's import takes.
/// Every column of each row (`to_jsonb`), so an older schema without `meta`, `pinned` or
/// `archived` still reads; what is missing takes the import's default.
const EXPORT_SQL: &str = "SELECT COALESCE(json_agg(to_jsonb(c) ORDER BY c.created_at), '[]'::json) FROM chat AS c;";

/// What a run found or did, as mac-setup.sh and the window read it (`docker-chats: <state> [count]`).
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

/// What a run may do.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Mode {
    /// Bring the conversations over (the chat must be up), then turn off the old chat.
    Import,
    /// Before the chat starts (`docker-chats before-chat`): conversations still to come, the old
    /// chat is stopped if it holds the chat's port (stop only); all came over already, it is
    /// turned off. Says nothing to the person (Docker off: the old container holds no port).
    BeforeChat,
}

/// The Docker command line, by its path (tests give a fake one that records its arguments).
pub struct DockerCli {
    path: PathBuf,
    /// How long a database that does not run or answer yet is waited for (Docker just opened
    /// starts its containers by itself): 15 s, so a start with Postgres stopped on purpose is not
    /// held up for long.
    patience: Duration,
}

impl DockerCli {
    pub fn at(path: PathBuf, patience: Duration) -> DockerCli {
        DockerCli { path, patience }
    }

    /// Docker Desktop's command line where it installs it; `None` when it is not on this Mac.
    pub fn find() -> Option<DockerCli> {
        ["/usr/local/bin/docker", "/opt/homebrew/bin/docker", "/Applications/Docker.app/Contents/Resources/bin/docker"]
            .iter()
            .map(PathBuf::from)
            .find(|p| p.is_file())
            .map(|p| DockerCli::at(p, Duration::from_secs(15)))
    }

    fn run(&self, args: &[&str], input: Option<&str>) -> Result<String, String> {
        let path = self.path.to_str().ok_or("docker: invalid executable path")?;
        let command: Vec<_> = std::iter::once(path).chain(args.iter().copied()).collect();
        // An info/inspect/control call that never answers must not keep the startup screen
        // open. The SQL export can legitimately take much longer on a large chat archive.
        let timeout = input.is_none().then(|| self.patience.as_secs_f64());
        let out = earendel_host::resident_model::io::native_run(&command, Some(input.unwrap_or_default().as_bytes()), true, timeout)
            .map_err(|e| format!("docker: {}", e.message))?;
        if out.returncode == 0 {
            Ok(String::from_utf8_lossy(&out.stdout).into_owned())
        } else {
            let err = String::from_utf8_lossy(&out.stderr).trim().to_string();
            Err(if err.is_empty() { format!("docker {} failed", args.first().unwrap_or(&"")) } else { err })
        }
    }

    fn running(&self) -> bool {
        self.run(&["info"], None).is_ok()
    }
}

/// The conversations of the chat in Docker, read-only from the running database. A database that
/// does not run is waited for a while (Docker starts it by itself), never started.
fn export(docker: &DockerCli) -> Result<Vec<Value>, String> {
    let deadline = Instant::now() + docker.patience;
    loop {
        match docker.run(&["inspect", "-f", "{{.State.Running}}", DATABASE], None) {
            Err(_) => return Err(format!("il database della versione precedente (il contenitore {DATABASE}) non è più in Docker")),
            Ok(state) if state.trim() == "true" && docker.run(&["exec", DATABASE, "pg_isready", "-U", "earendel", "-d", "earendel"], None).is_ok() => break,
            Ok(_) if Instant::now() >= deadline => {
                return Err(format!("il database della versione precedente (il contenitore {DATABASE}) non è acceso: avvialo da Docker Desktop e riapri Earendel"))
            }
            Ok(_) => std::thread::sleep(Duration::from_millis(250)),
        }
    }
    docker
        .run(&["exec", "-i", DATABASE, "psql", "-U", "earendel", "-d", "earendel", "-v", "ON_ERROR_STOP=1", "-Atq"], Some(EXPORT_SQL))
        .and_then(|text| serde_json::from_str::<Value>(text.trim()).map_err(|e| format!("the conversations did not read as JSON: {e}")))
        .map(|v| v.as_array().cloned().unwrap_or_default())
}

fn refused(e: String) -> String {
    format!("non riesco a spegnere la vecchia chat in Docker ({OLD_CHAT}): {e}")
}

/// The old chat container: automatic restart off, then stopped if it runs. Absent: nothing to do.
/// A refused step stops here (never a stop after a refused restart change).
fn retire(docker: &DockerCli) -> Result<(), String> {
    let Ok(state) = docker.run(&["inspect", "-f", "{{.State.Running}}", OLD_CHAT], None) else { return Ok(()) };
    docker.run(&["update", "--restart=no", OLD_CHAT], None).map_err(refused)?;
    if state.trim() == "true" {
        docker.run(&["stop", OLD_CHAT], None).map_err(refused)?;
    }
    Ok(())
}

/// Before the chat starts, while the conversations have not all come over: the old chat container,
/// when it holds the chat's port (Docker Desktop restarts it by itself), is stopped so the chat can
/// start; stop only, its restart policy and volumes untouched (founder decision 2026-11-29). The
/// import reads Postgres, not that container. Not on the port (or not running): left alone.
fn free_chat_port(docker: &DockerCli) -> Result<(), String> {
    let published = docker.run(&["port", OLD_CHAT, "8080/tcp"], None).unwrap_or_default();
    if published.lines().any(|l| l.trim().ends_with(&format!(":{CHAT_PORT}"))) {
        docker.run(&["stop", OLD_CHAT], None).map_err(refused)?;
    }
    Ok(())
}

#[derive(Debug, Clone, PartialEq, Default)]
struct Marker {
    imported: Vec<String>,
    complete: bool,
    retired: bool,
}

fn marker(support: &Path) -> Marker {
    let v: Value = std::fs::read(support.join(MARKER)).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or(Value::Null);
    Marker {
        imported: v["imported"].as_array().map(|a| a.iter().filter_map(|i| i.as_str().map(String::from)).collect()).unwrap_or_default(),
        complete: v["complete"].as_bool().unwrap_or(false),
        retired: v["retired"].as_bool().unwrap_or(false),
    }
}

fn save_marker(support: &Path, m: &Marker) -> Result<(), String> {
    let path = support.join(MARKER);
    let partial = support.join(format!(".{MARKER}.partial"));
    let body = json!({"imported": m.imported, "complete": m.complete, "retired": m.retired});
    std::fs::write(&partial, serde_json::to_vec_pretty(&body).unwrap_or_default()).map_err(|e| format!("{}: {e}", partial.display()))?;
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

/// Brings the conversations of the chat in Docker in `support` into the chat at `chat_url`
/// ([`Mode::Import`]), then turns off the old chat container. [`Mode::BeforeChat`], before the chat
/// starts: stops the old chat when it holds the chat's port while conversations are still to come,
/// or turns it off when they all came over already.
pub fn run(support: &Path, chat_url: &str, docker: Option<&DockerCli>, mode: Mode) -> Result<Outcome, String> {
    if !support.join("data/postgres/PG_VERSION").is_file() {
        return Ok(Outcome::Nothing);
    }
    let mut m = marker(support);
    if m.complete && m.retired {
        return Ok(Outcome::Nothing);
    }
    if mode == Mode::BeforeChat && !m.complete {
        // Docker off: the old chat holds no port. A refusal is the answer (the chat cannot start).
        if let Some(docker) = docker.filter(|d| d.running()) {
            free_chat_port(docker)?;
        }
        return Ok(Outcome::Nothing);
    }
    // Conversations all here: with Docker off the old container holds no port; nothing to say.
    let Some(docker) = docker else { return Ok(if m.complete { Outcome::Nothing } else { Outcome::DockerMissing }) };
    if !docker.running() {
        return Ok(if m.complete { Outcome::Nothing } else { Outcome::DockerStopped });
    }
    if m.complete {
        match retire(docker) {
            Ok(()) => {
                m.retired = true;
                save_marker(support, &m)?;
            }
            // Before the chat starts the refusal is the answer; after it opened the conversations
            // are all here, so it is only noted and tried again at the next start.
            Err(reason) if mode == Mode::BeforeChat => return Err(reason),
            Err(reason) => eprintln!("{reason}"),
        }
        return Ok(Outcome::Nothing);
    }
    let rows = export(docker)?;
    let todo: Vec<&Value> = rows.iter().filter(|r| r["id"].as_str().is_some_and(|id| !m.imported.iter().any(|d| d == id))).collect();
    let mut imported = 0;
    if !todo.is_empty() {
        let token = session(chat_url, support)?;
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
            m.imported.extend(batch.iter().filter_map(|r| r["id"].as_str().map(String::from)));
            imported += batch.len();
            save_marker(support, &m)?;
        }
    }
    m.complete = true;
    save_marker(support, &m)?;
    // Every conversation is here: only now the old chat is turned off. A refusal is said and tried
    // again at the next start; the conversations are kept.
    match retire(docker) {
        Ok(()) => {
            m.retired = true;
            save_marker(support, &m)?;
        }
        Err(reason) => eprintln!("{reason}"),
    }
    Ok(if imported > 0 { Outcome::Imported(imported) } else { Outcome::Nothing })
}

fn support_dir() -> PathBuf {
    std::env::var_os("EARENDEL_ROOT")
        .filter(|r| !r.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join("Library/Application Support/Earendel"))
}

/// `earendel-setup docker-chats [before-chat]`: one line `docker-chats: nothing | imported N |
/// docker-missing | docker-stopped` (exit 0), or the reason on stderr (exit 1). `CHAT_URL` is the chat.
pub fn cli(args: &[String]) -> i32 {
    let mode = match args.first().map(String::as_str) {
        None => Mode::Import,
        Some("before-chat") => Mode::BeforeChat,
        Some(other) => {
            eprintln!("usage: earendel-setup docker-chats [before-chat] (not {other})");
            return 2;
        }
    };
    let chat_url = std::env::var("CHAT_URL").unwrap_or_else(|_| "http://127.0.0.1:47321".into());
    match run(&support_dir(), chat_url.trim_end_matches('/'), DockerCli::find().as_ref(), mode) {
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

    /// A fake `docker` that appends every call's arguments to `calls` (the chat's import adds
    /// `IMPORT` lines to the same file, so the order is one list): `info` answers when `running`
    /// exists; `inspect` of earendel-postgres prints `pg-state` (absent: no such container);
    /// `inspect` of earendel-open-webui prints `owui` (its running state; absent: no such
    /// container) and `stop` makes it `false`; `port` answers 127.0.0.1:47322 while it runs and
    /// `published` exists; `update` fails when `update-fails` exists; psql prints `chats.json`;
    /// anything else fails.
    fn fake_docker(temp: &Path, rows: &Value) -> DockerCli {
        std::fs::write(temp.join("chats.json"), rows.to_string()).unwrap();
        std::fs::write(temp.join("pg-state"), "true\n").unwrap();
        std::fs::write(temp.join("owui"), "true\n").unwrap();
        let t = temp.display();
        let script = format!(
            "#!/bin/sh\necho \"$*\" >> {t}/calls\ncase \"$1\" in\n  info) [ -f {t}/running ] ;;\n  inspect) case \"$4\" in\n    earendel-postgres) cat {t}/pg-state 2>/dev/null || {{ echo 'No such object' >&2; exit 1; }} ;;\n    earendel-open-webui) cat {t}/owui 2>/dev/null || {{ echo 'No such object' >&2; exit 1; }} ;;\n    *) exit 9 ;;\n  esac ;;\n  port) [ \"$2\" = earendel-open-webui ] && [ -f {t}/published ] && grep -q true {t}/owui && echo 127.0.0.1:47322 || exit 1 ;;\n  exec) if [ \"$2\" = -i ]; then cat > {t}/query; cat {t}/chats.json; fi ;;\n  update) [ ! -f {t}/update-fails ] || {{ echo 'update refused' >&2; exit 1; }} ;;\n  stop) [ \"$2\" = earendel-open-webui ] && echo false > {t}/owui ;;\n  *) exit 9 ;;\nesac\n"
        );
        let path = temp.join("docker");
        std::fs::write(&path, script).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
        DockerCli::at(path, std::time::Duration::from_millis(300))
    }

    fn rows(n: usize) -> Value {
        Value::Array((0..n).map(|i| json!({"id": format!("d-{i}"), "title": format!("Chat {i}"), "chat": {"history": {"messages": {}}},
                                           "meta": {}, "pinned": i == 0, "archived": false, "created_at": 1_700_000_000 + i, "updated_at": 1_700_000_100 + i})).collect())
    }

    /// The chat: every import is also written as `IMPORT` into the fake docker's call log.
    fn chat_server(temp: &Path) -> FakeServer {
        let calls = temp.join("calls");
        FakeServer::start(move |seen, stream| match seen.path.as_str() {
            "/api/v1/auths/signin" => respond(stream, 200, b"{\"token\": \"t-1\"}"),
            "/api/v1/chats/import" => {
                use std::io::Write;
                let mut f = std::fs::OpenOptions::new().create(true).append(true).open(&calls).unwrap();
                writeln!(f, "IMPORT").unwrap();
                respond(stream, 200, b"[]")
            }
            _ => respond(stream, 404, b"{}"),
        })
    }

    fn calls(temp: &Path) -> Vec<String> {
        std::fs::read_to_string(temp.join("calls")).unwrap_or_default().lines().map(String::from).collect()
    }

    /// Every Docker call that can change something names only the old chat container, and no
    /// call ever names a volume, removes, creates or starts anything.
    fn only_the_chat_container_is_changed(calls: &[String]) {
        for call in calls {
            let words: Vec<&str> = call.split_whitespace().collect();
            match words.first().copied() {
                Some("IMPORT") | Some("info") => {}
                Some("inspect") => assert!(matches!(words.last().copied(), Some("earendel-postgres") | Some("earendel-open-webui")), "{call}"),
                Some("exec") => assert!(words.contains(&"earendel-postgres") && (words.contains(&"psql") || words.contains(&"pg_isready")), "{call}"),
                Some("port") => assert_eq!(words, ["port", "earendel-open-webui", "8080/tcp"], "{call}"),
                Some("update") => assert_eq!(words, ["update", "--restart=no", "earendel-open-webui"], "{call}"),
                Some("stop") => assert_eq!(words, ["stop", "earendel-open-webui"], "{call}"),
                _ => panic!("a Docker call that must never run: {call}"),
            }
            for never in ["volume", "rm", "prune", "compose", "start", "earendel-qdrant", "earendel-searxng"] {
                assert!(!words.contains(&never), "{call}");
            }
        }
    }

    #[test]
    fn no_docker_install_is_nothing_to_do() {
        let temp = TempDir::new("docker-chats-none");
        assert_eq!(run(temp.path(), "http://127.0.0.1:9", None, Mode::Import), Ok(Outcome::Nothing));
        let docker = fake_docker(temp.path(), &rows(1));
        std::fs::write(temp.path().join("running"), "").unwrap();
        assert_eq!(run(temp.path(), "http://127.0.0.1:9", Some(&docker), Mode::Import), Ok(Outcome::Nothing));
        assert!(calls(temp.path()).is_empty(), "Docker is not even asked without the old chat's data");
    }

    /// The conversations are only readable with Docker: without it the window says so, nothing is
    /// changed and nothing is remembered as done.
    #[test]
    fn without_docker_running_it_says_where_they_are_and_changes_nothing() {
        let temp = TempDir::new("docker-chats-stopped");
        let support = install(temp.path());
        assert_eq!(run(&support, "http://127.0.0.1:9", None, Mode::Import), Ok(Outcome::DockerMissing));
        let docker = fake_docker(temp.path(), &rows(2));
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::Import), Ok(Outcome::DockerStopped));
        assert!(!support.join(MARKER).exists());
        assert_eq!(calls(temp.path()), ["info"], "nothing but the question whether Docker runs");
    }

    #[test]
    fn a_docker_control_command_that_never_answers_cannot_block_startup() {
        let temp = TempDir::new("docker-unresponsive");
        let support = install(temp.path());
        let path = temp.path().join("frozen-cli");
        std::fs::write(&path, "#!/bin/sh\nexec /bin/sleep 3\n").unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
        let docker = DockerCli::at(path, Duration::from_millis(150));
        let start = Instant::now();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::Import), Ok(Outcome::DockerStopped));
        assert!(start.elapsed() < Duration::from_secs(2));
        assert!(!support.join(MARKER).exists());
    }

    /// Docker running: the conversations are read from the running Postgres with the read-only
    /// query and go to the chat's import as .env's account, with title, dates, pin and archive;
    /// only then the old chat container's automatic restart is turned off and it is stopped, in
    /// that order; Postgres is only read. A second start does nothing and asks Docker nothing.
    #[test]
    fn the_conversations_come_over_once_then_the_old_chat_is_turned_off() {
        let temp = TempDir::new("docker-chats-run");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(30));
        std::fs::write(temp.path().join("running"), "").unwrap();
        let chat = chat_server(temp.path());
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Imported(30)));
        let query = std::fs::read_to_string(temp.path().join("query")).unwrap();
        let upper = query.to_uppercase();
        assert!(query.trim_start().starts_with("SELECT") && ["INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "].iter().all(|w| !upper.contains(w)), "{query}");
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        let at = |line: &str| log.iter().position(|l| l == line).unwrap_or_else(|| panic!("{line} missing: {log:?}"));
        let last_import = log.iter().rposition(|l| l == "IMPORT").unwrap();
        assert!(last_import < at("update --restart=no earendel-open-webui"), "{log:?}");
        assert!(at("update --restart=no earendel-open-webui") < at("stop earendel-open-webui"), "{log:?}");
        assert_eq!(log.last().map(String::as_str), Some("stop earendel-open-webui"), "{log:?}");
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
        assert_eq!(marker(&support), Marker { imported: (0..30).map(|i| format!("d-{i}")).collect(), complete: true, retired: true });
        // The next start: nothing, and Docker is not even asked.
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Nothing));
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        assert!(calls(temp.path()).is_empty());
    }

    /// A start that stopped halfway (the chat refused a batch): the old chat is left exactly as it
    /// was (no restart change, no stop); the next start brings only the rest, then turns it off.
    #[test]
    fn a_failed_import_changes_nothing_and_the_next_start_goes_on_where_it_was() {
        let temp = TempDir::new("docker-chats-half");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(30));
        std::fs::write(temp.path().join("running"), "").unwrap();
        let refusing = FakeServer::start(|seen, stream| match seen.path.as_str() {
            "/api/v1/auths/signin" => respond(stream, 200, b"{\"token\": \"t\"}"),
            "/api/v1/chats/import" if seen.json()["chats"][0]["chat"]["title"] == "Chat 25" => respond(stream, 500, b"{\"detail\": \"busy\"}"),
            "/api/v1/chats/import" => respond(stream, 200, b"[]"),
            _ => respond(stream, 404, b"{}"),
        });
        let error = run(&support, &refusing.url, Some(&docker), Mode::Import).unwrap_err();
        assert!(error.starts_with("la chat non ha preso le conversazioni"), "{error}");
        assert_eq!(marker(&support), Marker { imported: (0..25).map(|i| format!("d-{i}")).collect(), complete: false, retired: false });
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        assert!(log.iter().all(|l| !l.starts_with("update") && !l.starts_with("stop")), "nothing is turned off after a failed import: {log:?}");
        // Before the chat starts, while the import is not complete, only an old chat holding our
        // port would be stopped; this one does not hold it, so nothing changes.
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        assert_eq!(run(&support, &refusing.url, Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        assert_eq!(calls(temp.path()), ["info", "port earendel-open-webui 8080/tcp"]);
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        let chat = chat_server(temp.path());
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Imported(5)));
        let sent: Vec<Value> = chat.requests().iter().filter(|r| r.path == "/api/v1/chats/import").map(|r| r.json()).collect();
        assert_eq!(sent[0]["chats"][0]["chat"]["title"], "Chat 25");
        assert!(calls(temp.path()).ends_with(&["update --restart=no earendel-open-webui".to_string(), "stop earendel-open-webui".to_string()]));
    }

    /// Postgres is never started, stopped or made again: when it does not run (or is gone), the
    /// reason is said, nothing is imported, the old chat is left as it was, and nothing is lost.
    #[test]
    fn a_stopped_or_missing_database_is_said_and_never_started() {
        for state in [Some("false\n"), None] {
            let temp = TempDir::new("docker-chats-pg");
            let support = install(temp.path());
            let docker = fake_docker(temp.path(), &rows(3));
            std::fs::write(temp.path().join("running"), "").unwrap();
            match state {
                Some(s) => std::fs::write(temp.path().join("pg-state"), s).unwrap(),
                None => std::fs::remove_file(temp.path().join("pg-state")).unwrap(),
            }
            let error = run(&support, "http://127.0.0.1:9", Some(&docker), Mode::Import).unwrap_err();
            assert!(error.contains("earendel-postgres"), "{error}");
            let log = calls(temp.path());
            only_the_chat_container_is_changed(&log);
            assert!(log.iter().all(|l| !l.starts_with("update") && !l.starts_with("stop") && !l.starts_with("exec -i")), "{log:?}");
            assert!(!support.join(MARKER).exists());
        }
    }

    /// The import came over but turning off the old chat failed: the conversations are kept
    /// (none comes twice), the container is not stopped, and the next start tries again.
    #[test]
    fn a_refused_restart_change_never_stops_and_is_tried_again() {
        let temp = TempDir::new("docker-chats-update");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(2));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::write(temp.path().join("update-fails"), "").unwrap();
        let chat = chat_server(temp.path());
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Imported(2)));
        let log = calls(temp.path());
        assert!(log.iter().any(|l| l == "update --restart=no earendel-open-webui") && log.iter().all(|l| !l.starts_with("stop")), "{log:?}");
        assert_eq!(marker(&support), Marker { imported: vec!["d-0".into(), "d-1".into()], complete: true, retired: false });
        // The next start, before the chat waits for its port: only the old chat is turned off.
        std::fs::remove_file(temp.path().join("update-fails")).unwrap();
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        assert!(log.iter().all(|l| l != "IMPORT" && !l.starts_with("exec")), "{log:?}");
        assert!(log.ends_with(&["update --restart=no earendel-open-webui".to_string(), "stop earendel-open-webui".to_string()]), "{log:?}");
        assert!(marker(&support).retired);
    }

    /// An install whose old chat container is already gone: nothing to turn off, remembered as done.
    #[test]
    fn an_absent_old_chat_container_is_left_alone() {
        let temp = TempDir::new("docker-chats-absent");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(1));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::remove_file(temp.path().join("owui")).unwrap();
        let chat = chat_server(temp.path());
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Imported(1)));
        let log = calls(temp.path());
        assert!(log.iter().all(|l| !l.starts_with("update") && !l.starts_with("stop")), "{log:?}");
        assert!(marker(&support).retired);
    }

    /// An install that imported with an earlier release (marker complete, no `retired`): with
    /// Docker off nothing is said (the old container holds no port then); with Docker on it is
    /// turned off, nothing imported again.
    #[test]
    fn an_earlier_import_only_turns_off_the_old_chat() {
        let temp = TempDir::new("docker-chats-earlier");
        let support = install(temp.path());
        std::fs::write(support.join(MARKER), r#"{"imported": ["d-0"], "complete": true}"#).unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", None, Mode::BeforeChat), Ok(Outcome::Nothing));
        let docker = fake_docker(temp.path(), &rows(1));
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::Import), Ok(Outcome::Nothing));
        assert!(!marker(&support).retired);
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::remove_file(temp.path().join("calls")).unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        assert_eq!(log, ["info", "inspect -f {{.State.Running}} earendel-open-webui", "update --restart=no earendel-open-webui", "stop earendel-open-webui"]);
        assert_eq!(marker(&support), Marker { imported: vec!["d-0".into()], complete: true, retired: true });
    }

    /// The conversations are all here but the old chat refuses to be turned off: the start after
    /// the chat opened says nothing about missing conversations (it would be false), stops nothing,
    /// and the next start tries again.
    #[test]
    fn a_refused_turn_off_after_an_earlier_import_is_not_a_missing_conversation() {
        let temp = TempDir::new("docker-chats-earlier-refused");
        let support = install(temp.path());
        std::fs::write(support.join(MARKER), r#"{"imported": ["d-0"], "complete": true}"#).unwrap();
        let docker = fake_docker(temp.path(), &rows(1));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::write(temp.path().join("update-fails"), "").unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::Import), Ok(Outcome::Nothing));
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        assert!(log.iter().all(|l| !l.starts_with("stop") && l != "IMPORT" && !l.starts_with("exec")), "{log:?}");
        assert!(!marker(&support).retired);
        assert!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::BeforeChat).unwrap_err().contains(OLD_CHAT));
    }

    /// The first start after the upgrade with Docker Desktop open: the old chat holds the chat's
    /// port. Before our chat starts it is stopped (stop only); our chat starts, the conversations
    /// come over, and only then its automatic restart is turned off. Nothing else is named.
    #[test]
    fn the_old_chat_on_our_port_is_stopped_before_ours_and_turned_off_after_the_import() {
        let temp = TempDir::new("docker-chats-port");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(3));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::write(temp.path().join("published"), "").unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        assert_eq!(calls(temp.path()), ["info", "port earendel-open-webui 8080/tcp", "stop earendel-open-webui"]);
        assert_eq!(marker(&support), Marker::default(), "its restart policy and the import are left for later");
        // (here mac-setup starts our chat on the freed port)
        let chat = chat_server(temp.path());
        assert_eq!(run(&support, &chat.url, Some(&docker), Mode::Import), Ok(Outcome::Imported(3)));
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        let stop = log.iter().position(|l| l == "stop earendel-open-webui").unwrap();
        let first_import = log.iter().position(|l| l == "IMPORT").unwrap();
        let update = log.iter().position(|l| l == "update --restart=no earendel-open-webui").unwrap();
        assert!(stop < first_import && first_import < update, "{log:?}");
        assert_eq!(log.iter().filter(|l| l.starts_with("stop")).count(), 1, "a stopped container is not stopped again: {log:?}");
        assert_eq!(log.last().map(String::as_str), Some("update --restart=no earendel-open-webui"));
        assert!(marker(&support).retired);
    }

    /// The import fails after the old chat was stopped for our port: it stays stopped for this
    /// session, its restart policy is never changed, nothing is remembered as done, and the next
    /// start does the same again.
    #[test]
    fn a_failed_import_after_the_stop_leaves_the_restart_policy_alone() {
        let temp = TempDir::new("docker-chats-port-fail");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(3));
        std::fs::write(temp.path().join("running"), "").unwrap();
        std::fs::write(temp.path().join("published"), "").unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        let refusing = FakeServer::start(|seen, stream| match seen.path.as_str() {
            "/api/v1/auths/signin" => respond(stream, 200, b"{\"token\": \"t\"}"),
            _ => respond(stream, 500, b"{\"detail\": \"busy\"}"),
        });
        assert!(run(&support, &refusing.url, Some(&docker), Mode::Import).is_err());
        let log = calls(temp.path());
        only_the_chat_container_is_changed(&log);
        assert!(log.iter().all(|l| !l.starts_with("update")), "{log:?}");
        assert_eq!(std::fs::read_to_string(temp.path().join("owui")).unwrap().trim(), "false", "stays stopped");
        assert!(!marker(&support).complete && !marker(&support).retired);
    }

    /// An old chat that runs without holding our port (2026-10-29: Up with no published port), or
    /// a stopped one, is left alone before the chat starts.
    #[test]
    fn an_old_chat_not_on_our_port_is_left_alone_before_the_chat() {
        let temp = TempDir::new("docker-chats-port-free");
        let support = install(temp.path());
        let docker = fake_docker(temp.path(), &rows(1));
        std::fs::write(temp.path().join("running"), "").unwrap();
        assert_eq!(run(&support, "http://127.0.0.1:9", Some(&docker), Mode::BeforeChat), Ok(Outcome::Nothing));
        assert_eq!(calls(temp.path()), ["info", "port earendel-open-webui 8080/tcp"]);
    }
}
