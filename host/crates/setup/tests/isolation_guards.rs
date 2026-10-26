//! Test isolation for the setup crate's one Application Support target, the failure export's
//! fallback `~/Library/Application Support/Earendel/Diagnostics`: under
//! `EARENDEL_TEST_ISOLATION=1` the real folder is refused before it is created or written; a
//! scratch destination receives the archive.

use earendel_setup::setup_diagnostics::Diagnostics;

#[test]
fn failure_export_refuses_the_real_support_folder() {
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
    let scratch = std::env::temp_dir().join(format!("earendel-isolation-setup-{}", std::process::id()));
    let diagnostics = Diagnostics::new(Some(&scratch.join("runs"))).unwrap();
    let real = pycompat::isolation::account_home().unwrap().join("Library/Application Support/Earendel/Diagnostics");
    assert!(earendel_host::resident_model::io::guard_path(&real).is_err());
    let refused = diagnostics.export_failure(Some(&real));
    assert!(refused.is_err_and(|e| e.is("OSError")), "the real folder was not refused");
    let archive = diagnostics.export_failure(Some(&scratch.join("out"))).unwrap();
    assert!(archive.starts_with(scratch.join("out")) && archive.is_file());
    let _ = std::fs::remove_dir_all(&scratch);
}
