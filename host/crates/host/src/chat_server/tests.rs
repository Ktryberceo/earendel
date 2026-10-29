use super::*;
use std::time::SystemTime;

struct Temp(PathBuf);

impl Temp {
    fn new() -> Temp {
        // Tests run in parallel and macOS's clock ticks in microseconds: a counter keeps names apart.
        static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = NEXT.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let nanos = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).unwrap().as_nanos();
        let path = std::env::temp_dir().join(format!("earendel-chat-server-{}-{n}-{nanos}", std::process::id()));
        std::fs::create_dir_all(&path).unwrap();
        Temp(path)
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn config(temp: &Path, search: Search) -> Config {
    Config {
        python: PathBuf::from("/usr/bin/true"),
        bundle: temp.join("open-webui"),
        data: temp.join("support/open-webui"),
        env_file: temp.join("support/.env"),
        port: 47322,
        ollama: "http://127.0.0.1:11434".into(),
        search,
    }
}

fn get<'a>(env: &'a [(String, String)], key: &str) -> Option<&'a str> {
    env.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

/// A shell script as the supervised program; a free port so no wait.
fn shell(temp: &Path, script: &str) -> Spec {
    let port = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port();
    Spec {
        program: "/bin/sh".into(),
        args: vec!["-c".into(), script.into()],
        env: vec![("ONLY".into(), "this".into())],
        cwd: temp.to_path_buf(),
        log: temp.join("chat.log"),
        pid_file: temp.join("chat.pid"),
        port,
        marker: format!("marker-{}", temp.display()),
        backoff: Duration::from_millis(10),
        max_backoff: Duration::from_millis(40),
        healthy_after: Duration::from_secs(60),
        port_wait: Duration::from_secs(5),
    }
}

fn gone(pid: i32, within: Duration) -> bool {
    let deadline = Instant::now() + within;
    while Instant::now() < deadline {
        if !alive(pid) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    !alive(pid)
}

fn read_pid(path: &Path, within: Duration) -> i32 {
    let deadline = Instant::now() + within;
    loop {
        if let Some(pid) = std::fs::read_to_string(path).ok().and_then(|t| t.trim().parse().ok()) {
            return pid;
        }
        assert!(Instant::now() < deadline, "no pid in {}", path.display());
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[test]
fn the_chat_keeps_its_data_in_sqlite_and_chroma_under_application_support() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    let data = temp.0.join("support/open-webui").display().to_string();
    assert_eq!(get(&env, "DATA_DIR"), Some(data.as_str()));
    assert_eq!(get(&env, "DATABASE_URL"), Some(format!("sqlite:///{data}/webui.db").as_str()));
    assert_eq!(get(&env, "VECTOR_DB"), Some("chroma"));
    assert_eq!(get(&env, "STATIC_DIR"), Some(format!("{data}/static").as_str()));
    let frontend = temp.0.join("open-webui/site-packages/open_webui/frontend").display().to_string();
    assert_eq!(get(&env, "FRONTEND_BUILD_DIR"), Some(frontend.as_str()));
    assert!(env.iter().all(|(k, v)| !k.starts_with("QDRANT") && !v.contains("postgres")), "{env:?}");
}

#[test]
fn the_chat_downloads_nothing_and_uses_the_local_engine() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    assert_eq!(get(&env, "OFFLINE_MODE"), Some("true"));
    assert_eq!(get(&env, "ENABLE_VERSION_UPDATE_CHECK"), Some("false"));
    assert_eq!(get(&env, "RAG_EMBEDDING_MODEL_AUTO_UPDATE"), Some("false"));
    assert_eq!(get(&env, "OLLAMA_BASE_URL"), Some("http://127.0.0.1:11434"));
    assert_eq!(get(&env, "RAG_EMBEDDING_ENGINE"), Some("ollama"));
    assert_eq!(get(&env, "RAG_OLLAMA_BASE_URL"), Some("http://127.0.0.1:11434"));
    assert_eq!(get(&env, "RAG_EMBEDDING_MODEL"), Some("qwen3-embedding:4b"));
    assert_eq!(get(&env, "ENABLE_OPENAI_API"), Some("false"));
}

/// Open WebUI puts an attachment's text into the last user message by default, so at every new
/// question the document moves: the earlier question loses it and the engine rereads it all.
/// In the system message it stays at the start of the prompt, the same at every turn.
#[test]
fn attached_documents_stay_in_the_system_message() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    assert_eq!(get(&env, "RAG_SYSTEM_CONTEXT"), Some("true"));
}

