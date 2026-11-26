//! An OCR call that must first compile Vision's text model (macOS dropped the compiled copy) takes
//! about a minute on a busy Mac: 72 s was the slowest measured (2026-11-26). The host waits for it
//! instead of killing it, which would cache nothing and fail every retry the same way. Its own
//! test binary: it sets EARENDEL_MEDIA_BIN for the whole process.

use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;

#[test]
fn an_ocr_as_slow_as_the_slowest_cold_compile_still_answers() {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("media-ocr-cold-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let fake = dir.join("earendel-media");
    let answer = r#"{"count": 2, "pages": [{"page": 1, "text": "uno"}, {"page": 2, "text": "due"}]}"#;
    std::fs::write(&fake, format!("#!/bin/sh\nsleep 73\necho '{answer}'\n")).unwrap();
    std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::env::set_var("EARENDEL_MEDIA_BIN", &fake);
    let scan = dir.join("scan.pdf");
    std::fs::write(&scan, b"%PDF-1.4").unwrap();
    let read = earendel_media::ocr_pdf(&scan, &[1, 2]);
    assert_eq!(read, Ok(vec![(1, "uno".to_string()), (2, "due".to_string())]));
    let _ = std::fs::remove_dir_all(&dir);
}
