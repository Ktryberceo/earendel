//! Offline Python and Node libraries for jobs (librerie-offline, 2026-11-25).
//!
//! The curated folder ([`crate::toolchains::offline_packages`], filled by
//! `scripts/offline-packages.sh`) holds a wheelhouse per interpreter (`python/cp312`, `python/cp315`)
//! and an npm cache (`npm/cache`), pinned by hashes recorded in the repository. A job reads them and
//! never writes in them:
//! - pip finds wheels only there (`PIP_NO_INDEX`, `PIP_FIND_LINKS` as a percent-encoded file URL,
//!   because pip splits the variable on whitespace and the folder is in «Application Support»);
//!   the venv lives in `build/venv`, where the sandbox may write;
//! - npm runs `--offline` on a clone of the cache in `build/.npm-cache` (a read-only cache fails
//!   with ENOTCACHED); packages go to `build/node_modules` (`npm install --prefix build`), which
//!   `NODE_PATH` lets `require` find from the project root;
//! - `install_package` installs a listed package with the same commands, in the job's sandbox, and
//!   answers plainly for a name that is not there, with the closest names that are.

use std::path::{Path, PathBuf};

use serde_json::{json, Value};

/// Where a job's venv and node packages live (inside `build/`, the only folder a run may write).
pub const VENV: &str = "build/venv";
pub const NODE_PREFIX: &str = "build";
pub const NPM_CACHE: &str = "build/.npm-cache";

/// `cp312` for `/…/bin/python3.12` (the resolved interpreter), else from its `lib/python3.N`.
pub fn python_tag(python: &str) -> Option<String> {
    let minor = |name: &str| -> Option<String> {
        let rest = name.strip_prefix("python3.")?;
        (!rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit())).then(|| format!("cp3{rest}"))
    };
    let path = Path::new(python);
    if let Some(tag) = path.file_name().and_then(|n| n.to_str()).and_then(minor) {
        return Some(tag);
    }
    let lib = path.parent()?.parent()?.join("lib");
    let mut tags: Vec<String> = std::fs::read_dir(lib).ok()?.flatten()
        .filter_map(|e| e.file_name().to_str().and_then(minor)).collect();
    tags.sort();
    (tags.len() == 1).then(|| tags.remove(0))
}

/// A `file://` URL with every byte outside the unreserved set and `/` percent-encoded.
pub fn file_url(path: &Path) -> String {
    let mut url = String::from("file://");
    for byte in path.to_string_lossy().bytes() {
        if byte.is_ascii_alphanumeric() || b"/-._~".contains(&byte) {
            url.push(byte as char);
        } else {
            url.push_str(&format!("%{byte:02X}"));
        }
    }
    url
}

/// The wheelhouse of this interpreter, when the folder has one.
pub fn wheelhouse(packages: &Path, python: &str) -> Option<PathBuf> {
    let dir = packages.join("python").join(python_tag(python)?);
    crate::toolchains::python_ready(packages, &dir).then_some(dir)
}

/// An ecosystem not in place yet: `package_mirror_downloading` with how far, while `status.json`
/// says its download is under way (queued, downloading, paused, failed: not `ready`), in a sentence
/// for the person; else `package_mirror_unavailable`.
pub fn not_in_place(dir: &Path, ecosystem: &str, name: &str) -> Value {
    let (keys, label): (&[&str], &str) = match ecosystem {
        "pip" => (&["python", "pip"], "Python"),
        "cargo" => (&["cargo", "crates", "rust"], "Rust"),
        _ => (&["npm", "node"], "Node"),
    };
    let status = crate::toolchains::mirror_status(dir);
    let name = pycompat::text::head(name, 100);
    match keys.iter().find_map(|k| status.get(*k)).filter(|s| s.get("state").and_then(Value::as_str) != Some("ready")) {
        Some(entry) => {
            let percent = entry.get("percent").and_then(Value::as_f64).unwrap_or(0.0).floor() as i64;
            json!({"ok": false, "reason": "package_mirror_downloading", "package": name, "ecosystem": ecosystem,
                   "state": entry.get("state").cloned().unwrap_or(Value::Null), "percent": percent,
                   "detail": earendel_i18n::trf!("Le librerie {} si stanno ancora scaricando ({}%): posso installare {} tra qualche minuto.", label, percent, name)})
        }
        None => {
            let runtime = match ecosystem {
                "pip" => "python",
                "cargo" => "rust",
                _ => "node",
            };
            let (_, _, _, _, instead) = kind(runtime).unwrap_or(("", &[], "", "", "the standard library"));
            json!({"ok": false, "reason": "package_mirror_unavailable", "package": name, "ecosystem": ecosystem,
                   "detail": format!("The offline {label} libraries are not on this Mac, so {name} cannot be installed here. Use only {instead}, and say so in the delivery.")})
        }
    }
}