/// S4 row 43 (2026-10-29): Open WebUI's default of 256 tool calls per answer let a chat loop on
/// write_file/search_memories until stopped; docker-compose.yml caps it at 6, the native chat too.
#[test]
fn a_chat_answer_makes_at_most_six_tool_calls() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    assert_eq!(get(&env, "CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS"), Some("6"));
}

/// Nothing of a chat is offered for sharing outside this Mac (deps-audit 2026-10-29, item 9).
#[test]
fn chats_are_not_offered_to_the_community() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    assert_eq!(get(&env, "ENABLE_COMMUNITY_SHARING"), Some("false"));
}

#[test]
fn web_search_goes_to_the_built_in_search_searxng_or_nowhere() {
    let temp = Temp::new();
    let off = config(&temp.0, Search::Off).child_env(&[]);
    assert_eq!(get(&off, "ENABLE_WEB_SEARCH"), Some("false"));
    assert_eq!(get(&off, "WEB_SEARCH_ENGINE"), None);
    let url = "http://127.0.0.1:47321/earendel/web/search".to_string();
    let external = config(&temp.0, Search::External { url: url.clone(), key: "k".into() }).child_env(&[]);
    assert_eq!(get(&external, "ENABLE_WEB_SEARCH"), Some("true"));
    assert_eq!(get(&external, "WEB_SEARCH_ENGINE"), Some("external"));
    assert_eq!(get(&external, "EXTERNAL_WEB_SEARCH_URL"), Some(url.as_str()));
    assert_eq!(get(&external, "EXTERNAL_WEB_SEARCH_API_KEY"), Some("k"));
    assert_eq!(get(&external, "BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL"), Some("true"));
    let searxng = config(&temp.0, Search::Searxng { url: "http://127.0.0.1:8888/search".into() }).child_env(&[]);
    assert_eq!(get(&searxng, "WEB_SEARCH_ENGINE"), Some("searxng"));
    assert_eq!(get(&searxng, "SEARXNG_QUERY_URL"), Some("http://127.0.0.1:8888/search"));
    assert_eq!(get(&searxng, "BYPASS_WEB_SEARCH_WEB_LOADER"), Some("true"));
}

#[test]
fn the_search_settings_prefer_the_built_in_search() {
    let vars = |pairs: &'static [(&'static str, &'static str)]| {
        move |name: &str| pairs.iter().find(|(k, _)| *k == name).map(|(_, v)| v.to_string())
    };
    assert_eq!(Search::from_vars(vars(&[])), Search::Off);
    assert_eq!(Search::from_vars(vars(&[("EARENDEL_SEARXNG_QUERY_URL", "s")])), Search::Searxng { url: "s".into() });
    // A URL without its key is not enough for the external engine.
    assert_eq!(Search::from_vars(vars(&[("EARENDEL_WEB_SEARCH_URL", "u"), ("EARENDEL_SEARXNG_QUERY_URL", "s")])),
        Search::Searxng { url: "s".into() });
    assert_eq!(Search::from_vars(vars(&[("EARENDEL_WEB_SEARCH_URL", "u"), ("EARENDEL_WEB_SEARCH_KEY", "k"), ("EARENDEL_SEARXNG_QUERY_URL", "s")])),
        Search::External { url: "u".into(), key: "k".into() });
}

#[test]
fn only_the_account_and_secret_come_from_the_env_file() {
    let dotenv = parse_dotenv("POSTGRES_PASSWORD=pg\nWEBUI_SECRET_KEY=s=1\n# note\n\nWEBUI_ADMIN_EMAIL=a@earendel.local\nOTHER=x\n");
    assert_eq!(dotenv[1], ("WEBUI_SECRET_KEY".into(), "s=1".into()));
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&dotenv);
    assert_eq!(get(&env, "WEBUI_SECRET_KEY"), Some("s=1"));
    assert_eq!(get(&env, "WEBUI_ADMIN_EMAIL"), Some("a@earendel.local"));
    assert_eq!(get(&env, "POSTGRES_PASSWORD"), None);
    assert_eq!(get(&env, "OTHER"), None);
}

