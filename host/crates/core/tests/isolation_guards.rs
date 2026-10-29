//! Test isolation for the core crate's one host-state file, `skill_usage`'s `usage.json` (default
//! under the real `~/Library/Application Support/Earendel/SkillUsage`): under
//! `EARENDEL_TEST_ISOLATION=1` reading and writing the real file are refused before any file
//! operation; a scratch file works.

use earendel_core::skill_usage::{self, pyval::Py};
use serde_json::json;
use std::path::PathBuf;

fn real_file() -> PathBuf {
    pycompat::isolation::account_home().expect("account home").join("Library/Application Support/Earendel/SkillUsage/usage.json")
}

#[test]
fn usage_file_is_refused_in_the_real_folder_and_works_in_scratch() {
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
    let data = Py::from_value(&json!({"jobs": {}})).unwrap();
    let load = skill_usage::load(&real_file()).map(|_| ());
    assert!(load.is_err_and(|e| e.kind == "PermissionError"));
    let save = skill_usage::save(&real_file(), &data, skill_usage::MAX_JOBS);
    assert!(save.is_err_and(|e| e.kind == "PermissionError"));
    let recorded = skill_usage::record_read(&json!("job-1"), &json!("skill-a"), &real_file(), &json!(1.0), skill_usage::MAX_JOBS);
    assert!(recorded.is_err_and(|e| e.kind == "PermissionError"));

    let scratch = std::env::temp_dir().join(format!("earendel-isolation-usage-{}", std::process::id())).join("SkillUsage/usage.json");
    skill_usage::save(&scratch, &data, skill_usage::MAX_JOBS).unwrap();
    skill_usage::record_read(&json!("job-1"), &json!("skill-a"), &scratch, &json!(1.0), skill_usage::MAX_JOBS).unwrap();
    assert!(skill_usage::load(&scratch).is_ok());
    let _ = std::fs::remove_dir_all(scratch.parent().unwrap().parent().unwrap());
}