/// A runtime's ecosystem: its name in the mirror, its keys in `status.json`, its label, some of its
/// libraries, and what a job uses without them.
fn kind(runtime: &str) -> Option<(&'static str, &'static [&'static str], &'static str, &'static str, &'static str)> {
    Some(match runtime {
        "node" => ("npm", &["npm", "node"], "Node", "express, ws, commander, jest, vitest", "Node.js built-in modules (node:http, node:test, node:assert, node:fs)"),
        "rust" => ("cargo", &["cargo", "crates", "rust"], "Rust", "the crates for Cargo", "the Rust standard library with rustc"),
        "python" => ("pip", &["python", "pip"], "Python", "numpy, pandas, requests, flask", "the Python standard library"),
        _ => return None,
    })
}

/// What a job of `runtime` (`node`, `rust`, `python`) is told when its ecosystem of the mirror is not
/// in place: which libraries, why (still downloading and how far, a failed download tried again, not
/// on this Mac), and what to do instead; `None` when they are there or the runtime has none. Live,
/// 2026-11-26: a job that was told «express and vitest are in the offline mirror» while only the Python
/// wheels had arrived searched the disk for them for its whole budget.
pub fn missing_libraries(dir: &Path, runtime: &str) -> Option<String> {
    let (eco, keys, label, examples, instead) = kind(runtime)?;
    let ready = match eco {
        "pip" => std::fs::read_dir(dir.join("python")).ok().is_some_and(|tags| tags.flatten().any(|t| crate::toolchains::python_ready(dir, &t.path()))),
        other => crate::toolchains::has_ecosystem(dir, other),
    };
    if ready {
        return None;
    }
    let status = crate::toolchains::mirror_status(dir);
    let why = match keys.iter().find_map(|k| status.get(*k)) {
        Some(entry) if entry.get("state").and_then(Value::as_str) == Some("failed") => "their download failed and is tried again in a minute".to_string(),
        Some(entry) => format!("still downloading, about {}%", entry.get("percent").and_then(Value::as_f64).unwrap_or(0.0).floor() as i64),
        None => "they are not on this Mac".to_string(),
    };
    Some(format!("Right now the offline {label} libraries ({examples}) are not available: {why}. Unless the job's terminal reaches the official registries (its instructions say so), use only {instead}, say so in the delivery, and do not search the disk for them."))
}

/// The ecosystem a request names (`pip`, `npm`, `cargo`), or None for «any».
pub fn requested(ecosystem: &str) -> Option<&'static str> {
    match ecosystem {
        "pip" | "python" | "pypi" => Some("pip"),
        "npm" | "node" | "js" => Some("npm"),
        "cargo" | "rust" | "crates" => Some("cargo"),
        _ => None,
    }
}

/// That ecosystem is in place in `packages` for this Python.
pub fn in_place(packages: &Path, python: &str, ecosystem: &str) -> bool {
    match ecosystem {
        "pip" => wheelhouse(packages, python).is_some(),
        other => crate::toolchains::has_ecosystem(packages, other),
    }
}

/// The job's venv interpreter (`build/venv/bin/python`) when it is a venv of the host's own Python
/// (same resolved file): run_command and python_test then see the libraries installed in it.
pub fn venv_python(root: &str, python: &str) -> Option<String> {
    let venv = format!("{root}/{VENV}/bin/python");
    let real = |p: &str| crate::sweep::py_realpath(p);
    (Path::new(&venv).is_file() && real(&venv) == real(python)).then_some(venv)
}