#[test]
fn a_spec_needs_the_secret() {
    let temp = Temp::new();
    let config = config(&temp.0, Search::Off);
    std::fs::create_dir_all(config.env_file.parent().unwrap()).unwrap();
    std::fs::write(&config.env_file, "WEBUI_ADMIN_EMAIL=a\n").unwrap();
    assert!(config.spec().unwrap_err().contains("WEBUI_SECRET_KEY"));
    std::fs::write(&config.env_file, "WEBUI_SECRET_KEY=k\n").unwrap();
    let spec = config.spec().unwrap();
    assert_eq!(spec.program, PathBuf::from("/usr/bin/true"));
    assert_eq!(spec.args[0..2], ["-I".into(), "-B".into()] as [OsString; 2]);
    assert_eq!(spec.args[2], OsString::from(temp.0.join("open-webui/serve.py")));
    assert_eq!(spec.args[4..], ["--port".into(), "47322".into()] as [OsString; 2]);
    assert_eq!(spec.log, temp.0.join("support/open-webui.log"));
}

#[test]
fn an_incomplete_bundle_is_refused() {
    let temp = Temp::new();
    let config = config(&temp.0, Search::Off);
    assert!(config.check().unwrap_err().contains("serve.py"));
    std::fs::create_dir_all(config.site_packages().join("open_webui")).unwrap();
    std::fs::write(config.bundle.join("serve.py"), "").unwrap();
    assert!(config.check().unwrap_err().contains("open_webui/__init__.py"));
    std::fs::write(config.site_packages().join("open_webui/__init__.py"), "").unwrap();
    assert_eq!(config.check(), Ok(()));
}

#[test]
fn a_crashing_chat_is_started_again_and_logged() {
    let temp = Temp::new();
    let runs = temp.0.join("runs");
    let spec = shell(&temp.0, &format!("echo \"run $ONLY $HOME\" >> '{}'; echo out-line; exit 3", runs.display()));
    let log = spec.log.clone();
    let supervisor = Supervisor::start(spec);
    assert!(supervisor.wait_starts(3, Duration::from_secs(20)), "starts: {}", supervisor.starts());
    assert!(supervisor.stop(Duration::from_secs(5)));
    let text = std::fs::read_to_string(&runs).unwrap();
    // Only the given environment reaches the child.
    assert!(text.lines().all(|line| line == "run this "), "{text}");
    let log = std::fs::read_to_string(log).unwrap();
    assert!(log.contains("out-line"), "{log}");
    assert!(log.contains("[earendel-host] the chat ended (exit status: 3); starting it again"), "{log}");
}

#[test]
fn stopping_ends_the_chat_and_its_children_and_no_restart_follows() {
    let temp = Temp::new();
    let inner = temp.0.join("inner.pid");
    let spec = shell(&temp.0, &format!("sleep 300 & echo $! > '{}'; wait", inner.display()));
    let pid_file = spec.pid_file.clone();
    let supervisor = Supervisor::start(spec);
    assert!(supervisor.wait_starts(1, Duration::from_secs(10)));
    let child = supervisor.pid().unwrap();
    let grandchild = read_pid(&inner, Duration::from_secs(10));
    assert_eq!(read_pid(&pid_file, Duration::from_secs(5)), child);
    assert!(supervisor.stop(Duration::from_secs(5)));
    assert!(gone(child, Duration::from_secs(5)));
    assert!(gone(grandchild, Duration::from_secs(5)), "the group was not stopped");
    std::thread::sleep(Duration::from_millis(200));
    assert_eq!(supervisor.starts(), 1);
    assert!(!pid_file.exists());
}

