use super::*;
use std::collections::{BTreeSet, HashSet};
use std::path::Path;

fn forced<T>(english: bool, f: impl FnOnce() -> T) -> T {
    FORCED.with(|c| c.set(Some(english)));
    let out = f();
    FORCED.with(|c| c.set(None));
    out
}

#[test]
fn only_it_and_en_count() {
    assert_eq!(parse("en\n"), Some(true));
    assert_eq!(parse("it"), Some(false));
    assert_eq!(parse("de"), None);
    assert_eq!(parse(""), None);
}

#[test]
fn render_fills_values_in_order_by_number_and_with_precision() {
    let (a, b, x) = ("a", 7, 2.345_f64);
    assert_eq!(render("{} and {}", &[&a, &b]), "a and 7");
    assert_eq!(render("{1} before {0}", &[&a, &b]), "7 before a");
    assert_eq!(render("{:.1} s, {{literal}}", &[&x]), "2.3 s, {literal}");
    assert_eq!(render("{0:.2}/{0}", &[&x]), "2.35/2.345");
    assert_eq!(render("missing {}", &[]), "missing {}");
    assert_eq!(render("accents «è» {}", &[&"ok"]), "accents «è» ok");
}

#[test]
fn italian_is_byte_identical_and_english_comes_from_the_table() {
    let key = "Richiesta annullata.";
    assert_eq!(forced(false, || tr(key)), key);
    assert_eq!(forced(true, || tr(key)), "Request cancelled.");
    assert_eq!(forced(true, || tr("Un testo che nessuno traduce.")), "Un testo che nessuno traduce.");
    let (shown, state, seconds) = ("ls", "uscita 1", 1.25_f64);
    let italian = format!("Il comando `{}` non è riuscito ({}, {:.1} s). Nessun file è stato pubblicato.", shown, state, seconds);
    assert_eq!(forced(false, || trf!("Il comando `{}` non è riuscito ({}, {:.1} s). Nessun file è stato pubblicato.", shown, state, seconds)), italian);
    assert_eq!(
        forced(true, || trf!("Il comando `{}` non è riuscito ({}, {:.1} s). Nessun file è stato pubblicato.", shown, state, seconds)),
        "The command `ls` failed (uscita 1, 1.2 s). No file was published."
    );
}

