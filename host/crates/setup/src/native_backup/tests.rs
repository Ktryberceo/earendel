use super::*;

struct Temp(PathBuf);

impl Temp {
    fn new() -> Temp {
        let path = std::env::temp_dir().join(format!("earendel-native-backup-{}", earendel_host::resident_model::io::uuid4_hex()));
        std::fs::create_dir_all(&path).unwrap();
        Temp(path.canonicalize().unwrap())
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

const SECRET: &str = "a line only the chat database holds";

/// A support folder as the native chat leaves it: SQLite in WAL mode with an open writer,
/// Chroma, uploads, a model cache, projects with a link, the account file.
fn support(temp: &Path) -> (PathBuf, rusqlite::Connection) {
    let support = temp.join("Earendel");
    let chat = support.join("open-webui");
    std::fs::create_dir_all(chat.join("vector_db/0f3a")).unwrap();
    std::fs::create_dir_all(chat.join("uploads")).unwrap();
    std::fs::create_dir_all(chat.join("cache/embedding/models")).unwrap();
    std::fs::create_dir_all(support.join("Projects/p1/src")).unwrap();
    let db = rusqlite::Connection::open(chat.join("webui.db")).unwrap();
    db.execute_batch("PRAGMA journal_mode=WAL; CREATE TABLE chat (id INTEGER PRIMARY KEY, body TEXT);").unwrap();
    db.execute("INSERT INTO chat (body) VALUES (?1)", [SECRET]).unwrap();
    let chroma = rusqlite::Connection::open(chat.join("vector_db/chroma.sqlite3")).unwrap();
    chroma.execute_batch("CREATE TABLE embeddings (id TEXT); INSERT INTO embeddings VALUES ('e1');").unwrap();
    std::fs::write(chat.join("vector_db/0f3a/data_level0.bin"), vec![7u8; 5000]).unwrap();
    std::fs::write(chat.join("uploads/notes.txt"), "uploaded").unwrap();
    std::fs::write(chat.join("cache/embedding/models/huge.bin"), "re-creatable").unwrap();
    std::fs::write(chat.join("open-webui.pid"), "123\n").unwrap();
    std::fs::write(support.join("Projects/p1/src/main.py"), "print('ciao')\n").unwrap();
    std::os::unix::fs::symlink("/etc/hosts", support.join("Projects/p1/hosts")).unwrap();
    std::fs::write(support.join(".env"), "WEBUI_SECRET_KEY=s\n").unwrap();
    std::fs::write(support.join("engine.log"), "not part of the copy").unwrap();
    (support, db)
}

#[test]
fn encryption_round_trips_and_refuses_any_change() {
    let key = b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
    for size in [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 2 * CHUNK + 5] {
        let plain: Vec<u8> = (0..size).map(|i| (i % 251) as u8).collect();
        let mut sealed = Vec::new();
        encrypt(key, plain.as_slice(), &mut sealed).unwrap();
        let mut opened = Vec::new();
        decrypt(key, sealed.as_slice(), &mut opened).unwrap();
        assert_eq!(opened, plain, "size {size}");
        if size >= 64 {
            assert!(!sealed.windows(64).any(|w| w == &plain[..64]), "plaintext visible");
        }
        // One flipped bit anywhere, a cut at a chunk boundary, an extra byte, another key.
        for at in [0, MAGIC.len(), HEADER + 2, sealed.len() - 1] {
            let mut bad = sealed.clone();
            bad[at] ^= 1;
            assert!(decrypt(key, bad.as_slice(), &mut Vec::new()).is_err(), "flip at {at}, size {size}");
        }
        if size > CHUNK {
            let cut = HEADER + 4 + CHUNK + TAG;
            assert!(decrypt(key, &sealed[..cut], &mut Vec::new()).is_err(), "cut after the first chunk");
        }
        let mut longer = sealed.clone();
        longer.push(0);
        assert!(decrypt(key, longer.as_slice(), &mut Vec::new()).is_err());
        let other = b"fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210";
        assert!(decrypt(other, sealed.as_slice(), &mut Vec::new()).is_err());
    }
}

#[test]
fn the_backup_copies_the_chat_the_projects_and_the_settings_encrypted() {
    let temp = Temp::new();
    let (support, writer) = support(&temp.0);
    // A row still in the WAL file, not yet in webui.db itself: the snapshot must include it.
    writer.execute("INSERT INTO chat (body) VALUES ('after the checkpoint')", []).unwrap();
    let archive = backup(&support, "20261030-101500").unwrap();
    assert_eq!(archive, support.join("backups/earendel-20261030-101500.earendel-backup"));
    assert_eq!(std::fs::metadata(&archive).unwrap().permissions().mode() & 0o777, 0o600);
    let key = std::fs::read_to_string(support.join("backup.key")).unwrap();
    assert_eq!(key.trim().len(), 64);
    assert_eq!(std::fs::metadata(support.join("backup.key")).unwrap().permissions().mode() & 0o777, 0o600);
    let sealed = std::fs::read(&archive).unwrap();
    assert!(!sealed.windows(SECRET.len()).any(|w| w == SECRET.as_bytes()), "the archive is encrypted");
    assert_eq!(std::fs::read_dir(support.join("backups")).unwrap().count(), 1, "no plaintext left behind");
    assert!(!support.join("backup.lock").exists());

    // webui.db, chroma.sqlite3, data_level0.bin, notes.txt, main.py, .env
    assert_eq!(verify(&archive, &support).unwrap(), 6);
    let dest = temp.0.join("restored");
    assert_eq!(extract(&archive, &support, &dest).unwrap(), 6);
    let root = dest.join("earendel");
    let copy = rusqlite::Connection::open(root.join("open-webui/webui.db")).unwrap();
    let bodies: Vec<String> = copy.prepare("SELECT body FROM chat ORDER BY id").unwrap().query_map([], |r| r.get(0)).unwrap().map(Result::unwrap).collect();
    assert_eq!(bodies, [SECRET, "after the checkpoint"]);
    let chroma = rusqlite::Connection::open(root.join("open-webui/vector_db/chroma.sqlite3")).unwrap();
    assert_eq!(chroma.query_row("SELECT id FROM embeddings", [], |r| r.get::<_, String>(0)).unwrap(), "e1");
    assert_eq!(std::fs::read(root.join("open-webui/vector_db/0f3a/data_level0.bin")).unwrap(), vec![7u8; 5000]);
    assert_eq!(std::fs::read_to_string(root.join("open-webui/uploads/notes.txt")).unwrap(), "uploaded");
    assert_eq!(std::fs::read_to_string(root.join("Projects/p1/src/main.py")).unwrap(), "print('ciao')\n");
    assert_eq!(std::fs::read_to_string(root.join(".env")).unwrap(), "WEBUI_SECRET_KEY=s\n");
    for absent in ["open-webui/cache", "open-webui/open-webui.pid", "open-webui/webui.db-wal", "engine.log", "Projects/p1/hosts"] {
        assert!(std::fs::symlink_metadata(root.join(absent)).is_err(), "{absent} is not copied");
    }
    let manifest: Value = serde_json::from_slice(&std::fs::read(root.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(manifest["skipped"], json!(["Projects/p1/hosts"]));
    drop(writer);
}

#[test]
fn a_damaged_archive_or_another_key_is_refused() {
    let temp = Temp::new();
    let (support, _writer) = support(&temp.0);
    let archive = backup(&support, "20261030-101501").unwrap();
    let mut bytes = std::fs::read(&archive).unwrap();
    let middle = bytes.len() / 2;
    bytes[middle] ^= 0x40;
    let damaged = temp.0.join("damaged.earendel-backup");
    std::fs::write(&damaged, &bytes).unwrap();
    assert!(verify(&damaged, &support).is_err());
    std::fs::write(support.join("backup.key"), format!("{}\n", "ab".repeat(32))).unwrap();
    assert!(verify(&archive, &support).is_err());
    let restored = temp.0.join("restored");
    assert!(extract(&archive, &support, &restored).is_err());
    assert!(std::fs::read_dir(support.join("backups")).unwrap().flatten().all(|e| !e.file_name().to_string_lossy().starts_with(".work")));
}

#[test]
fn only_one_backup_runs_and_old_archives_are_pruned() {
    let temp = Temp::new();
    let (support, _writer) = support(&temp.0);
    std::fs::create_dir_all(support.join("backup.lock")).unwrap();
    std::fs::write(support.join("backup.lock/pid"), format!("{}\n", std::process::id())).unwrap();
    assert_eq!(backup(&support, "20261030-000000").unwrap_err(), "Una copia è già in corso.");
    // A lock whose process is gone is taken over.
    std::fs::write(support.join("backup.lock/pid"), "999999\n").unwrap();
    for n in 0..(KEEP + 2) {
        backup(&support, &format!("20261030-0000{n:02}")).unwrap();
    }
    let kept = archives(&support.join("backups"));
    assert_eq!(kept.len(), KEEP);
    assert!(kept[0].ends_with(format!("earendel-20261030-000002.{EXTENSION}")));
}

#[test]
fn extraction_never_writes_into_a_folder_with_files() {
    let temp = Temp::new();
    let (support, _writer) = support(&temp.0);
    let archive = backup(&support, "20261030-101502").unwrap();
    let busy = temp.0.join("busy");
    std::fs::create_dir_all(&busy).unwrap();
    std::fs::write(busy.join("mine.txt"), "keep").unwrap();
    assert!(extract(&archive, &support, &busy).is_err());
    assert_eq!(std::fs::read_to_string(busy.join("mine.txt")).unwrap(), "keep");
}

#[test]
fn the_backup_keeps_what_arc_remembers_and_the_person_chose() {
    let temp = Temp::new();
    let (support, _writer) = support(&temp.0);
    let kept = [
        ("memory/chat-1.json", "{\"facts\": [\"likes Rust\"]}"),
        ("learned/lesson-1.json", "{\"lesson\": \"run the tests\"}"),
        ("connectors.json", "{\"on\": [\"files\"]}"),
        ("cloud.json", "{\"enabled\": false}"),
        ("cloud-chats/chat-1.json", "{\"model\": \"local\"}"),
        ("arc-settings.json", "{\"terminal\": \"protected\"}"),
        ("prewarm-settings.json", "{}"),
        ("language", "en\n"),
    ];
    // Made again on this Mac, bound to it, or the backup's own files: never in the archive.
    let left_out = [
        ("web-search-key", "k"),
        ("connectors-key", "k"),
        ("engine-admin-key", "k"),
        ("chatgpt.json", "{}"),
        ("external-clients.json", "{}"),
        ("connectors-chat.json", "{}"),
        ("cloud-usage.json", "{}"),
        ("models/big.gguf", "weights"),
    ];
    for (path, body) in kept.iter().chain(left_out.iter()) {
        let file = support.join(path);
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        std::fs::write(file, body).unwrap();
    }
    let archive = backup(&support, "20261129-120000").unwrap();
    let dest = temp.0.join("restored");
    extract(&archive, &support, &dest).unwrap();
    let root = dest.join("earendel");
    for (path, body) in kept {
        assert_eq!(std::fs::read_to_string(root.join(path)).unwrap_or_default(), body, "{path} is in the backup");
    }
    for (path, _) in left_out.iter().chain([("backup.key", "")].iter()) {
        assert!(std::fs::symlink_metadata(root.join(path)).is_err(), "{path} is not in the backup");
    }
}

/// The names the host's code writes directly in the support folder: `support….join("name")` and
/// the `FILE`/`DIR` constants of the modules that keep a store there (not `.earendel/…`, which is
/// inside a project). Test modules are left out.
fn support_names_in_the_code() -> std::collections::BTreeSet<String> {
    fn walk(dir: &Path, out: &mut Vec<PathBuf>) {
        for entry in std::fs::read_dir(dir).unwrap().flatten() {
            let path = entry.path();
            let name = entry.file_name().to_string_lossy().into_owned();
            if path.is_dir() {
                if name != "tests" && name != "target" {
                    walk(&path, out);
                }
            } else if name.ends_with(".rs") && name != "tests.rs" && !name.ends_with("_tests.rs") {
                out.push(path);
            }
        }
    }
    let mut files = Vec::new();
    walk(&Path::new(env!("CARGO_MANIFEST_DIR")).join(".."), &mut files);
    let mut names = std::collections::BTreeSet::new();
    let literal = |rest: &str| rest.split('"').next().map(|s| s.split('/').next().unwrap_or("").to_string());
    for file in files {
        let text = std::fs::read_to_string(&file).unwrap();
        let code = match text.find("#[cfg(test)]\nmod tests {") {
            Some(at) => &text[..at],
            None => &text[..],
        };
        for (at, _) in code.match_indices(".join(\"") {
            let before = code[..at].trim_end();
            if before.ends_with("support") || before.ends_with("support_dir()") || before.ends_with("support()") {
                names.extend(literal(&code[at + ".join(\"".len()..]));
            }
        }
        for line in code.lines() {
            for prefix in ["pub const FILE: &str = \"", "pub const DIR: &str = \"", "pub const FILE_NAME: &str = \"", "pub const CHOICES_DIR: &str = \"", "pub const ADMIN_FILE: &str = \""] {
                if let Some(rest) = line.trim_start().strip_prefix(prefix) {
                    names.extend(literal(rest).filter(|n| !n.starts_with('.')));
                }
            }
        }
    }
    names
}

#[test]
fn every_store_in_the_support_folder_is_copied_or_left_out_on_purpose() {
    let names = support_names_in_the_code();
    // The scan finds what it must: a store kept by a constant and one joined in place.
    for known in ["memory", "learned", "arc-settings.json", "open-webui", "prewarm-settings.json", "backup.key"] {
        assert!(names.contains(known), "the scan finds {known}: {names:?}");
    }
    let undecided: Vec<&String> = names.iter().filter(|n| !ENTRIES.contains(&n.as_str()) && !NOT_COPIED.iter().any(|(m, _)| m == n)).collect();
    assert!(undecided.is_empty(), "add these to ENTRIES or to NOT_COPIED with the reason: {undecided:?}");
    for (name, _) in NOT_COPIED {
        assert!(!ENTRIES.contains(&name), "{name} is both copied and left out");
    }
}

#[test]
fn a_file_that_goes_away_during_the_copy_is_skipped_not_fatal() {
    let temp = Temp::new();
    let target = temp.0.join("stage");
    std::fs::create_dir_all(&target).unwrap();
    let mut staged = Staged { files: Vec::new(), skipped: Vec::new() };
    stage(&temp.0.join("gone.txt"), &target.join("gone.txt"), "Projects/p1/gone.txt", &mut staged).unwrap();
    assert_eq!(staged.skipped, ["Projects/p1/gone.txt"]);
    assert!(staged.files.is_empty());
}

#[test]
fn a_staging_folder_left_by_a_killed_backup_is_removed_later() {
    let temp = Temp::new();
    let (support, _writer) = support(&temp.0);
    let backups = support.join("backups");
    std::fs::create_dir_all(backups.join(".work-old/earendel")).unwrap();
    std::fs::write(backups.join(".work-old/earendel/.env"), "plaintext").unwrap();
    std::fs::create_dir_all(backups.join(".work-recent")).unwrap();
    let day_ago = std::time::SystemTime::now() - std::time::Duration::from_secs(2 * 86_400);
    std::fs::File::open(backups.join(".work-old")).unwrap().set_modified(day_ago).unwrap();
    backup(&support, "20261129-120001").unwrap();
    assert!(!backups.join(".work-old").exists(), "an old staging folder holds plaintext: removed");
    assert!(backups.join(".work-recent").exists(), "a recent one may belong to a running verify: kept");
}
