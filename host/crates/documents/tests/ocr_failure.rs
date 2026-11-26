//! When Vision's OCR does not answer (the helper timed out, crashed or refused), the scanned pages
//! say so and why, instead of reading like a blank scan. Its own test binary: it sets the process
//! variable EARENDEL_MEDIA_BIN, which another test in the same binary would race on.

use earendel_documents::{extract, Kind, READ_CHARS};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

#[test]
fn a_scanned_pdf_whose_ocr_fails_says_so_and_why() {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("documents-ocr-failure-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    // A helper that answers as earendel-media does when it is killed at its limit.
    let fake = dir.join("earendel-media");
    std::fs::write(&fake, "#!/bin/sh\necho '{\"error\": \"timed_out\"}'\nexit 1\n").unwrap();
    std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::env::set_var("EARENDEL_MEDIA_BIN", &fake);
    let bytes = std::fs::read(Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/scan.pdf")).unwrap();
    let doc = extract(Kind::Pdf, &bytes).unwrap();
    assert!(!doc.has_text());
    let excerpt = doc.excerpt(1, READ_CHARS).unwrap();
    assert!(excerpt.text.starts_with("--- page 1 of "), "{}", excerpt.text);
    assert!(excerpt.text.lines().next().unwrap().ends_with(": page 1, a scanned image whose OCR failed (timed_out) ---"), "{}", excerpt.text);
    let _ = std::fs::remove_dir_all(&dir);
}