#[test]
fn the_answer_language_line_is_the_chat_filters_and_only_in_english() {
    assert_eq!(forced(false, answer_language_line), "");
    assert_eq!(forced(false, answer_language_line_en), "");
    let filter = std::fs::read_to_string(Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../scripts/context_budget.py")).unwrap();
    let line = forced(true, answer_language_line);
    assert!(filter.contains(&format!("LANGUAGE_LINES = {{\"en\": \"{line}\"}}")), "scripts/context_budget.py says another line");
    assert!(forced(true, answer_language_line_en).ends_with("answer in English."));
}

#[test]
fn a_process_that_did_not_install_it_stays_italian() {
    if std::env::var("EARENDEL_LANGUAGE").is_err() {
        assert!(!english());
        assert_eq!(pick("Richiesta annullata.", "Request cancelled."), "Richiesta annullata.");
    }
}

/// Every server that writes texts for the person follows the app's choice. The engine is its own
/// process: without this its cloud, memory and fallback notes stayed Italian in English (live
/// test final27z, 2026-11-03).
#[test]
fn every_server_that_writes_for_the_person_installs_the_language() {
    let crates = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("..");
    for bin in ["host/src/bin/earendel-host.rs", "engine/src/bin/earendel-engine.rs"] {
        let src = std::fs::read_to_string(crates.join(bin)).unwrap();
        assert!(src.contains("language::install();") || src.contains("earendel_i18n::install();"), "{bin} does not call install()");
    }
}

// ------------------------------------------------------------------ the guard over the sources

/// One string literal in a source file: where it is and its decoded value.
struct Lit {
    start: usize,
    end: usize,
    value: String,
}

fn decode(body: &str) -> String {
    let mut out = String::new();
    let mut it = body.chars().peekable();
    while let Some(c) = it.next() {
        if c != '\\' {
            out.push(c);
            continue;
        }
        match it.next() {
            Some('n') => out.push('\n'),
            Some('t') => out.push('\t'),
            Some('r') => out.push('\r'),
            Some('0') => out.push('\0'),
            Some('\\') => out.push('\\'),
            Some('"') => out.push('"'),
            Some('\'') => out.push('\''),
            Some('x') => {
                let hex: String = (0..2).filter_map(|_| it.next()).collect();
                out.push(u8::from_str_radix(&hex, 16).map(char::from).unwrap_or('?'));
            }
            Some('u') => {
                it.next();
                let hex: String = it.by_ref().take_while(|c| *c != '}').collect();
                out.push(u32::from_str_radix(&hex, 16).ok().and_then(char::from_u32).unwrap_or('?'));
            }
            Some('\n') => {
                while it.peek().is_some_and(|c| c.is_whitespace()) {
                    it.next();
                }
            }
            Some(other) => out.push(other),
            None => {}
        }
    }
    out
}

/// Every string literal outside comments, in order.
fn literals(src: &str) -> Vec<Lit> {
    let b = src.as_bytes();
    let (mut i, mut out) = (0, Vec::new());
    while i < b.len() {
        if src[i..].starts_with("//") {
            i = src[i..].find('\n').map_or(b.len(), |j| i + j);
            continue;
        }
        if src[i..].starts_with("/*") {
            i = src[i..].find("*/").map_or(b.len(), |j| i + j + 2);
            continue;
        }
        let ident_before = i > 0 && (b[i - 1].is_ascii_alphanumeric() || b[i - 1] == b'_');
        if b[i] == b'\'' {
            // A char literal ('"' included) or a lifetime.
            let rest = &src[i + 1..];
            let mut cs = rest.char_indices();
            match cs.next() {
                Some((_, '\\')) => {
                    i += 1 + rest.find('\'').map_or(1, |j| if j == 0 { 2 } else { j + 1 });
                    if rest.starts_with("\\'") {
                        i += 1;
                    }
                }
                Some((_, ch)) if rest[ch.len_utf8()..].starts_with('\'') => i += 2 + ch.len_utf8(),
                _ => i += 1,
            }
            continue;
        }
        if !ident_before && (src[i..].starts_with("r\"") || src[i..].starts_with("r#")) {
            let hashes = src[i + 1..].bytes().take_while(|c| *c == b'#').count();
            if src[i + 1 + hashes..].starts_with('"') {
                let open = i + 2 + hashes;
                let close = format!("\"{}", "#".repeat(hashes));
                let end = src[open..].find(&close).map_or(b.len(), |j| open + j);
                out.push(Lit { start: i, end: end + close.len(), value: src[open..end].to_string() });
                i = end + close.len();
                continue;
            }
        }
        if b[i] == b'"' {
            let mut j = i + 1;
            while j < b.len() && b[j] != b'"' {
                j += if b[j] == b'\\' { 2 } else { 1 };
            }
            out.push(Lit { start: i, end: j + 1, value: decode(&src[i + 1..j]) });
            i = j + 1;
            continue;
        }
        i += 1;
    }
    out
}

/// A crate source without its inline `#[cfg(test)] mod … { … }` blocks (a `mod tests;` file is
/// skipped by name).
fn product_code(src: &str) -> String {
    let lits = literals(src);
    let mut out = String::new();
    let mut at = 0;
    while let Some(j) = src[at..].find("#[cfg(test)]") {
        let start = at + j;
        let after = &src[start + 12..];
        let head = after.trim_start();
        let is_mod = head.starts_with("mod ") || head.starts_with("pub mod ");
        let open = after.find(['{', ';']).map(|k| start + 12 + k);
        match open {
            Some(o) if is_mod && src.as_bytes()[o] == b'{' => {
                let mut depth = 0;
                let mut i = o;
                while i < src.len() {
                    if let Some(l) = lits.iter().find(|l| l.start == i) {
                        i = l.end;
                        continue;
                    }
                    match src.as_bytes()[i] {
                        b'{' => depth += 1,
                        b'}' => {
                            depth -= 1;
                            if depth == 0 {
                                break;
                            }
                        }
                        _ => {}
                    }
                    i += 1;
                }
                out.push_str(&src[at..start]);
                at = (i + 1).min(src.len());
            }
            _ => {
                out.push_str(&src[at..start + 12]);
                at = start + 12;
            }
        }
    }
    out.push_str(&src[at..]);
    out
}

struct Source {
    path: String,
    code: String,
}

fn sources() -> Vec<Source> {
    fn walk(dir: &Path, out: &mut Vec<std::path::PathBuf>) {
        for entry in std::fs::read_dir(dir).into_iter().flatten().flatten() {
            let p = entry.path();
            if p.is_dir() {
                if p.file_name().is_some_and(|n| n != "tests") {
                    walk(&p, out);
                }
            } else if p.extension().is_some_and(|e| e == "rs") {
                out.push(p);
            }
        }
    }
    let crates = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf();
    let mut files = Vec::new();
    for entry in std::fs::read_dir(&crates).unwrap().flatten() {
        if entry.file_name() != "i18n" {
            walk(&entry.path().join("src"), &mut files);
        }
    }
    files.sort();
    files
        .into_iter()
        .filter(|p| {
            let name = p.file_name().unwrap().to_string_lossy();
            name != "tests.rs" && !name.ends_with("_tests.rs")
        })
        .map(|p| {
            let rel = p.strip_prefix(&crates).unwrap().to_string_lossy().into_owned();
            let code = product_code(&std::fs::read_to_string(&p).unwrap());
            Source { path: rel, code }
        })
        .collect()
}

/// Tables whose texts are handed to `tr` by value: (file, NAME, stride). Stride 1: every literal
/// of `const NAME` (`[&str; N]`, or tuples with one text each); 2: the second of each pair; 0: the
/// title and description of each `entry(id, group, title, description)` call in it.
const TABLES: &[(&str, &str, usize)] = &[
    ("job/src/developer_checker.rs", "REASONS", 2),
    ("host/src/routines/schedule.rs", "DAY_NAMES", 1),
    ("host/src/capabilities.rs", "GROUPS", 1),
    ("host/src/capabilities.rs", "ENTRIES", 0),
];

/// A key handed to `tr` / `trf!` and where.
struct Use {
    path: String,
    key: String,
    formatted: bool,
}

fn uses(sources: &[Source]) -> (Vec<Use>, Vec<String>) {
    // Every `const NAME: &str = "…";` by name, for `tr(NAME)`.
    let mut consts: Vec<(String, String, String)> = Vec::new(); // (path, name, value)
    for s in sources {
        let lits = literals(&s.code);
        let mut at = 0;
        while let Some(j) = s.code[at..].find("const ") {
            let start = at + j + 6;
            at = start;
            let rest = &s.code[start..];
            let Some(colon) = rest.find(':') else { break };
            let name = rest[..colon].trim();
            if !name.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == '_') || name.is_empty() {
                continue;
            }
            let after = rest[colon + 1..].trim_start();
            if !after.starts_with("&str") && !after.starts_with("&'static str") {
                continue;
            }
            let Some(eq) = rest.find('=') else { continue };
            let value_at = start + eq + 1;
            if let Some(lit) = lits.iter().find(|l| l.start >= value_at && s.code[value_at..l.start].trim().is_empty()) {
                consts.push((s.path.clone(), name.to_string(), lit.value.clone()));
            }
        }
    }
    let mut found = Vec::new();
    let mut problems = Vec::new();
    for (path, name, stride) in TABLES {
        let Some(s) = sources.iter().find(|s| s.path == *path) else {
            problems.push(format!("TABLES lists a missing file {path}"));
            continue;
        };
        let Some(start) = s.code.find(&format!("const {name}")) else {
            problems.push(format!("{path}: no const {name}"));
            continue;
        };
        let end = start + s.code[start..].find("];").unwrap_or(0);
        let values: Vec<_> = literals(&s.code).into_iter().filter(|l| l.start > start && l.end <= end).collect();
        if *stride == 0 {
            // `entry(id, group, title, description)` calls: the title and the description.
            let mut at = start;
            while let Some(j) = s.code[at..end].find("entry(") {
                at += j + 6;
                for lit in values.iter().filter(|l| l.start >= at).skip(1).take(2) {
                    found.push(Use { path: s.path.clone(), key: lit.value.clone(), formatted: false });
                }
            }
            continue;
        }
        for group in values.chunks(*stride) {
            if let Some(value) = group.last().filter(|_| group.len() == *stride) {
                found.push(Use { path: s.path.clone(), key: value.value.clone(), formatted: false });
            }
        }
    }
    for s in sources {
        let lits = literals(&s.code);
        for (pat, formatted) in [("tr(", false), ("trf!(", true)] {
            let mut at = 0;
            while let Some(j) = s.code[at..].find(pat) {
                let call = at + j;
                at = call + pat.len();
                let before = s.code[..call].chars().next_back();
                if before.is_some_and(|c| c.is_alphanumeric() || c == '_' || c == '.') {
                    continue;
                }
                if lits.iter().any(|l| l.start < call && call < l.end) {
                    continue;
                }
                let arg_at = call + pat.len();
                let arg = s.code[arg_at..].trim_start();
                if arg.starts_with('"') || arg.starts_with("r\"") || arg.starts_with("r#") {
                    let lit = lits.iter().find(|l| l.start >= arg_at).unwrap();
                    found.push(Use { path: s.path.clone(), key: lit.value.clone(), formatted });
                    continue;
                }
                let name: String = arg.chars().take_while(|c| c.is_alphanumeric() || *c == '_' || *c == ':').collect();
                let name = name.rsplit("::").next().unwrap_or("").to_string();
                if formatted || name.is_empty() || !name.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == '_') {
                    let from_table = !formatted && TABLES.iter().any(|(p, _, _)| *p == s.path);
                    if !from_table && !(pat == "tr(" && arg.starts_with(')')) && !s.code[..call].ends_with("fn ") {
                        problems.push(format!("{}: tr/trf! needs a literal or a &str const, got `{}`", s.path, &arg[..arg.len().min(40)]));
                    }
                    continue;
                }
                if TABLES.iter().any(|(p, n, _)| *p == s.path && *n == name) {
                    continue;
                }
                // The const of this file, else every const of that name (an import is not resolved).
                let candidates: Vec<_> = {
                    let same_file: Vec<_> = consts.iter().filter(|c| c.0 == s.path && c.1 == name).collect();
                    if same_file.is_empty() {
                        consts.iter().filter(|c| c.1 == name).collect()
                    } else {
                        same_file
                    }
                };
                if candidates.is_empty() {
                    problems.push(format!("{}: tr({name}): no &str const of that name", s.path));
                }
                for c in candidates {
                    found.push(Use { path: s.path.clone(), key: c.2.clone(), formatted: false });
                }
            }
        }
    }
    (found, problems)
}