/// True when `path` is a symbolic link (not followed). The model writes in build/, so the host
/// never follows a link there.
fn is_link(path: &Path) -> bool {
    std::fs::symlink_metadata(path).is_ok_and(|m| m.file_type().is_symlink())
}

/// A venv made in run_shell by `python3 -m venv build/<name>` records the run's private PATH folder
/// (`.earendel/bin-<id>`, removed after the run) as its home when the interpreter is not a framework
/// build (the app's bundled 3.12): its `bin/python3.12` then points nowhere. After each shell run the
/// host repoints such venvs (one level under build/) at the real interpreter. Returns how many.
pub fn repair_venvs(root: &str, python: &str) -> usize {
    let dead = format!("{root}/.earendel/bin-");
    let real = crate::sweep::py_realpath(python);
    let Some(home) = Path::new(&real).parent().map(|p| p.to_string_lossy().into_owned()) else { return 0 };
    let build = PathBuf::from(format!("{root}/build"));
    if is_link(&build) {
        return 0;
    }
    let Ok(entries) = std::fs::read_dir(&build) else { return 0 };
    let mut repaired = 0;
    for entry in entries.flatten() {
        let venv = entry.path();
        let cfg = venv.join("pyvenv.cfg");
        if is_link(&venv) || is_link(&cfg) || is_link(&venv.join("bin")) || !cfg.is_file() {
            continue;
        }
        let Ok(text) = std::fs::read_to_string(&cfg) else { continue };
        if !text.lines().any(|l| l.split_once('=').is_some_and(|(k, v)| k.trim() == "home" && v.trim().starts_with(&dead))) {
            continue;
        }
        let fixed: String = text.lines().map(|l| match l.split_once('=') {
            Some((k, _)) if k.trim() == "home" => format!("home = {home}\n"),
            _ => format!("{l}\n"),
        }).collect();
        let Ok(links) = std::fs::read_dir(venv.join("bin")) else { continue };
        for link in links.flatten() {
            let path = link.path();
            if std::fs::read_link(&path).is_ok_and(|t| t.to_string_lossy().starts_with(&dead)) {
                let _ = std::fs::remove_file(&path);
                let _ = std::os::unix::fs::symlink(&real, &path);
            }
        }
        if std::fs::write(&cfg, fixed).is_ok() {
            repaired += 1;
        }
    }
    repaired
}

/// The variables a job run gets beside `EARENDEL_OFFLINE_PACKAGES`.
pub fn environment(packages: &Path, root: &str, python: &str) -> Vec<(String, String)> {
    let mut env: Vec<(String, String)> = Vec::new();
    if let Some(wheels) = wheelhouse(packages, python) {
        env.extend([
            ("PIP_NO_INDEX".into(), "1".into()),
            ("PIP_ONLY_BINARY".into(), ":all:".into()),
            ("PIP_FIND_LINKS".into(), file_url(&wheels)),
            ("PIP_DISABLE_PIP_VERSION_CHECK".into(), "1".into()),
            ("PIP_NO_CACHE_DIR".into(), "1".into()),
        ]);
    }
    if packages.join("npm/cache").is_dir() {
        env.extend([
            ("npm_config_offline".into(), "true".into()),
            ("npm_config_cache".into(), format!("{root}/{NPM_CACHE}")),
            ("npm_config_update_notifier".into(), "false".into()),
            ("npm_config_audit".into(), "false".into()),
            ("npm_config_fund".into(), "false".into()),
            ("NODE_PATH".into(), format!("{root}/{NODE_PREFIX}/node_modules")),
        ]);
    }
    env
}

