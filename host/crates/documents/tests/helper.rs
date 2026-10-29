//! The helper process the host runs for every document: same pages as in-process, and killed
//! at the time limit.

use earendel_documents::{extract_in_child, extract_in_thread, Kind, Limits, LIMITS};
use std::path::Path;

fn helper() -> &'static Path {
    Path::new(env!("CARGO_BIN_EXE_earendel-documents"))
}

fn fixture(name: &str) -> Vec<u8> {
    std::fs::read(Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures").join(name)).expect("fixture")
}

#[test]
fn the_helper_reads_what_the_thread_reads() {
    for (kind, name) in [(Kind::Pdf, "datasheet.pdf"), (Kind::Word, "notes.docx"), (Kind::Excel, "misure.xlsx"), (Kind::PowerPoint, "slides.pptx"), (Kind::Notebook, "analisi.ipynb")] {
        let bytes = fixture(name);
        let child = extract_in_child(helper(), kind, &bytes, &LIMITS).unwrap_or_else(|e| panic!("{name}: {e}"));
        let thread = extract_in_thread(kind, &bytes, &LIMITS).unwrap();
        assert_eq!(child.pages, thread.pages, "{name}");
    }
    assert_eq!(extract_in_child(helper(), Kind::Pdf, b"%PDF-1.4 broken", &LIMITS).unwrap_err(), "unreadable");
}

#[test]
fn the_helper_is_killed_at_the_time_limit() {
    let none = Limits { seconds: 0, ..LIMITS };
    let started = std::time::Instant::now();
    assert_eq!(extract_in_child(helper(), Kind::Pdf, &fixture("datasheet.pdf"), &none).unwrap_err(), "timed_out");
    assert!(started.elapsed().as_secs() < 5);
}