/// The `{…}` placeholders of a template, `{{`/`}}` excluded.
fn placeholders(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut rest = text.replace("{{", "").replace("}}", "");
    while let Some(i) = rest.find('{') {
        let Some(j) = rest[i..].find('}') else { break };
        out.push(rest[i + 1..i + j].to_string());
        rest = rest[i + j + 1..].to_string();
    }
    out
}

fn same_values(key: &str, english: &str, formatted: bool) -> Result<(), String> {
    let (it, en) = (placeholders(key), placeholders(english));
    if formatted {
        if let Some(named) = it.iter().find(|p| {
            let index = p.split(':').next().unwrap();
            !index.is_empty() && index.parse::<usize>().is_err()
        }) {
            return Err(format!("trf! key uses a named value {{{named}}}: pass it as an argument"));
        }
        let count = it.len();
        let mut next = 0;
        let mut used = BTreeSet::new();
        for p in &en {
            let index = p.split(':').next().unwrap();
            let at = if index.is_empty() {
                next += 1;
                next - 1
            } else {
                index.parse::<usize>().map_err(|_| format!("English uses a named value {{{p}}}"))?
            };
            used.insert(at);
        }
        if used != (0..count).collect::<BTreeSet<_>>() {
            return Err(format!("English takes values {used:?}, the Italian has {count}"));
        }
    } else {
        let (a, b): (BTreeSet<_>, BTreeSet<_>) = (it.into_iter().collect(), en.into_iter().collect());
        if a != b {
            return Err(format!("placeholders differ: {a:?} vs {b:?}"));
        }
    }
    Ok(())
}

