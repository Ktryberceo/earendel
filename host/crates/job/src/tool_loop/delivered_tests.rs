use super::*;

/// The Artefatti page lists what was delivered: the ZIP's own entries, read back from its
/// central directory (live test final6, job 10: the model's fixtures in build/test_files showed).
#[test]
fn the_delivered_files_are_the_zips_entries() {
    let mut zip = earendel_sandbox::artifacts::ZipWriter::default();
    zip.add("contatore_file.py", b"print(1)\n", 0o644).unwrap();
    zip.add("build/app", b"\xcf\xfa", 0o755).unwrap();
    zip.add("dati/città.txt", b"x", 0o644).unwrap();
    let bytes = zip.finish();
    assert_eq!(zip_names(&bytes), vec!["contatore_file.py", "build/app", "dati/città.txt"]);
    assert_eq!(zip_names(b"not a zip"), Vec::<String>::new());
    assert_eq!(zip_names(&bytes[..bytes.len() - 3]), Vec::<String>::new(), "a cut archive names nothing");
}
