//! SBPL goldens: every policy the Python workspace produces, regenerated in Rust byte for byte
//! (tests/rust_port/goldens/sbpl/, captured by tests/rust_port/sandbox/capture_sbpl_goldens.py),
//! plus the sha256 of all 192 `_policy` option combinations per host. Any difference is a
//! security finding, never an accepted change.
use std::path::PathBuf;

use earendel_sandbox::policy::{self, Host, Options, Tools, Writes};
use serde_json::Value;
use sha2::{Digest, Sha256};

const ROOT: &str = "/private/tmp/earendel-sbpl-golden/project";

fn goldens() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../tests/rust_port/goldens/sbpl")
}

fn text(value: &Value, placeholder: &str) -> String {
    value.as_str().expect("string").replace(placeholder, ROOT)
}

fn optional(value: &Value, placeholder: &str) -> Option<String> {
    value.as_str().map(|s| s.replace(placeholder, ROOT))
}

fn host(entry: &Value, placeholder: &str) -> Host {
    let tools = &entry["tools"];
    Host {
        root: ROOT.to_owned(),
        tools: Tools {
            python: text(&tools["python"], placeholder),
            rustc: optional(&tools["rustc"], placeholder),
            cargo: optional(&tools["cargo"], placeholder),
            node: optional(&tools["node"], placeholder),
            sandbox_exec: optional(&tools["sandbox-exec"], placeholder),
            clang: optional(&tools["clang"], placeholder),
            ffmpeg: optional(&tools["ffmpeg"], placeholder),
            ffprobe: optional(&tools["ffprobe"], placeholder),
        },
        lease_ports: entry["lease_ports"].as_array().unwrap().iter().map(|p| p.as_u64().unwrap() as u16).collect(),
    }
}

fn ports(value: &Value) -> Vec<i64> {
    value.as_array().map(|p| p.iter().map(|v| v.as_i64().unwrap()).collect()).unwrap_or_default()
}

fn options(value: &Value) -> Options {
    let flag = |name: &str| value[name].as_bool().unwrap_or(false);
    Options {
        loopback: flag("loopback"),
        gui: flag("gui"),
        compiler: flag("compiler"),
        children: flag("children"),
        writes: match value["writes"].as_str().unwrap_or("workspace") {
            "workspace" => Writes::Workspace,
            "private" => Writes::Private,
            "build" => Writes::Build,
            other => panic!("writes {other}"),
        },
        screen_capture: flag("screen_capture"),
        test_ports: ports(&value["test_ports"]),
    }
}

#[test]
fn every_profile_matches_its_python_golden_byte_for_byte() {
    let cases: Value = serde_json::from_str(&std::fs::read_to_string(goldens().join("cases.json")).unwrap()).unwrap();
    let placeholder = cases["placeholder"].as_str().unwrap();
    let mut compared = 0;
    let mut differences = Vec::new();
    for (name, entry) in cases["hosts"].as_object().unwrap() {
        let host = host(entry, placeholder);
        for (profile, case) in entry["profiles"].as_object().unwrap() {
            let produced = match case["kind"].as_str().unwrap() {
                "policy" => policy::policy(&host, &text(&case["private"], placeholder), &options(&case["options"])),
                "shell_policy" => {
                    let programs: Vec<String> = case["programs"].as_array().unwrap().iter().map(|p| text(p, placeholder)).collect();
                    policy::shell_policy(&host, &text(&case["private"], placeholder), &programs, &ports(&case["test_ports"]))
                }
                "migration_policy" => {
                    policy::migration_policy(&host, &text(&case["directory"], placeholder), &text(&case["sql"], placeholder))
                }
                other => panic!("kind {other}"),
            }
            .unwrap()
            .replace(ROOT, placeholder);
            let golden = std::fs::read_to_string(goldens().join(case["file"].as_str().unwrap())).unwrap();
            compared += 1;
            if produced != golden {
                differences.push(format!("{name}/{profile}"));
            }
        }
        let matrix = &entry["matrix"];
        let private = text(&matrix["private"], placeholder);
        for row in matrix["rows"].as_array().unwrap() {
            let produced = policy::policy(&host, &private, &options(&row["options"])).unwrap().replace(ROOT, placeholder);
            let digest: String = Sha256::digest(produced.as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
            compared += 1;
            if digest != row["sha256"].as_str().unwrap() {
                differences.push(format!("{name}/matrix {}", row["options"]));
            }
        }
    }
    assert!(compared >= 84 + 576, "compared {compared}");
    assert!(differences.is_empty(), "SECURITY FINDING: SBPL differs from Python for {differences:#?}");
}