#[test]
fn every_text_has_english() {
    let sources = sources();
    let (uses, mut problems) = uses(&sources);
    assert!(uses.len() > 50, "the scan found only {} texts: is it reading host/crates?", uses.len());
    for u in &uses {
        match english_of(&u.key) {
            None => problems.push(format!("{}: no English for {:?}", u.path, u.key)),
            Some(en) => {
                if let Err(why) = same_values(&u.key, en, u.formatted) {
                    problems.push(format!("{}: {:?}: {why}", u.path, u.key));
                }
                if en.trim().is_empty() {
                    problems.push(format!("{}: empty English for {:?}", u.path, u.key));
                }
            }
        }
    }
    assert!(problems.is_empty(), "{} texts without a valid English:\n{}", problems.len(), problems.join("\n"));
}

#[test]
fn the_table_has_no_duplicate_or_unused_entry() {
    let mut seen = HashSet::new();
    let duplicates: Vec<_> = en::EN.iter().filter(|(k, _)| !seen.insert(*k)).map(|(k, _)| *k).collect();
    assert!(duplicates.is_empty(), "duplicate keys: {duplicates:?}");
    let (uses, _) = uses(&sources());
    let used: HashSet<_> = uses.iter().map(|u| u.key.as_str()).collect();
    let unused: Vec<_> = en::EN.iter().map(|(k, _)| *k).filter(|k| !used.contains(k)).collect();
    assert!(unused.is_empty(), "entries no code uses any more:\n{}", unused.join("\n"));
}

