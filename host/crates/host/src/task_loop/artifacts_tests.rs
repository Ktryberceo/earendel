//! The Artifacts page's data: what verified jobs left in their project folders, read from the
//! host's receipts, never from chat text, and never through a link.

use super::artifacts::*;
use super::services::{Sink, Writer};
use super::testing::{host_with, ok, quiet_services, run, scratch};
use super::view::Headers;
use serde_json::{json, Value};
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};

fn account(dir: &Path) -> PathBuf {
    let account = dir.join("Projects").join(&pycompat::text::sha256_hex(b"user-1")[..24]);
    std::fs::create_dir_all(account.join(".earendel-jobs")).unwrap();
    account
}

fn receipt(account: &Path, name: &str, value: Value) {
    std::fs::write(account.join(".earendel-jobs").join(format!("{name}.json")), value.to_string()).unwrap();
}

fn write(path: &Path, bytes: &[u8]) {
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(path, bytes).unwrap();
}

/// Two delivered projects (one verified, one with reservations), one failed job, and the files
/// a person never asked for: host folders, the browser check's screenshot, build caches, links.
fn fixture(dir: &Path) -> PathBuf {
    let account = account(dir);
    receipt(&account, "a1", json!({"chat_id": "c1", "state": "verified_build", "workspace_slug": "progetto-aaa",
        "labelled_verified": true, "acceptance": {"state": "observed_pass", "reason": null, "checks": 2, "ran": 2},
        "delivered": {"files": ["main.py", "index.html", "note.md", "src/lib.rs", "build/grafico.png", "build/report.pdf",
                                "build/web-check/screenshot.png", "hosts.txt", "gone.txt"], "output": ""}}));
    receipt(&account, "b1", json!({"chat_id": "c2", "state": "verified_build", "workspace_slug": "progetto-bbb", "desktop_saved": true,
        "labelled_verified": false, "acceptance": {"state": "reserved", "reason": "no_contract", "checks": 0, "ran": 0}}));
    receipt(&account, "b1-evidence", json!({"chat_id": "c2", "state": "verified_build", "workspace_slug": "progetto-zzz"}));
    receipt(&account, "f1", json!({"chat_id": "c3", "state": "failed", "workspace_slug": "progetto-fff"}));
    let a = account.join("progetto-aaa");
    write(&a.join("main.py"), b"print('ciao')\n");
    write(&a.join("index.html"), b"<!doctype html><title>Pagina</title><h1>Ciao</h1>");
    write(&a.join("note.md"), b"# Note\n");
    write(&a.join("src/lib.rs"), b"pub fn f() {}\n");
    write(&a.join("build/grafico.png"), b"\x89PNG\r\n\x1a\nxxxx");
    write(&a.join("build/report.pdf"), b"%PDF-1.4\n");
    write(&a.join("build/web-check/screenshot.png"), b"\x89PNG\r\n\x1a\n");
    write(&a.join(".earendel/ARC.md"), b"host notes");
    write(&a.join("target/debug/x"), b"cache");
    write(&a.join("node_modules/m/index.js"), b"cache");
    symlink("/etc/hosts", a.join("hosts.txt")).unwrap();
    symlink("/etc", a.join("etc")).unwrap();
    let b = account.join("progetto-bbb");
    write(&b.join("build/app"), b"\xcf\xfa\xed\xfe binary");
    std::fs::set_permissions(b.join("build/app"), std::fs::Permissions::from_mode(0o755)).unwrap();
    write(&b.join("build/Demo.app/Contents/MacOS/Demo"), b"exe");
    write(&b.join("build/Demo.app/Contents/Info.plist"), b"<plist/>");
    write(&account.join("progetto-fff/main.py"), b"broken\n");
    write(&account.join("progetto-zzz/main.py"), b"evidence only\n");
    account
}

fn by_name<'a>(rows: &'a [Value], name: &str) -> &'a Value {
    rows.iter().find(|r| r["name"] == json!(name)).unwrap_or_else(|| panic!("{name} missing: {rows:?}"))
}