/// The variables of a run whose pip, npm and cargo download from the official registries through
/// the host's proxy on `port` ([`crate::registry_proxy`]): nothing forces them offline, each names
/// its registry and the proxy, and the mirror (`packages`) stays beside them where the tool can use
/// both: pip also looks in the wheelhouse; npm asks the registry for each package's document
/// (`prefer-online`: the cache clone's documents list only the mirror's versions, and hid every other
/// one, ETARGET for express@4.21.2) and still takes a tarball it already holds from the cache.
pub fn registry_environment(packages: Option<&Path>, root: &str, python: &str, port: u16) -> Vec<(String, String)> {
    let mut env: Vec<(String, String)> = vec![
        ("PIP_INDEX_URL".into(), "https://pypi.org/simple".into()),
        ("PIP_DISABLE_PIP_VERSION_CHECK".into(), "1".into()),
        ("PIP_NO_CACHE_DIR".into(), "1".into()),
    ];
    if let Some(wheels) = packages.and_then(|p| wheelhouse(p, python)) {
        env.push(("PIP_FIND_LINKS".into(), file_url(&wheels)));
    }
    let url = crate::registry_proxy::url(port);
    env.extend([
        ("npm_config_registry".into(), "https://registry.npmjs.org/".into()),
        ("npm_config_prefer_online".into(), "true".into()),
        ("npm_config_cache".into(), format!("{root}/{NPM_CACHE}")),
        ("npm_config_update_notifier".into(), "false".into()),
        ("npm_config_audit".into(), "false".into()),
        ("npm_config_fund".into(), "false".into()),
        ("npm_config_proxy".into(), url.clone()),
        ("npm_config_https_proxy".into(), url),
        ("NODE_PATH".into(), format!("{root}/{NODE_PREFIX}/node_modules")),
        ("CARGO_HTTP_PROXY".into(), format!("127.0.0.1:{port}")),
    ]);
    env.extend(crate::registry_proxy::environment(port));
    env
}

/// The folders put first on run_shell's PATH: the venv's and the node packages' programs
/// (`pip`, `pytest`, `vitest`, `tsc`), once they exist. Both are inside `build/`.
pub fn shell_path_prefix(root: &str) -> String {
    format!("{root}/{VENV}/bin:{root}/{NODE_PREFIX}/node_modules/.bin:")
}

/// npm's command-line scripts beside a node binary, in the first of these that has both:
/// `<prefix>/lib/node_modules/npm` (nvm, the official tarball, the app's toolchain pack),
/// `<prefix>/libexec/lib/node_modules/npm` (a Homebrew keg, `Cellar/node/V/bin/node`), and
/// `<brew prefix>/lib/node_modules/npm` (the folder above `Cellar`). Homebrew's node has no npm under
/// its own `lib` (collaudo-unica, 2026-11-25): npm was never on run_shell's PATH there.
pub fn npm_scripts(node: &str) -> Vec<(&'static str, String)> {
    let real = PathBuf::from(crate::sweep::py_realpath(node));
    let Some(prefix) = real.parent().and_then(Path::parent) else { return Vec::new() };
    let mut packages = vec![prefix.join("lib/node_modules/npm"), prefix.join("libexec/lib/node_modules/npm")];
    if let Some(brew) = prefix.ancestors().find(|a| a.file_name().is_some_and(|n| n == "Cellar")).and_then(Path::parent) {
        packages.push(brew.join("lib/node_modules/npm"));
    }
    let scripts = [("npm", "npm-cli.js"), ("npx", "npx-cli.js")];
    packages
        .into_iter()
        .find(|package| scripts.iter().all(|(_, file)| package.join("bin").join(file).is_file()))
        .map(|package| {
            scripts.iter()
                .map(|(name, file)| (*name, crate::sweep::py_realpath(&package.join("bin").join(file).to_string_lossy())))
                .collect()
        })
        .unwrap_or_default()
}

/// Clone the read-only cache into `build/.npm-cache` once per project: an APFS clone (`cp -c`)
/// costs about 2 s and no disk; on another volume it is a plain copy.
pub fn ensure_npm_cache(packages: &Path, root: &str) -> std::io::Result<bool> {
    let source = packages.join("npm/cache");
    let target = PathBuf::from(format!("{root}/{NPM_CACHE}"));
    if !source.is_dir() {
        return Ok(false);
    }
    let build = PathBuf::from(format!("{root}/build"));
    let partial = target.with_extension("partial");
    if [&build, &target, &partial].iter().any(|p| is_link(p)) {
        return Err(std::io::Error::other("a link in build/ is not followed"));
    }
    if target.is_dir() {
        return Ok(true);
    }
    std::fs::create_dir_all(&build)?;
    let _ = std::fs::remove_dir_all(&partial);
    for flags in [&["-cR"][..], &["-R"][..]] {
        let status = std::process::Command::new("/bin/cp").args(flags).arg(&source).arg(&partial).status()?;
        if status.success() {
            std::fs::rename(&partial, &target)?;
            return Ok(true);
        }
        if !is_link(&partial) {
            let _ = std::fs::remove_dir_all(&partial);
        }
    }
    Err(std::io::Error::other("npm cache copy failed"))
}