/// Files whose person-facing texts are all translated: an Italian-looking literal there must go
/// through `tr`/`trf!` (or be a `const` handed to `tr`), or be listed in `KEEP` with its reason
/// (a model prompt, a pattern matched in input, a value another program compares).
const DONE: &[&str] = &[
    "core/src/reasoning.rs",
    "host/src/chat_commands.rs",
    "host/src/capabilities.rs",
    "host/src/developer_runtime.rs",
    "host/src/developer_runtime/owned.rs",
    "host/src/developer_runtime/live.rs",
    "host/src/personal_memory.rs",
    "host/src/routines/schedule.rs",
    "host/src/cloud_gate.rs",
    "host/src/heavy_model.rs",
    "host/src/task_loop/completion.rs",
    "host/src/task_loop/recall.rs",
    "host/src/task_loop/artifacts.rs",
    "job/src/developer_checker.rs",
    "engine/src/plan.rs",
    "engine/src/policy.rs",
    "engine/src/facade.rs",
    "engine/src/cloud/mod.rs",
    "engine/src/cloud/chatgpt.rs",
    "engine/src/cloud/usage.rs",
    "engine/src/cloud/anthropic.rs",
    "host/src/cloud_projects.rs",
    // What the person reads around a job (collaudo 2026-11-26: Italian reached the English app from
    // files this list did not cover: the Agenti panel's «Nessun agente al lavoro», the reasons an
    // @file was not read, the connector lines).
    "host/src/at_references.rs",
    "host/src/chat_server.rs",
    "host/src/web_search.rs",
    "host/src/developer_sessions/control.rs",
    "host/src/developer_runtime/queue.rs",
    "host/src/developer_runtime/jobs.rs",
    "host/src/developer_runtime/learn.rs",
    "host/src/developer_runtime/bridge_impl.rs",
    "host/src/task_loop/workspace.rs",
    "host/src/task_loop/handle.rs",
    "host/src/task_loop/turns.rs",
    "host/src/task_loop/runtime_env.rs",
    "host/src/task_loop/rea_env.rs",
    "host/src/task_loop/view.rs",
    "host/src/task_loop/web.rs",
    "host/src/task_loop/state.rs",
];

