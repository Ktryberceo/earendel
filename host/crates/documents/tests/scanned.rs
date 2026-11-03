//! A scanned PDF (pages that are pictures, no text layer) reads through macOS Vision's OCR. The PDF
//! is drawn here by the media crate's fixture maker, never taken from a person.

use earendel_documents::{extract, Kind, READ_CHARS};
use std::path::{Path, PathBuf};

fn swiftc(source: &str, out: &Path) {
    let status = std::process::Command::new("swiftc")
        .args(["-O", "-parse-as-library", "-target", "arm64-apple-macosx13.0", "-o"])
        .arg(out)
        .arg(Path::new(env!("CARGO_MANIFEST_DIR")).join("../media").join(source))
        .status()
        .expect("swiftc");
    assert!(status.success(), "swiftc {source}");
}

#[test]
fn a_scanned_pdf_reads_by_ocr_and_says_where_the_text_came_from() {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("documents-scanned-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let (helper, maker) = (dir.join("earendel-media"), dir.join("make_fixtures"));
    swiftc("swift/earendel-media.swift", &helper);
    swiftc("tests/make_fixtures.swift", &maker);
    let scan = dir.join("verbale.pdf");
    let made = std::process::Command::new(&maker)
        .arg("scan")
        .arg(&scan)
        .args(["Verbale della riunione|Presenti: Rossi e Bianchi", "Seconda pagina|Scadenza 15 marzo 2027"])
        .status()
        .unwrap();
    assert!(made.success());
    let bytes = std::fs::read(&scan).unwrap();
    // Without the helper the pages stay empty and say so (as before).
    std::env::remove_var("EARENDEL_MEDIA_BIN");
    let plain = extract(Kind::Pdf, &bytes).unwrap();
    assert!(!plain.has_text());
    std::env::set_var("EARENDEL_MEDIA_BIN", &helper);
    let started = std::time::Instant::now();
    let doc = extract(Kind::Pdf, &bytes).unwrap();
    eprintln!("scanned PDF, 2 pages, read in {:?} (OCR included)", started.elapsed());
    assert_eq!(doc.pages.len(), 2);
    assert_eq!(doc.pages[0].text, "Verbale della riunione\nPresenti: Rossi e Bianchi");
    assert_eq!(doc.pages[1].text, "Seconda pagina\nScadenza 15 marzo 2027");
    let excerpt = doc.excerpt(1, READ_CHARS).unwrap();
    assert!(excerpt.text.starts_with("--- page 1 of 2: page 1, text read from the scanned image (OCR) ---\nVerbale"), "{}", excerpt.text);
    let _ = std::fs::remove_dir_all(&dir);
}