/// A command line that will run npm or npx (the cache must exist before it starts).
pub fn mentions_npm(script: &str) -> bool {
    script.split(|c: char| !(c.is_ascii_alphanumeric() || c == '-' || c == '_')).any(|w| w == "npm" || w == "npx")
}

/// PEP 503 name: lower case, runs of `-_.` as one `-`.
pub fn normalize_python(name: &str) -> String {
    let mut out = String::new();
    for c in name.trim().to_lowercase().chars() {
        if matches!(c, '-' | '_' | '.') {
            if !out.ends_with('-') {
                out.push('-');
            }
        } else {
            out.push(c);
        }
    }
    out
}

/// The package name without a version requirement or extras (`pandas==3.1`, `fastapi[all]`,
/// `express@5`, `@types/node@1` keeps its scope).
pub fn bare_name(name: &str) -> String {
    let name = name.trim();
    let (scope, rest) = match name.strip_prefix('@') {
        Some(rest) => ("@", rest),
        None => ("", name),
    };
    let end = rest.find(|c: char| matches!(c, '=' | '<' | '>' | '!' | '~' | '[' | ' ' | ';' | '@')).unwrap_or(rest.len());
    format!("{scope}{}", &rest[..end])
}

/// The listed names of one ecosystem in the folder's manifest: `pip` (for this interpreter),
/// `npm`, `cargo`.
pub fn listed(packages: &Path, python: &str, ecosystem: &str) -> Vec<(String, String)> {
    let Ok(text) = std::fs::read(packages.join("manifest.json")) else { return Vec::new() };
    let Ok(manifest) = serde_json::from_slice::<Value>(&text) else { return Vec::new() };
    let rows = match ecosystem {
        "pip" => python_tag(python).and_then(|tag| manifest.get("python")?.get(tag).cloned()),
        "npm" => manifest.get("npm").cloned(),
        "cargo" => manifest.get("crates").cloned(),
        _ => None,
    };
    rows.and_then(|r| r.as_array().cloned()).unwrap_or_default().iter()
        .filter_map(|row| Some((row.get("name")?.as_str()?.to_owned(), row.get("version")?.as_str()?.to_owned())))
        .collect()
}

fn same(ecosystem: &str, a: &str, b: &str) -> bool {
    match ecosystem {
        "pip" => normalize_python(a) == normalize_python(b),
        "cargo" => a.replace('-', "_").eq_ignore_ascii_case(&b.replace('-', "_")),
        _ => a == b,
    }
}

fn distance(a: &str, b: &str) -> usize {
    let b: Vec<char> = b.chars().collect();
    let mut row: Vec<usize> = (0..=b.len()).collect();
    for (i, ca) in a.chars().enumerate() {
        let mut previous = row[0];
        row[0] = i + 1;
        for j in 0..b.len() {
            let current = row[j + 1];
            row[j + 1] = (row[j + 1] + 1).min(row[j] + 1).min(previous + usize::from(ca != b[j]));
            previous = current;
        }
    }
    row[b.len()]
}

/// Up to five listed names close to `name`: containing it or contained in it, or within a third
/// of its length in edit distance; nearest first.
pub fn close_names(name: &str, names: &[String]) -> Vec<String> {
    let wanted = name.to_lowercase();
    let mut scored: Vec<(usize, &String)> = names.iter().filter_map(|candidate| {
        let lower = candidate.to_lowercase();
        let d = distance(&wanted, &lower);
        let near = lower.contains(&wanted) || (wanted.contains(&lower) && lower.len() >= 3) || d <= (wanted.len() / 3).max(1);
        near.then_some((d, candidate))
    }).collect();
    scored.sort();
    scored.dedup_by(|a, b| a.1 == b.1);
    scored.into_iter().take(5).map(|(_, n)| n.clone()).collect()
}