/// (file, literal prefix) of Italian literals in DONE files that stay Italian on purpose.
const KEEP: &[(&str, &str)] = &[
    // Model prompts: what Arc's model reads, not what the person reads.
    ("engine/src/cloud/anthropic.rs", "Rispondi solo con un oggetto JSON valido"),
    ("core/src/reasoning.rs", "Calcolo non verificato da Earendel."),
    ("core/src/reasoning.rs", "La richiesta REA è gestita dal job host"),
    ("host/src/chat_commands.rs", "\n[Prime righe di {name}"),
    ("host/src/chat_commands.rs", "[La risposta in chat legge"),
    ("host/src/chat_commands.rs", " Gli allegati in in/ sono"),
    ("host/src/chat_commands.rs", "[Versione attuale del programma"),
    ("host/src/chat_commands.rs", "[Testo esatto di {name}"),
    ("host/src/personal_memory.rs", "Cosa la persona ha chiesto di ricordare"),
    ("host/src/personal_memory.rs", "Propone una voce per la Memoria"),
    ("host/src/personal_memory.rs", "Usalo quando la persona chiede"),
    ("host/src/personal_memory.rs", "(preferenze, strumenti, come lavora)"),
    ("host/src/personal_memory.rs", "Non serve quando il sistema dice"),
    ("host/src/personal_memory.rs", "<memoria>The person asked"),
    ("host/src/task_loop/completion.rs", "<earendel>Arc Heavy is working"),
    ("engine/src/facade.rs", "Not read: this answer already read"),
    ("engine/src/cloud/chatgpt.rs", "{}[strumento {} con {}]"),
    // Patterns matched in the person's own words (Italian and English alike).
    ("core/src/reasoning.rs", "(?i)(?:nel documento|nel file"),
    ("host/src/developer_runtime.rs", "(?:puoi\\s+|per favore"),
    ("host/src/developer_runtime.rs", "(?:(?:ok|s[iì]|bene)"),
    ("host/src/developer_runtime.rs", "più agenti"),
    ("host/src/personal_memory.rs", "salva in memoria che "),
    ("host/src/personal_memory.rs", "aggiungi alla memoria che "),
    ("host/src/personal_memory.rs", "ricorda di me che "),
    ("host/src/personal_memory.rs", "ricordati di me che "),
    ("host/src/personal_memory.rs", "ricorda che "),
    ("host/src/personal_memory.rs", "ricordati che "),
    ("host/src/personal_memory.rs", "tieni a mente che "),
    ("host/src/personal_memory.rs", "per favore"),
    ("host/src/personal_memory.rs", "per piacere"),
    // Matched in the engine's own download error texts (network_failure), never shown on their own.
    ("engine/src/facade.rs", " non raggiungibile ("),
    // Logs (engine.log, stderr) and Python-compatible exception texts.
    ("host/src/personal_memory.rs", "[earendel] memoria:"),
    ("host/src/developer_runtime/owned.rs", "cannot unpack non-iterable"),
    ("engine/src/policy.rs", "{} was waiting for memory"),
    // facade.rs `network_failure`: matches the download error the pull writes (its own text is
    // translated where it is written); never shown.
    ("engine/src/facade.rs", " non raggiungibile ("),
    // What Arc's chat model reads about an @file (it tells the person in the person's language).
    ("host/src/at_references.rs", "[@{path}: non letto"),
    ("host/src/at_references.rs", "[Testo di @{path}"),
    ("host/src/at_references.rs", " (solo l'inizio)"),
    ("host/src/at_references.rs", "checked non-empty"),
    ("host/src/web_search.rs", "[Sito ufficiale del progetto]"),
    // handle.rs: the job phase's Italian names, matched to their English beside them (`if en`).
    ("host/src/task_loop/handle.rs", "Progetto: preparo gli strumenti"),
    ("host/src/task_loop/handle.rs", "Progetto: genero le modifiche"),
    ("host/src/task_loop/handle.rs", "Progetto: eseguo la review statica"),
    ("host/src/task_loop/handle.rs", "Progetto: verifico gli artefatti"),
    ("host/src/task_loop/handle.rs", "tentativo {round} di {limit}"),
    ("host/src/task_loop/handle.rs", "verifiche totali concluse"),
    ("host/src/task_loop/handle.rs", "Ultimo dato dal modello"),
    ("host/src/task_loop/handle.rs", "Arc legge il documento: {} di {} token"),
];

fn italian_looking(text: &str) -> bool {
    const WORDS: &[&str] = &[
        "il", "lo", "la", "le", "gli", "non", "di", "per", "che", "una", "uno", "del", "della", "nel", "con", "sono", "ho",
        "questo", "questa", "puoi", "ancora", "niente", "nessun", "nessuna", "errore", "richiesta", "risposta",
    ];
    if !text.contains(' ') || text.len() < 4 {
        return false;
    }
    text.chars().any(|c| "àèéìòùÈ«»".contains(c))
        || text.split(|c: char| !c.is_alphabetic()).any(|w| WORDS.contains(&w.to_lowercase().as_str()))
}

#[test]
fn done_files_have_no_untranslated_italian() {
    let sources = sources();
    let (uses, _) = uses(&sources);
    let keys: HashSet<_> = uses.iter().map(|u| u.key.as_str()).collect();
    let mut problems = Vec::new();
    for path in DONE {
        let s = sources.iter().find(|s| s.path == *path).unwrap_or_else(|| panic!("DONE lists a missing file {path}"));
        for lit in literals(&s.code) {
            if !italian_looking(&lit.value) || keys.contains(lit.value.as_str()) {
                continue;
            }
            if KEEP.iter().any(|(f, prefix)| f == path && lit.value.starts_with(prefix)) {
                continue;
            }
            // `pick("italiano", "English")`: both written at the call site.
            // handle.rs's `say(italian, english)` is the same.
            if s.code[..lit.start].trim_end().ends_with("pick(") || (*path == "host/src/task_loop/handle.rs" && s.code[..lit.start].trim_end().ends_with("say(")) {
                continue;
            }
            let line = s.code[..lit.start].matches('\n').count() + 1;
            problems.push(format!("{path}:{line}: {:?}", lit.value.chars().take(90).collect::<String>()));
        }
    }
    assert!(problems.is_empty(), "Italian texts without English (tr/trf!, or KEEP with a reason):\n{}", problems.join("\n"));
}
