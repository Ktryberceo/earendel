//! `POST /earendel/media` (docs/design/file-readers.md): the chat's upload handler asks the host to
//! read an attached recording, video, scanned PDF or picture of text, so the chat and the developer
//! job read them with the same code (earendel-media) and the same cache.
//!
//! Body `{"path", "name"?, "pages"?}`: an audio or video file → `{"ok", "text", "language",
//! "duration", "seconds_taken"}` (its transcript with times, a video's keyframes described); a PDF
//! with `pages` (1-based) → `{"ok", "pages": [[n, text], ...]}` by OCR; an image → `{"ok", "text"}`
//! by OCR. Same callers and key as the tables route (local programs with the host's local key, which
//! the chat's child gets as `EARENDEL_MEDIA_KEY`), and only files under the chat's uploads folder.

use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const ROUTE: &str = "/earendel/media";
pub const URL_ENV: &str = "EARENDEL_MEDIA_URL";
pub const KEY_ENV: &str = "EARENDEL_MEDIA_KEY";

/// One request. Blocking (a long recording takes minutes): run it off the loop.
pub fn answer(method: &str, body: &[u8], caller: &crate::web_search::Caller, key: Option<&str>, uploads: &Path) -> (i64, String) {
    answer_with(method, body, caller, key, uploads, &earendel_media::Engine::default())
}

pub fn answer_with<E: earendel_media::Speech + earendel_media::Sight>(method: &str, body: &[u8], caller: &crate::web_search::Caller, key: Option<&str>, uploads: &Path, engine: &E) -> (i64, String) {
    let reply = |code: i64, v: Value| (code, v.to_string());
    if let Some(reason) = crate::web_search::refusal(caller) {
        return reply(403, json!({"reason": reason}));
    }
    if method != "POST" {
        return reply(405, json!({"reason": "method"}));
    }
    let given = caller.authorization.strip_prefix("Bearer ").unwrap_or("").trim();
    if !key.is_some_and(|k| !given.is_empty() && k.len() == given.len() && k.bytes().zip(given.bytes()).fold(0u8, |a, (x, y)| a | (x ^ y)) == 0) {
        return reply(401, json!({"detail": "unauthorized"}));
    }
    let Ok(request) = serde_json::from_slice::<Value>(body) else { return reply(400, json!({"detail": "invalid JSON"})) };
    // The checked, resolved path is the one read (tables_route.rs: a link swapped in between).
    let asked = PathBuf::from(request["path"].as_str().unwrap_or(""));
    let path = match (std::fs::canonicalize(&asked), std::fs::canonicalize(uploads)) {
        (Ok(file), Ok(root)) if file.starts_with(&root) && file.is_file() => file,
        _ => return reply(403, json!({"ok": false, "reason": "outside_uploads", "detail": "Only files attached to the chat are read."})),
    };
    let name = request["name"].as_str().filter(|n| !n.is_empty()).map(str::to_string).unwrap_or_else(|| shown_name(&path));
    let failed = |reason: String| reply(200, json!({"ok": false, "reason": reason}));
    // Mail, calendars, contacts, .doc/.rtf/.odt/.webarchive, ePub and archives: the documents
    // crate's text, every page under its header, as the job's read_file shows it.
    if let Some(kind) = earendel_documents::Kind::of(&name).filter(|k| HOST_DOCUMENTS.contains(k)) {
        let document_error = |reason: &str| reply(200, json!({"ok": false, "reason": reason, "detail": earendel_documents::error_detail(reason)}));
        let bytes = match std::fs::metadata(&path) {
            Ok(m) if m.len() <= earendel_documents::MAX_DOCUMENT_BYTES as u64 => std::fs::read(&path).unwrap_or_default(),
            Ok(_) => return document_error("too_large"),
            Err(_) => return document_error("unreadable"),
        };
        return match earendel_documents::extract(kind, &bytes).and_then(|doc| doc.excerpt(1, usize::MAX).map(|e| (doc, e))) {
            Ok((doc, excerpt)) => reply(200, json!({"ok": true, "text": format!("{name}: {}\n{}", doc.summary(), excerpt.text)})),
            Err(reason) => document_error(&reason),
        };
    }
    if let Some(kind) = earendel_media::Kind::of(&name).or_else(|| earendel_media::Kind::of(&path.to_string_lossy())) {
        let sight = (kind == earendel_media::Kind::Video).then_some(engine as &dyn earendel_media::Sight);
        let progress = |step: earendel_media::Step| eprintln!("[earendel-host] media {name}: {step:?}");
        return match earendel_media::read_cached(&path, kind, engine, sight, &progress) {
            Ok(reading) => {
                eprintln!("[earendel-host] media {name}: read in {:.1} s ({:.0} s of {})", reading.seconds_taken, reading.duration, kind.name());
                reply(200, json!({"ok": true, "text": reading.text(&name), "language": reading.language, "duration": reading.duration, "seconds_taken": reading.seconds_taken, "missing": reading.missing}))
            }
            Err(reason) => failed(reason),
        };
    }
    if name.to_ascii_lowercase().ends_with(".pdf") {
        let pages: Vec<usize> = request["pages"].as_array().into_iter().flatten().filter_map(Value::as_u64).map(|n| n as usize).collect();
        return match earendel_media::ocr_pdf(&path, &pages) {
            Ok(read) => reply(200, json!({"ok": true, "pages": read.into_iter().map(|(n, t)| json!([n, t])).collect::<Vec<_>>()})),
            Err(reason) => failed(reason),
        };
    }
    if earendel_media::is_image(&name) {
        return match earendel_media::ocr_image(&path) {
            Ok(text) => reply(200, json!({"ok": true, "text": text})),
            Err(reason) => failed(reason),
        };
    }
    failed("unsupported".into())
}