#[test]
fn a_leftover_named_in_the_pid_file_is_stopped_first_and_nothing_else() {
    let temp = Temp::new();
    let spec = shell(&temp.0, "sleep 300");
    // A leftover whose command line carries the marker, in its own group like a real child.
    let mut leftover = Command::new("/bin/sh");
    leftover.args(["-c", "sleep 300; : ", &spec.marker]);
    std::os::unix::process::CommandExt::process_group(&mut leftover, 0);
    let mut leftover = leftover.spawn().unwrap();
    let leftover_pid = leftover.id();
    // Reaped at once, as launchd reaps a real leftover (an unreaped zombie would look alive).
    let (ended, done) = std::sync::mpsc::channel();
    std::thread::spawn(move || ended.send(leftover.wait().unwrap()).unwrap());
    let mut stranger = Command::new("/bin/sleep").arg("301").spawn().unwrap();
    std::fs::write(&spec.pid_file, format!("{leftover_pid}\n")).unwrap();
    let supervisor = Supervisor::start(spec.clone());
    assert!(supervisor.wait_starts(1, Duration::from_secs(20)));
    assert!(done.recv_timeout(Duration::from_secs(5)).is_ok(), "the leftover was not stopped");
    // A pid file naming another program never stops it.
    assert!(supervisor.stop(Duration::from_secs(5)));
    std::fs::write(&spec.pid_file, format!("{}\n", stranger.id())).unwrap();
    let log = spec.log.clone();
    let second = Supervisor::start(spec);
    assert!(second.wait_starts(1, Duration::from_secs(20)), "{}", std::fs::read_to_string(&log).unwrap_or_default());
    assert!(second.stop(Duration::from_secs(5)));
    assert!(stranger.try_wait().unwrap().is_none(), "an unrelated process was stopped");
    let _ = stranger.kill();
    let _ = stranger.wait();
}

#[test]
fn the_chat_waits_for_its_port_to_be_free() {
    let temp = Temp::new();
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let mut spec = shell(&temp.0, "sleep 300");
    spec.port = listener.local_addr().unwrap().port();
    let supervisor = Supervisor::start(spec);
    assert!(!supervisor.wait_starts(1, Duration::from_millis(700)), "started while the port was taken");
    drop(listener);
    assert!(supervisor.wait_starts(1, Duration::from_secs(10)));
    assert!(supervisor.stop(Duration::from_secs(5)));
}

#[test]
fn the_native_chat_shows_both_names_and_docker_keeps_its_rewrite() {
    use crate::task_loop::view;
    let config = br#"{"name": "Earendel (Open WebUI)", "version": "0.11.4"}"#;
    let native: serde_json::Value = serde_json::from_slice(&view::shown_name_for(config, true)).unwrap();
    assert_eq!(native["name"], "Earendel · Open WebUI");
    assert_eq!(native["version"], "0.11.4");
    let docker: serde_json::Value = serde_json::from_slice(&view::shown_name_for(config, false)).unwrap();
    assert_eq!(docker["name"], "earendel");
    assert_eq!(view::shown_name_for(b"not json", true), b"not json");
    assert_eq!(view::shown_title(b"<head><title>Open WebUI</title>", true), b"<head><title>Earendel \xc2\xb7 Open WebUI</title>".to_vec());
    assert_eq!(view::shown_title(b"<head><title>Open WebUI</title>", false), b"<head><title>earendel</title>".to_vec());
}

#[test]
fn the_native_chat_is_named_earendel_with_open_webui() {
    let temp = Temp::new();
    let env = config(&temp.0, Search::Off).child_env(&[]);
    // Open WebUI appends " (Open WebUI)": "Earendel (Open WebUI)" in its manifest and mails.
    assert_eq!(get(&env, "WEBUI_NAME"), Some("Earendel"));
}

#[test]
fn the_built_in_search_is_used_when_its_key_file_exists() {
    let temp = Temp::new();
    let file = temp.0.join("web-search-key");
    assert_eq!(Search::built_in(&file, 47321), Search::Off);
    std::fs::write(&file, "short\n").unwrap();
    assert_eq!(Search::built_in(&file, 47321), Search::Off);
    let key = "0123456789abcdef".repeat(4);
    std::fs::write(&file, format!("{key}\n")).unwrap();
    assert_eq!(Search::built_in(&file, 47321),
        Search::External { url: "http://127.0.0.1:47321/earendel/web/search".into(), key });
}
