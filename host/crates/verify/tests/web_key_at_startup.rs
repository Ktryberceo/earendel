//! The web search key exists before the host answers: on a fresh Mac the chat server, started
//! once the task module's port answers, reads it to give Open WebUI its search engine.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

struct Host {
    child: Child,
    port: u16,
}

impl Drop for Host {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn empty_home(name: &str) -> PathBuf {
    let home = std::env::temp_dir().join(format!("earendel-web-key-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&home);
    std::fs::create_dir_all(&home).unwrap();
    // /var is a symbolic link: the host refuses a projects folder behind one.
    std::fs::canonicalize(&home).unwrap()
}

fn free_port() -> u16 {
    std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap().port()
}

/// Starts `earendel-host` on a free port with `home` as HOME, and returns once the port answers.
fn start(home: &Path, web: Option<&str>) -> Host {
    let port = free_port();
    let scripts = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../scripts");
    let mut command = Command::new(env!("CARGO_BIN_EXE_earendel-host"));
    command
        .env_clear()
        .env("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
        .env("HOME", home)
        .env("EARENDEL_TEST_ISOLATION", "1")
        .env("EARENDEL_SCRIPTS_DIR", scripts)
        .env("EARENDEL_TEST_TASK_LOOP_PORT", port.to_string())
        .env("OLLAMA_URL", "http://127.0.0.1:1")
        .env("EARENDEL_WEB_CACHE", "off")
        .stdout(Stdio::null())
        .stderr(std::fs::File::create(home.with_extension("log")).unwrap());
    if let Some(value) = web {
        command.env("EARENDEL_WEB", value);
    }
    let child = command.spawn().expect("earendel-host");
    let mut host = Host { child, port };
    let deadline = Instant::now() + Duration::from_secs(30);
    while TcpStream::connect(("127.0.0.1", port)).is_err() {
        if let Ok(Some(status)) = host.child.try_wait() {
            panic!("the host ended ({status}): {}", std::fs::read_to_string(home.with_extension("log")).unwrap_or_default());
        }
        let log = || std::fs::read_to_string(home.with_extension("log")).unwrap_or_default();
        assert!(Instant::now() < deadline, "the host did not listen on {port}: {}", log());
        std::thread::sleep(Duration::from_millis(20));
    }
    host
}

fn post_search(port: u16, key: &str, body: &str) -> String {
    let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
    let request = format!(
        "POST /earendel/web/search HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {key}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(request.as_bytes()).unwrap();
    let mut answer = String::new();
    let _ = stream.read_to_string(&mut answer);
    answer
}

#[test]
fn a_fresh_account_has_the_web_search_key_once_the_host_answers() {
    let home = empty_home("fresh");
    let host = start(&home, None);
    // Checked at the first moment the port answers, before any request.
    let path = home.join("Library/Application Support/Earendel/web-search-key");
    let key = std::fs::read_to_string(&path).expect("the key exists when the host answers");
    assert!(key.len() == 64 && key.chars().all(|c| c.is_ascii_hexdigit()), "{key:?}");
    use std::os::unix::fs::PermissionsExt;
    assert_eq!(std::fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
    // The chat can use it at once (an empty query answers without the network).
    let answer = post_search(host.port, &key, r#"{"query": "", "count": 3}"#);
    assert!(answer.starts_with("HTTP/1.1 200"), "{answer}");
    assert!(answer.ends_with("[]"), "{answer}");
    assert!(post_search(host.port, "wrong", r#"{"query": "", "count": 3}"#).starts_with("HTTP/1.1 401"));
    drop(host);
    let _ = std::fs::remove_dir_all(&home);
}

#[test]
fn with_the_web_off_no_key_is_made() {
    let home = empty_home("off");
    let host = start(&home, Some("off"));
    assert!(!home.join("Library/Application Support/Earendel/web-search-key").exists());
    drop(host);
    let _ = std::fs::remove_dir_all(&home);
}