/// The documents the chat's own loaders cannot read (Open WebUI needs `unstructured` for them).
const HOST_DOCUMENTS: [earendel_documents::Kind; 8] = [
    earendel_documents::Kind::Word,
    earendel_documents::Kind::PowerPoint,
    earendel_documents::Kind::Mail,
    earendel_documents::Kind::Calendar,
    earendel_documents::Kind::Contacts,
    earendel_documents::Kind::Legacy,
    earendel_documents::Kind::Epub,
    earendel_documents::Kind::Archive,
];

/// Open WebUI stores an upload as `<uuid>_<name>`: the name the person gave.
fn shown_name(path: &Path) -> String {
    let base = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    match base.split_once('_') {
        Some((id, rest)) if id.len() == 36 && id.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') => rest.to_string(),
        _ => base,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::web_search::Caller;

    fn local(key: &str) -> Caller {
        Caller { host: "127.0.0.1:47321".into(), authorization: format!("Bearer {key}"), ..Caller::default() }
    }

    struct Fake;

    impl earendel_media::Speech for Fake {
        fn transcribe(&self, _: &[u8]) -> Result<Value, String> {
            Ok(json!({"language": "italian", "segments": [{"start": 0.5, "end": 1.5, "text": "Ciao a tutti."}]}))
        }
    }

    impl earendel_media::Sight for Fake {
        fn describe(&self, _: &[u8]) -> Result<String, String> {
            Ok("Una diapositiva.".into())
        }
    }

    #[test]
    fn the_chat_gets_an_uploaded_recording_read_and_nothing_outside_its_uploads() {
        let root = std::env::temp_dir().join(format!("earendel-media-route-{}", std::process::id()));
        let uploads = root.join("uploads");
        std::fs::create_dir_all(&uploads).unwrap();
        let key = "k".repeat(64);
        let ask = |body: Value, caller: &Caller| {
            let (code, text) = answer_with("POST", body.to_string().as_bytes(), caller, Some(&key), &uploads, &Fake);
            (code, serde_json::from_str::<Value>(&text).unwrap())
        };
        let outside = root.join("altro.wav");
        std::fs::write(&outside, earendel_media::wav(&[0u8; 3200])).unwrap();
        assert_eq!(ask(json!({"path": outside}), &local(&key)).0, 403);
        assert_eq!(ask(json!({"path": uploads.join("../altro.wav")}), &local(&key)).0, 403);
        std::os::unix::fs::symlink(&outside, uploads.join("link.wav")).unwrap();
        assert_eq!(ask(json!({"path": uploads.join("link.wav")}), &local(&key)).0, 403);
        let file = uploads.join("0b1c2d3e-0000-4000-8000-123456789abc_nota.txt");
        std::fs::write(&file, "testo").unwrap();
        assert_eq!(ask(json!({"path": file}), &local("wrong")).0, 401);
        let page = Caller { origin: "http://evil.example".into(), ..local(&key) };
        assert_eq!(ask(json!({"path": file}), &page).0, 403);
        let (code, plain) = ask(json!({"path": file}), &local(&key));
        assert_eq!((code, plain), (200, json!({"ok": false, "reason": "unsupported"})));
        assert_eq!(shown_name(&file), "nota.txt");
        let ics = uploads.join("0b1c2d3e-0000-4000-8000-123456789abc_agenda.ics");
        std::fs::write(&ics, "BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Collaudo\nDTSTART:20261201T080000Z\nEND:VEVENT\nEND:VCALENDAR\n").unwrap();
        let (code, calendar) = ask(json!({"path": ics}), &local(&key));
        assert_eq!((code, calendar["text"].clone()), (200, json!("agenda.ics: calendar, 1 page\n--- page 1 of 1 ---\nCalendar, 1 event, in time order:\n- 2026-12-01 08:00 UTC: Collaudo")));
        let word = uploads.join("agreement.docx");
        let sample = include_bytes!("../../documents/tests/fixtures/amendment.docx");
        std::fs::write(&word, sample).unwrap();
        let (_, reading) = ask(json!({"path": word}), &local(&key));
        assert!(reading["text"].as_str().unwrap().contains("[1] Payment due in May"));
        std::fs::write(&word, b"not an Office archive").unwrap();
        let (_, error) = ask(json!({"path": word}), &local(&key));
        assert_eq!(error["reason"], "unreadable");
        assert!(error["detail"].as_str().unwrap().contains("damaged"));
        // Reading a real recording needs the Swift helper: without it the route says so in a reason.
        if earendel_media::helper().is_none() {
            let audio = uploads.join("0b1c2d3e-0000-4000-8000-123456789abc_riunione.wav");
            std::fs::write(&audio, earendel_media::wav(&[0u8; 32000])).unwrap();
            let (code, out) = ask(json!({"path": audio}), &local(&key));
            assert_eq!((code, out["ok"].clone(), out["reason"].clone()), (200, json!(false), json!("no_helper")));
        }
        let _ = std::fs::remove_dir_all(&root);
    }
}