/// The Python tags (`cp312`, …) whose wheels in the folder's manifest include `name`.
pub fn python_tags_listing(packages: &Path, name: &str) -> Vec<String> {
    let Ok(text) = std::fs::read(packages.join("manifest.json")) else { return Vec::new() };
    let Ok(manifest) = serde_json::from_slice::<Value>(&text) else { return Vec::new() };
    let Some(tags) = manifest.get("python").and_then(Value::as_object) else { return Vec::new() };
    tags.iter()
        .filter(|(tag, rows)| tag.starts_with("cp3") && rows.as_array().is_some_and(|rows| rows.iter().any(|r| r["name"].as_str().is_some_and(|n| same("pip", n, name)))))
        .map(|(tag, _)| tag.clone())
        .collect()
}

/// Which ecosystem a name belongs to when the caller did not say: the first that lists it.
pub fn find(packages: &Path, python: &str, name: &str, ecosystem: &str) -> Result<(String, String, String), Value> {
    let ecosystems: Vec<&str> = match ecosystem {
        "pip" | "python" | "pypi" => vec!["pip"],
        "npm" | "node" | "js" => vec!["npm"],
        "cargo" | "rust" | "crates" => vec!["cargo"],
        _ => vec!["pip", "npm", "cargo"],
    };
    let bare = bare_name(name);
    let mut close = Vec::new();
    for eco in &ecosystems {
        let rows = listed(packages, python, eco);
        if let Some((found, version)) = rows.iter().find(|(n, _)| same(eco, n, &bare)) {
            return Ok(((*eco).to_owned(), found.clone(), version.clone()));
        }
        let names: Vec<String> = rows.into_iter().map(|(n, _)| n).collect();
        close.extend(close_names(&bare, &names).into_iter().map(|n| format!("{n} ({eco})")));
    }
    // The copy holds the name for another Python only (its wheels are built per interpreter): saying
    // «not in the offline mirror» sent the model to other libraries for a package that is there
    // (pyyaml for cp312 while the job ran Homebrew's 3.15).
    if ecosystems.contains(&"pip") && listed(packages, python, "pip").is_empty() {
        let others = python_tags_listing(packages, &bare);
        if !others.is_empty() {
            let version = |tag: &str| format!("3.{}", &tag[3..]);
            let mine = python_tag(python).map(|t| version(&t)).unwrap_or_else(|| "this one".to_owned());
            let theirs: Vec<String> = others.iter().map(|t| version(t)).collect();
            return Err(json!({"ok": false, "reason": "python_not_in_mirror", "package": pycompat::text::head(&bare, 100),
                "python": mine, "mirror_pythons": theirs,
                "detail": format!("The offline copy has {} for Python {} only, and this job's Python is {}: its wheels cannot be installed here without the internet. Use the standard library, or a pure-Python file of your own, and say so in the delivery.", pycompat::text::head(&bare, 100), theirs.join(", "), mine)}));
        }
    }
    close.truncate(5);
    Err(json!({"ok": false, "reason": "not_available_offline", "package": pycompat::text::head(&bare, 100),
        "close": close,
        "detail": format!("{} is not in the offline mirror: nothing can be downloaded here. Use one of the close names, another listed library (skill offline-packages), or the standard library.", pycompat::text::head(&bare, 100))}))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Live, 2026-11-26 16:50 (build ce4ad10e): «an Express API with vitest tests» on Medium found no
    /// `express` and no `vitest`, spent its turns looking inside offline-packages/ (only python/ was
    /// there) and delivered failing tests. What a job reads where an ecosystem is not in place: which
    /// libraries, why, how far, and what to do instead.
    #[test]
    fn a_job_is_told_which_libraries_are_missing_and_why() {
        let dir = std::env::temp_dir().join(format!("earendel-missing-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("python/cp312")).unwrap();
        std::fs::write(dir.join("status.json"), r#"{"python": {"state": "ready", "percent": 100}, "npm": {"state": "downloading", "percent": 37}, "cargo": {"state": "failed", "percent": 12}}"#).unwrap();
        std::fs::write(dir.join("python/cp312/.verified"), "x").unwrap();
        let node = missing_libraries(&dir, "node").expect("npm is not in place");
        assert!(node.contains("express") && node.contains("vitest") && node.contains("still downloading, about 37%"), "{node}");
        assert!(node.contains("built-in modules") && node.contains("say so in the delivery") && node.contains("do not search"), "{node}");
        let rust = missing_libraries(&dir, "rust").expect("crates are not in place");
        assert!(rust.contains("download failed") && rust.contains("standard library"), "{rust}");
        assert_eq!(missing_libraries(&dir, "python"), None, "the wheels are there");
        assert_eq!(missing_libraries(&dir, "shell"), None);
        // No download tracks it and nothing is there: not on this Mac, no percent.
        std::fs::write(dir.join("status.json"), r#"{"python": {"state": "ready", "percent": 100}}"#).unwrap();
        let absent = missing_libraries(&dir, "node").unwrap();
        assert!(absent.contains("not on this Mac") && !absent.contains('%'), "{absent}");
        // In place: nothing to say.
        std::fs::create_dir_all(dir.join("npm/cache")).unwrap();
        assert_eq!(missing_libraries(&dir, "node"), None);
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// install_package_through_the_job_workspace_uses_the_offline_mirror on the founder's Mac: the copy held
    /// PyYAML for cp312 (the app's Python) and the job ran Homebrew's 3.15; the answer was «not in the
    /// offline mirror: nothing can be downloaded here». It says the copy has it for another Python only.
    #[test]
    fn a_package_the_copy_has_for_another_python_is_named_so() {
        let dir = std::env::temp_dir().join(format!("earendel-other-python-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("python/cp312")).unwrap();
        std::fs::write(dir.join("manifest.json"), r#"{"python": {"cp312": [{"name": "PyYAML", "version": "6.0.4"}]}, "npm": [], "crates": []}"#).unwrap();
        let other = find(&dir, "/opt/homebrew/Cellar/python@3.15/3.15.2/bin/python3.15", "pyyaml", "").unwrap_err();
        assert_eq!(other["reason"], "python_not_in_mirror", "{other}");
        let detail = other["detail"].as_str().unwrap();
        assert!(detail.contains("3.12") && detail.contains("3.15") && detail.contains("pyyaml"), "{detail}");
        assert_eq!(find(&dir, "/x/bin/python3.12", "pyyaml", "").unwrap().1, "PyYAML", "the copy's own Python finds it");
        assert_eq!(find(&dir, "/x/bin/python3.15", "nopackage", "pip").unwrap_err()["reason"], "not_available_offline");
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// The refusal for an ecosystem nothing downloads names no script and no internal reason.
    #[test]
    fn the_refusal_for_an_absent_mirror_says_what_to_do() {
        let dir = std::env::temp_dir().join(format!("earendel-absent-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let v = not_in_place(&dir, "npm", "express");
        let detail = v["detail"].as_str().unwrap();
        assert!(!detail.contains("scripts/") && detail.contains("express") && detail.contains("built-in"), "{detail}");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn tags_names_and_urls() {
        assert_eq!(python_tag("/opt/homebrew/Cellar/python@3.15/3.15.2/bin/python3.15").as_deref(), Some("cp315"));
        assert_eq!(python_tag("/Applications/Earendel.app/Contents/Resources/python/bin/python3.12").as_deref(), Some("cp312"));
        assert_eq!(file_url(Path::new("/Users/a/Library/Application Support/E/cp312")), "file:///Users/a/Library/Application%20Support/E/cp312");
        assert_eq!(bare_name("pandas==3.1.1"), "pandas");
        assert_eq!(bare_name("fastapi[standard]"), "fastapi");
        assert_eq!(bare_name("express@5"), "express");
        assert_eq!(bare_name("@types/node@22"), "@types/node");
        assert_eq!(normalize_python("PyYAML"), "pyyaml");
        assert_eq!(normalize_python("typing_extensions"), "typing-extensions");
        assert!(mentions_npm("cd build && npm install --prefix . express"));
        assert!(!mentions_npm("python3 npmish.py"));
    }

    /// collaudo-unica, 2026-11-25: Homebrew's node keg (`Cellar/node/V/bin/node`) has no
    /// `lib/node_modules/npm`: npm is in the keg's `libexec/lib/node_modules/npm` and linked from
    /// `<brew prefix>/lib/node_modules/npm`. npm was never offered in the sandbox.
    #[test]
    fn npm_is_found_beside_every_node_layout() {
        let base = std::env::temp_dir().join(format!("earendel-npm-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        let npm = |dir: &Path| {
            std::fs::create_dir_all(dir.join("bin")).unwrap();
            for f in ["npm-cli.js", "npx-cli.js"] { std::fs::write(dir.join("bin").join(f), "//\n").unwrap(); }
        };
        let node = |p: &Path| { std::fs::create_dir_all(p.parent().unwrap()).unwrap(); std::fs::write(p, "").unwrap(); };
        // nvm / official tarball: <prefix>/lib/node_modules/npm.
        node(&base.join("nvm/bin/node"));
        npm(&base.join("nvm/lib/node_modules/npm"));
        // Homebrew keg: libexec inside the keg.
        node(&base.join("brew/Cellar/node/26.13.1_2/bin/node"));
        npm(&base.join("brew/Cellar/node/26.13.1_2/libexec/lib/node_modules/npm"));
        // Homebrew with npm only under the brew prefix.
        node(&base.join("brew2/Cellar/node/26.13.1_2/bin/node"));
        npm(&base.join("brew2/lib/node_modules/npm"));
        for (bin, package) in [("nvm/bin/node", "nvm/lib/node_modules/npm"),
                               ("brew/Cellar/node/26.13.1_2/bin/node", "brew/Cellar/node/26.13.1_2/libexec/lib/node_modules/npm"),
                               ("brew2/Cellar/node/26.13.1_2/bin/node", "brew2/lib/node_modules/npm")] {
            let found = npm_scripts(&base.join(bin).to_string_lossy());
            let names: Vec<&str> = found.iter().map(|(n, _)| *n).collect();
            assert_eq!(names, vec!["npm", "npx"], "{bin}");
            let real = crate::sweep::py_realpath(&base.join(package).to_string_lossy());
            assert_eq!(found[0].1, format!("{real}/bin/npm-cli.js"), "{bin}");
        }
        node(&base.join("bare/bin/node"));
        assert!(npm_scripts(&base.join("bare/bin/node").to_string_lossy()).is_empty());
        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn close_names_find_the_listed_variant() {
        let names: Vec<String> = ["pygame-ce", "pandas", "numpy", "requests", "pillow"].iter().map(|s| s.to_string()).collect();
        assert_eq!(close_names("pygame", &names), vec!["pygame-ce"]);
        assert_eq!(close_names("request", &names), vec!["requests"]);
        assert_eq!(close_names("pandsa", &names), vec!["pandas"]);
        assert!(close_names("tensorflow", &names).is_empty());
    }

    #[test]
    fn host_side_helpers_do_not_follow_links_in_build() {
        let base = std::env::temp_dir().join(format!("earendel-offline-links-{}", std::process::id()));
        let outside = base.join("outside");
        std::fs::create_dir_all(base.join("project/build")).unwrap();
        std::fs::create_dir_all(&outside).unwrap();
        std::fs::write(outside.join("pyvenv.cfg"), "home = /x/.earendel/bin-1\n").unwrap();
        let root = base.join("project").to_string_lossy().into_owned();
        std::os::unix::fs::symlink(&outside, base.join("project/build/venv")).unwrap();
        assert_eq!(repair_venvs(&root, "/usr/bin/python3"), 0);
        assert_eq!(std::fs::read_to_string(outside.join("pyvenv.cfg")).unwrap(), "home = /x/.earendel/bin-1\n");
        let packages = base.join("packages");
        std::fs::create_dir_all(packages.join("npm/cache")).unwrap();
        std::os::unix::fs::symlink(&outside, base.join("project/build/.npm-cache.partial")).unwrap();
        assert!(ensure_npm_cache(&packages, &root).is_err());
        assert!(!outside.join("cache").exists());
        let _ = std::fs::remove_dir_all(&base);
    }
}
