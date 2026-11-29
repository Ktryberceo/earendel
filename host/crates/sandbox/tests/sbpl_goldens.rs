//! SBPL goldens: every policy the Python workspace produces, regenerated in Rust byte for byte
//! (tests/rust_port/goldens/sbpl/, captured by tests/rust_port/sandbox/capture_sbpl_goldens.py),
//! plus the sha256 of all 192 `_policy` option combinations per host. Any difference is a
//! security finding, never an accepted change, except the D10 lines (`policy::d10_lines`: the
//! stage-write denial and the run marker; the marker only in the migration policy) and the Rust-only
//! reads (`policy::read_additions`: pip's mime.types, the offline libraries), which must each appear
//! exactly once and are removed before the comparison.
use std::path::PathBuf;

use earendel_sandbox::policy::{self, Host, Options, PyPath, Tools, Writes};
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
        lease_ports: entry["lease_ports"]
            .as_array()
            .unwrap()
            .iter()
            .map(|p| p.as_u64().unwrap() as u16)
            .collect(),
    }
}

fn ports(value: &Value) -> Vec<i64> {
    value
        .as_array()
        .map(|p| p.iter().map(|v| v.as_i64().unwrap()).collect())
        .unwrap_or_default()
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

/// D10 (STATE.md, the sandbox review's fixes): the only lines the Rust text may add to Python's. Each
/// must appear exactly once; removing them must give Python's text byte for byte.
fn without_d10(produced: &str, private: &str, migration: bool, build: bool) -> Result<String, String> {
    // Build writes (run_command, run_shell) may also make project folders with admitted names,
    // change modes and run project scripts (collaudo 2026-11-26: `mkdir tests`, `chmod +x`),
    // written out here so a widening cannot pass unseen; never in any other policy.
    let build_lines = vec![
        format!("(allow file-write-create (require-all (vnode-type DIRECTORY) (subpath \"/private/tmp/earendel-sbpl-golden/project\") (require-not (regex #\"/([.][^/]*|([.][eE][aA][rR][eE][nN][dD][eE][lL]|[.][eE][aA][rR][eE][nN][dD][eE][lL]-[tT][mM][pP]|[bB][uU][iI][lL][dD]|__[pP][yY][cC][aA][cC][hH][eE]__|[nN][oO][dD][eE]_[mM][oO][dD][uU][lL][eE][sS]|[tT][aA][rR][gG][eE][tT])|([cC][rR][eE][dD][eE][nN][tT][iI][aA][lL][sS]|[sS][eE][cC][rR][eE][tT][sS]|[iI][dD]_[rR][sS][aA]|[iI][dD]_[eE][dD]25519|[iI][dD]_[dD][sS][aA]|[aA][uU][tT][hH][oO][rR][iI][zZ][eE][dD]_[kK][eE][yY][sS]|[kK][nN][oO][wW][nN]_[hH][oO][sS][tT][sS]|[kK][eE][yY][cC][hH][aA][iI][nN]|[kK][eE][yY][cC][hH][aA][iI][nN][sS])([.][^/]*)?|[^/]*([.][pP][eE][mM]|[.][kK][eE][yY]|[.][pP]12|[.][pP][fF][xX]|[.][kK][eE][yY][cC][hH][aA][iI][nN]|[.][kK][eE][yY][cC][hH][aA][iI][nN]-[dD][bB]))$\")) (require-not (regex #\"/[^/]*[:\\\\][^/]*$\")) (require-not (regex #\"^{}\"))))", ".".repeat(ROOT.chars().count() + 1 + 241)),
        "(allow file-write-mode (require-all (subpath \"/private/tmp/earendel-sbpl-golden/project\") (require-not (subpath \"/private/tmp/earendel-sbpl-golden/project/.earendel-tmp\"))))".to_owned(),
        "(allow process-exec (subpath \"/private/tmp/earendel-sbpl-golden/project\"))".to_owned(),
    ];
    assert_eq!(policy::build_write_additions(ROOT), build_lines, "policy::build_write_additions changed: review it here");
    if !build && build_lines.iter().any(|line| produced.split('\n').any(|l| l == line)) {
        return Err("a Build-writes line in a policy without Build writes".into());
    }
    let expected: Vec<String> = if migration {
        vec![policy::run_marker_line(private)]
    } else {
        policy::d10_lines(ROOT, private)
    };
    let mut lines: Vec<&str> = produced.split('\n').collect();
    let mut expected = expected;
    // Rust-only reads, written out here so a new one cannot pass unseen (librerie-offline,
    // 2026-11-25): pip's mime.types, Homebrew OpenSSL's CA files (cert.pem and certs/, never its
    // private/ or its configuration; check of 7d24670d), and the offline libraries when this Mac has them.
    let mut additions = vec![
        "(allow file-read* (literal \"/private/etc/apache2/mime.types\"))".to_owned(),
        "(allow file-read* (subpath \"/opt/homebrew/etc/ca-certificates\") (regex #\"^/opt/homebrew/etc/openssl[^/]*/(cert\\.pem|certs(/.*)?)$\"))".to_owned(),
    ];
    if let Some(packages) = earendel_sandbox::toolchains::offline_packages() {
        additions.push(format!("(allow file-read* (subpath {}))", policy::quote(&packages.to_string_lossy())));
    }
    assert_eq!(policy::read_additions(), additions, "policy::read_additions changed: review the new read here");
    expected.extend(additions);
    if build {
        expected.extend(build_lines);
    }
    for line in &expected {
        let count = lines.iter().filter(|l| **l == line.as_str()).count();
        if count != 1 {
            return Err(format!("D10 line {line:?} found {count} times"));
        }
        lines.retain(|l| *l != line.as_str());
    }
    Ok(lines.join("\n"))
}

#[test]
fn every_profile_matches_its_python_golden_byte_for_byte() {
    let cases: Value =
        serde_json::from_str(&std::fs::read_to_string(goldens().join("cases.json")).unwrap())
            .unwrap();
    let placeholder = cases["placeholder"].as_str().unwrap();
    let mut compared = 0;
    let mut differences = Vec::new();
    for (name, entry) in cases["hosts"].as_object().unwrap() {
        let host = host(entry, placeholder);
        for (profile, case) in entry["profiles"].as_object().unwrap() {
            let kind = case["kind"].as_str().unwrap();
            let private = text(
                if kind == "migration_policy" {
                    &case["directory"]
                } else {
                    &case["private"]
                },
                placeholder,
            );
            let produced = match kind {
                "policy" => policy::policy(
                    &host,
                    &text(&case["private"], placeholder),
                    &options(&case["options"]),
                ),
                "shell_policy" => {
                    let programs: Vec<String> = case["programs"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .map(|p| text(p, placeholder))
                        .collect();
                    policy::shell_policy(
                        &host,
                        &text(&case["private"], placeholder),
                        &programs,
                        &ports(&case["test_ports"]),
                    )
                }
                "migration_policy" => policy::migration_policy(
                    &host,
                    &text(&case["directory"], placeholder),
                    &text(&case["sql"], placeholder),
                ),
                other => panic!("kind {other}"),
            }
            .unwrap();
            let golden =
                std::fs::read_to_string(goldens().join(case["file"].as_str().unwrap())).unwrap();
            compared += 1;
            let build = kind == "shell_policy" || (kind == "policy" && case["options"]["writes"].as_str() == Some("build"));
            match without_d10(
                &produced,
                &PyPath::new(&private).as_string(),
                kind == "migration_policy",
                build,
            ) {
                Ok(python) if python.replace(ROOT, placeholder) == golden => {}
                Ok(_) => differences.push(format!("{name}/{profile}")),
                Err(missing) => differences.push(format!("{name}/{profile}: {missing}")),
            }
        }
        let matrix = &entry["matrix"];
        let private = text(&matrix["private"], placeholder);
        for row in matrix["rows"].as_array().unwrap() {
            let produced = policy::policy(&host, &private, &options(&row["options"])).unwrap();
            compared += 1;
            let build = row["options"]["writes"].as_str() == Some("build");
            let python = match without_d10(&produced, &PyPath::new(&private).as_string(), false, build) {
                Ok(python) => python.replace(ROOT, placeholder),
                Err(missing) => {
                    differences.push(format!("{name}/matrix {}: {missing}", row["options"]));
                    continue;
                }
            };
            let digest: String = Sha256::digest(python.as_bytes())
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect();
            if digest != row["sha256"].as_str().unwrap() {
                differences.push(format!("{name}/matrix {}", row["options"]));
            }
        }
    }
    assert!(compared >= 84 + 576, "compared {compared}");
    assert!(
        differences.is_empty(),
        "SECURITY FINDING: SBPL differs from Python for {differences:#?}"
    );
}