#[test]
fn verified_jobs_list_their_files_with_kind_size_session_and_the_hosts_label() {
    let dir = scratch("artifacts-list").canonicalize().unwrap();
    let account = fixture(&dir);
    let rows = list(&account);
    let names: Vec<&str> = rows.iter().filter_map(|r| r["name"].as_str()).collect();
    for hidden in ["ARC.md", "screenshot.png", "x", "index.js", "hosts.txt", "Info.plist", "Demo"] {
        assert!(!names.contains(&hidden), "{hidden} listed: {names:?}");
    }
    assert!(rows.iter().all(|r| r["project"] != json!("progetto-fff") && r["project"] != json!("progetto-zzz")), "{rows:?}");

    let kinds: Vec<(&str, &str)> = ["main.py", "index.html", "note.md", "lib.rs", "grafico.png", "report.pdf", "app", "Demo.app"]
        .iter()
        .map(|n| (*n, by_name(&rows, n)["kind"].as_str().unwrap()))
        .collect();
    assert_eq!(kinds, [("main.py", "program"), ("index.html", "web"), ("note.md", "document"), ("lib.rs", "file"),
                       ("grafico.png", "image"), ("report.pdf", "document"), ("app", "program"), ("Demo.app", "program")]);
    let previews: Vec<Value> = ["main.py", "index.html", "grafico.png", "report.pdf", "app", "Demo.app"].iter().map(|n| by_name(&rows, n)["preview"].clone()).collect();
    assert_eq!(previews, [json!("text"), json!("html"), json!("image"), json!("pdf"), Value::Null, Value::Null]);

    let page = by_name(&rows, "index.html");
    assert_eq!(page["size"], json!(49));
    assert_eq!(page["relative"], json!("index.html"));
    assert_eq!(page["chat_id"], json!("c1"));
    assert_eq!(page["project"], json!("progetto-aaa"));
    assert_eq!(page["path"], json!(account.join("progetto-aaa/index.html").to_string_lossy()));
    assert!(page["modified"].as_f64().unwrap() > 0.0);
    assert_eq!(page["verification"]["verified"], json!(true));
    assert_eq!(page["verification"]["label"], json!("Verificato"));
    assert_eq!(by_name(&rows, "grafico.png")["relative"], json!("build/grafico.png"));
    assert_eq!(by_name(&rows, "Demo.app")["size"], json!(11), "a bundle's size is its files'");

    let app = by_name(&rows, "app");
    assert_eq!(app["verification"]["verified"], json!(false));
    assert_eq!(app["verification"]["label"], json!("Con riserve"));
    assert_eq!(app["verification"]["detail"], json!(earendel_job::developer_checker::reservation(&json!({"reason": "no_contract"}))));
    assert_eq!((app["desktop_saved"].clone(), by_name(&rows, "Demo.app")["desktop_saved"].clone()), (json!(false), json!(true)),
               "the host's Desktop copy is of the packaged bundle");
    // Stable ids, unique across projects; nothing else names a file.
    let mut ids: Vec<&str> = rows.iter().filter_map(|r| r["id"].as_str()).collect();
    assert!(ids.iter().all(|id| id.len() == 32 && id.chars().all(|c| c.is_ascii_hexdigit())));
    assert_eq!(list(&account).iter().map(|r| r["id"].clone()).collect::<Vec<_>>(), rows.iter().map(|r| r["id"].clone()).collect::<Vec<_>>());
    ids.sort();
    ids.dedup();
    assert_eq!(ids.len(), rows.len());
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn a_project_folder_reached_through_a_link_lists_nothing() {
    let dir = scratch("artifacts-link").canonicalize().unwrap();
    let account = account(&dir);
    let outside = dir.join("outside");
    write(&outside.join("secret.txt"), b"not Arc's");
    symlink(&outside, account.join("progetto-lnk")).unwrap();
    receipt(&account, "l1", json!({"chat_id": "c1", "state": "verified_build", "workspace_slug": "progetto-lnk"}));
    receipt(&account, "l2", json!({"chat_id": "c1", "state": "verified_build", "workspace_slug": "../outside"}));
    assert_eq!(list(&account), Vec::<Value>::new());
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn content_and_the_desktop_copy_read_the_listed_file_without_links_and_never_overwrite() {
    let dir = scratch("artifacts-copy").canonicalize().unwrap();
    let account = fixture(&dir);
    let desktop = dir.join("Desktop");
    std::fs::create_dir_all(&desktop).unwrap();
    let rows = list(&account);
    let id = |name: &str| by_name(&rows, name)["id"].as_str().unwrap().to_string();

    let (bytes, kind) = content(&account, &id("index.html")).unwrap();
    assert_eq!((bytes.as_slice(), kind), (&b"<!doctype html><title>Pagina</title><h1>Ciao</h1>"[..], "text/html; charset=utf-8"));
    assert_eq!(content(&account, &id("grafico.png")).unwrap().1, "image/png");
    assert_eq!(content(&account, &id("Demo.app")).err(), Some("not_previewable"));
    assert_eq!(content(&account, "0".repeat(32).as_str()).err(), Some("not_found"));

    // A file swapped for a link after the listing is refused, not followed.
    let note = account.join("progetto-aaa/note.md");
    let note_id = id("note.md");
    std::fs::remove_file(&note).unwrap();
    symlink("/etc/hosts", &note).unwrap();
    assert_eq!(content(&account, &note_id).err(), Some("not_found"));
    assert_eq!(copy_to_desktop(&account, &note_id, &desktop).err(), Some("not_found"));

    let first = copy_to_desktop(&account, &id("main.py"), &desktop).unwrap();
    let second = copy_to_desktop(&account, &id("main.py"), &desktop).unwrap();
    assert_eq!((first.file_name().unwrap(), second.file_name().unwrap()), ("main.py".as_ref(), "main 2.py".as_ref()));
    assert_eq!(std::fs::read(&second).unwrap(), b"print('ciao')\n");
    let bundle = copy_to_desktop(&account, &id("Demo.app"), &desktop).unwrap();
    assert_eq!(std::fs::read(bundle.join("Contents/MacOS/Demo")).unwrap(), b"exe");
    let app = copy_to_desktop(&account, &id("app"), &desktop).unwrap();
    assert_eq!(std::fs::metadata(&app).unwrap().permissions().mode() & 0o111, 0o111, "a program stays executable");

    // A bundle with a link inside is not copied at all.
    symlink("/etc", account.join("progetto-bbb/build/Demo.app/Contents/Resources")).unwrap();
    assert_eq!(copy_to_desktop(&account, &id("Demo.app"), &desktop).err(), Some("unsafe_bundle"));
    assert!(!desktop.join("Demo 2.app").exists(), "nothing half-copied stays on the Desktop");
    let _ = std::fs::remove_dir_all(&dir);
}

/// The native app's request: a local Host, a Bearer login, no Origin, no Sec-Fetch-Site.
fn app_headers() -> Headers {
    [("host".to_string(), json!("127.0.0.1:47321")), ("authorization".to_string(), json!("Bearer t"))].into_iter().collect()
}

fn ask(host: &std::sync::Arc<super::state::Host>, projects: &Path, desktop: &Path, method: &str, route: &str) -> (i64, String, Vec<u8>) {
    let (code, kind, body, _) = ask_with(host, projects, desktop, method, route, &app_headers());
    (code, kind, body)
}

/// `(code, content type, body, head)` for a request with `headers`.
fn ask_with(host: &std::sync::Arc<super::state::Host>, projects: &Path, desktop: &Path, method: &str, route: &str, headers: &Headers) -> (i64, String, Vec<u8>, String) {
    let writer = Writer::buffer();
    run(host, handle_in(host, projects, desktop, method, route, headers, &writer)).unwrap();
    let raw = match &*writer.inner().try_lock().unwrap() {
        Sink::Buffer(bytes) => bytes.clone(),
        _ => unreachable!(),
    };
    let split = raw.windows(4).position(|w| w == b"\r\n\r\n").unwrap();
    let head = String::from_utf8_lossy(&raw[..split]).to_string();
    let code = head[9..12].parse().unwrap();
    let kind = head.lines().find_map(|l| l.strip_prefix("Content-Type: ")).unwrap_or("").to_string();
    (code, kind, raw[split + 4..].to_vec(), head)
}

#[test]
fn the_routes_serve_the_signed_in_accounts_artifacts_with_chat_titles() {
    let dir = scratch("artifacts-routes").canonicalize().unwrap();
    let signed_in = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(true));
    let flag = signed_in.clone();
    let (host, _calls) = host_with(&dir, quiet_services(), Box::new(move |call| match call.path.as_str() {
        "/api/v1/auths/" if flag.load(std::sync::atomic::Ordering::SeqCst) => ok(200, br#"{"id": "user-1"}"#),
        "/api/v1/auths/" => ok(401, b"{}"),
        "/api/v1/chats/?page=1&include_folders=true" => ok(200, br#"[{"id": "c1", "title": "Pagina di saluto", "updated_at": 100}]"#),
        "/api/v1/chats/pinned" => ok(200, b"[]"),
        _ => ok(404, b"{}"),
    }));
    fixture(&dir);
    let (projects, desktop) = (dir.join("Projects"), dir.join("Desktop"));
    std::fs::create_dir_all(&desktop).unwrap();
    assert!(is_route(ARTIFACTS) && is_route("/earendel/artifacts/abc/content") && !is_route("/earendel/artifactsx"));

    let (code, _, body) = ask(&host, &projects, &desktop, "GET", ARTIFACTS);
    assert_eq!(code, 200);
    let body: Value = serde_json::from_slice(&body).unwrap();
    let rows = body["artifacts"].as_array().unwrap().clone();
    let page = by_name(&rows, "index.html");
    assert_eq!(page["chat_title"], json!("Pagina di saluto"));
    assert_eq!(by_name(&rows, "app")["chat_title"], Value::Null, "a chat Open WebUI no longer shows keeps its project only");
    let id = page["id"].as_str().unwrap();

    let (code, kind, bytes) = ask(&host, &projects, &desktop, "GET", &format!("/earendel/artifacts/{id}/content"));
    assert_eq!((code, kind.as_str()), (200, "text/html; charset=utf-8"));
    assert!(bytes.starts_with(b"<!doctype html>"));
    let (code, _, body) = ask(&host, &projects, &desktop, "POST", &format!("/earendel/artifacts/{id}/desktop"));
    assert_eq!(code, 200);
    let body: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(body, json!({"saved": true, "name": "index.html", "path": desktop.join("index.html").to_string_lossy()}));
    assert_eq!(ask(&host, &projects, &desktop, "GET", "/earendel/artifacts/zz/content").0, 404);
    assert_eq!(ask(&host, &projects, &desktop, "GET", &format!("/earendel/artifacts/{id}/other")).0, 404);

    signed_in.store(false, std::sync::atomic::Ordering::SeqCst);
    assert_eq!(ask(&host, &projects, &desktop, "GET", ARTIFACTS).0, 403, "only the local account sees its artifacts");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn only_the_native_app_reaches_the_routes_and_content_never_runs_as_a_page() {
    // A model-written page served on the chat's origin with the chat's cookie would run its
    // scripts as the signed-in person: the routes take a Bearer login from a local program only,
    // and a content reply is a sandboxed download.
    let dir = scratch("artifacts-native").canonicalize().unwrap();
    let (host, _calls) = host_with(&dir, quiet_services(), Box::new(move |call| match call.path.as_str() {
        "/api/v1/auths/" => ok(200, br#"{"id": "user-1"}"#),
        "/api/v1/chats/?page=1&include_folders=true" | "/api/v1/chats/pinned" => ok(200, b"[]"),
        _ => ok(404, b"{}"),
    }));
    let account = fixture(&dir);
    let (projects, desktop) = (dir.join("Projects"), dir.join("Desktop"));
    std::fs::create_dir_all(&desktop).unwrap();
    let id = by_name(&list(&account), "index.html")["id"].as_str().unwrap().to_string();
    let content = format!("/earendel/artifacts/{id}/content");
    let with = |pairs: &[(&str, &str)]| -> Headers { pairs.iter().map(|(k, v)| (k.to_string(), json!(v))).collect() };
    let refused = |headers: Headers, route: &str, method: &str| {
        let (code, _, body, _) = ask_with(&host, &projects, &desktop, method, route, &headers);
        (code, serde_json::from_slice::<Value>(&body).unwrap_or(Value::Null)["reason"].clone())
    };
    let local = ("host", "127.0.0.1:47321");
    for route in [ARTIFACTS, content.as_str()] {
        assert_eq!(refused(with(&[local, ("cookie", "token=t")]), route, "GET"), (403, json!("bearer_required")), "cookie only: {route}");
        assert_eq!(refused(with(&[local, ("authorization", "Bearer t"), ("cookie", "token=t"), ("origin", "http://127.0.0.1:47321")]), route, "GET"),
                   (403, json!("browser_origin")), "a page's request: {route}");
        assert_eq!(refused(with(&[local, ("authorization", "Bearer t"), ("sec-fetch-site", "same-origin")]), route, "GET"),
                   (403, json!("browser_origin")), "a navigation inside the chat: {route}");
        assert_eq!(refused(with(&[("host", "evil.example"), ("authorization", "Bearer t")]), route, "GET"), (403, json!("host")), "{route}");
    }
    assert_eq!(refused(with(&[local, ("cookie", "token=t")]), &format!("/earendel/artifacts/{id}/desktop"), "POST"), (403, json!("bearer_required")));
    assert!(!desktop.join("index.html").exists(), "a refused copy writes nothing");

    // The native preview: Bearer, no Origin, Sec-Fetch-Site none or absent.
    let (code, kind, bytes, head) = ask_with(&host, &projects, &desktop, "GET", &content, &with(&[local, ("authorization", "Bearer t"), ("sec-fetch-site", "none")]));
    assert_eq!((code, kind.as_str()), (200, "text/html; charset=utf-8"));
    assert!(bytes.starts_with(b"<!doctype html>"));
    for line in ["Content-Security-Policy: sandbox; default-src 'none'", "X-Content-Type-Options: nosniff", "Content-Disposition: attachment"] {
        assert!(head.lines().any(|l| l == line), "{line} missing in {head}");
    }
    let _ = std::fs::remove_dir_all(&dir);
}

/// Job 10 of the final5 live test as it is on disk (progetto-7421799cfbee): the program, the model's
/// own fixtures in build/test_files, the checker's folders; final6 listed the fixtures as artifacts.
fn job_ten(account: &Path, delivered: Option<Value>) -> PathBuf {
    let mut value = json!({"chat_id": "c10", "state": "verified_build", "workspace_slug": "progetto-7421799cfbee",
                           "labelled_verified": false, "acceptance": {"state": "reserved", "reason": "missing_text", "checks": 1, "ran": 3}});
    if let Some(delivered) = delivered {
        value["delivered"] = delivered;
    }
    receipt(account, "j10", value);
    let p = account.join("progetto-7421799cfbee");
    write(&p.join("contatore_file.py"), b"import csv\n");
    for name in ["test_utf8_2.txt", "test_latin1.txt", "test_utf8.txt"] {
        write(&p.join("build/test_files").join(name), b"Ciao mondo\n");
    }
    std::fs::create_dir_all(p.join("build/checker-in/test_folder")).unwrap();
    write(&p.join("build/checker-run/contatore_file.py"), b"import csv\n");
    write(&p.join("build/checker-run/riepilogo.csv"), b"filename,lines,words\n");
    write(&p.join("build/checker-run/test_folder/file_utf8.txt"), b"Ciao mondo\nBenvenuto");
    write(&p.join("build/riepilogo.csv"), b"filename,lines,words\nfile_utf8.txt,2,3\n");
    p
}

fn names_of(rows: &[Value]) -> Vec<String> {
    let mut names: Vec<String> = rows.iter().filter_map(|r| r["relative"].as_str().map(str::to_string)).collect();
    names.sort();
    names
}

#[test]
fn only_what_a_job_delivered_is_an_artifact_never_its_fixtures_or_the_checkers_copies() {
    let dir = scratch("artifacts-scope").canonicalize().unwrap();
    // A receipt that records the delivery: the ZIP's files and the output the request names.
    let owner = account(&dir);
    let account = owner;
    let project = job_ten(&account, Some(json!({"files": ["contatore_file.py"], "output": "riepilogo.csv"})));
    assert_eq!(names_of(&list(&account)), ["build/riepilogo.csv", "contatore_file.py"]);
    // Where the person's own run wrote it, the declared output is found there too.
    write(&project.join("riepilogo.csv"), b"filename,lines,words\n");
    assert_eq!(names_of(&list(&account)), ["build/riepilogo.csv", "contatore_file.py", "riepilogo.csv"]);
    let _ = std::fs::remove_dir_all(&dir);

    // A receipt from before the delivery was recorded (final5, as on disk): the sources and the
    // built program only, nothing else under build/.
    let dir = scratch("artifacts-scope-old").canonicalize().unwrap();
    let old = self::account(&dir);
    job_ten(&old, None);
    assert_eq!(names_of(&list(&old)), ["contatore_file.py"]);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn a_recorded_delivery_still_never_names_a_link_or_a_host_folder() {
    let dir = scratch("artifacts-scope-safe").canonicalize().unwrap();
    let account = fixture(&dir);
    let rows: Vec<Value> = list(&account).into_iter().filter(|r| r["project"] == json!("progetto-aaa")).collect();
    // hosts.txt is a link, the screenshot is the host's browser check, gone.txt no longer exists.
    assert_eq!(names_of(&rows), ["build/grafico.png", "build/report.pdf", "index.html", "main.py", "note.md", "src/lib.rs"]);
    let _ = std::fs::remove_dir_all(&dir);
}


/// One GET to the live preview's server under its secret prefix, the whole answer as text;
/// `None` when nothing listens.
fn live_get(url: &str, path: &str) -> Option<String> {
    use std::io::{Read, Write};
    let rest = url.strip_prefix("http://127.0.0.1:")?;
    let (port, rest) = rest.split_once('/')?;
    let prefix = rest.split('/').next()?;
    let mut stream = std::net::TcpStream::connect(format!("127.0.0.1:{port}")).ok()?;
    stream.write_all(format!("GET /{prefix}{path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n").as_bytes()).ok()?;
    let mut answer = String::new();
    stream.read_to_string(&mut answer).ok()?;
    Some(answer)
}

#[test]
fn a_live_preview_serves_a_snapshot_of_the_pages_project_and_stops() {
    let dir = scratch("artifacts-live").canonicalize().unwrap();
    let account = fixture(&dir);
    let rows = list(&account);
    let page = by_name(&rows, "index.html")["id"].as_str().unwrap().to_string();
    let note = by_name(&rows, "note.md")["id"].as_str().unwrap().to_string();
    assert_eq!(start_live(&account, &note), Err("not_a_page"));
    assert_eq!(start_live(&account, "0123456789abcdef0123456789abcdef"), Err("not_found"));
    let (relative, files) = live_files(&account, &page).unwrap();
    assert_eq!(relative, "index.html");
    assert!(files.contains_key("note.md") && files.contains_key("build/grafico.png"), "{:?}", files.keys());
    assert!(files.contains_key("main.py"), "a top-level script is served (a page's app.js): {:?}", files.keys());
    assert!(!files.keys().any(|k| k.contains("hosts") || k.starts_with('.') || k.contains("web-check")), "{:?}", files.keys());

    let url = start_live(&account, &page).unwrap();
    assert!(url.starts_with("http://127.0.0.1:") && url.ends_with("/index.html"), "{url}");
    let served = live_get(&url, "/index.html").unwrap();
    assert!(served.starts_with("HTTP/1.1 200") && served.contains("<h1>Ciao</h1>"), "{served}");
    assert!(live_get(&url, "/hosts.txt").unwrap().starts_with("HTTP/1.1 404"), "a link is never served");
    assert!(live_get(&url, "/../main.py").unwrap().starts_with("HTTP/1.1 404"));
    // The next page replaces it; stopping closes the port.
    let again = start_live(&account, &page).unwrap();
    assert!(live_get(&url, "/index.html").is_none() || url == again, "the old server stopped");
    stop_live(false);
    assert!(live_get(&again, "/index.html").is_none(), "stopped");
}

#[test]
fn an_existing_html_artifact_is_self_contained_in_preview_download_and_desktop_copy() {
    let dir = scratch("three-artifact").canonicalize().unwrap();
    let account = fixture(&dir);
    let page = account.join("progetto-aaa/index.html");
    let raw = b"<!doctype html><script src='https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js'></script>";
    write(&page, raw);
    let desktop = dir.join("Desktop");
    std::fs::create_dir_all(&desktop).unwrap();
    let id = by_name(&list(&account), "index.html")["id"].as_str().unwrap().to_owned();
    let bytes = content(&account, &id).unwrap().0;
    assert!(bytes.len() > 600_000);
    assert_eq!(live_files(&account, &id).unwrap().1["index.html"], bytes);
    let copy = copy_to_desktop(&account, &id, &desktop).unwrap();
    assert_eq!(std::fs::read(copy).unwrap(), bytes);
    assert_eq!(std::fs::read(page).unwrap(), raw);
    let _ = std::fs::remove_dir_all(dir);
}

#[test]
fn a_nested_html_artifact_resolves_the_pinned_library_relative_to_its_project_path() {
    let dir = scratch("nested-three-artifact").canonicalize().unwrap();
    let account = account(&dir);
    let relative = "pages/scene.html";
    receipt(&account, "run", json!({"chat_id": "c1", "state": "verified_build", "workspace_slug": "progetto-aaa",
                                    "delivered": {"files":[relative]}}));
    let path = account.join("progetto-aaa").join(relative);
    let raw = b"<script src='../vendor/three-r128/three.min.js'></script>";
    write(&path, raw);
    let id = artifact_id("progetto-aaa", relative);
    let (bytes, _) = content(&account, &id).unwrap();
    assert!(std::str::from_utf8(&bytes).unwrap().contains("data:text/javascript;base64,"));
    assert_eq!(live_files(&account, &id).unwrap().1[relative], bytes);
    let desktop = dir.join("Desktop");
    std::fs::create_dir(&desktop).unwrap();
    assert_eq!(std::fs::read(copy_to_desktop(&account, &id, &desktop).unwrap()).unwrap(), bytes);
    assert_eq!(std::fs::read(path).unwrap(), raw);
    std::fs::remove_dir_all(dir).unwrap();
}
