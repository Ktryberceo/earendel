//! A tool the job needs is not on this Mac (founder decision 2026-11-29): the job does not fail and
//! does not send the person away. The person gets one question in the chat (the `ask_person` card,
//! person_questions.rs): «<Tool> is not installed on this Mac. Download it?», with what is downloaded
//! and from where. On yes Earendel installs it and the job continues; on no (or «Decidi tu», or no
//! answer in time) the job stops with one sentence.
//!
//! - Node.js: the pinned official build the engine already knows (engine/src/mirror.rs `node_piece`,
//!   nodejs.org), fetched by `earendel-engine fetch-tool node` beside this binary into the toolchain
//!   pack, which every level finds (at the open level after the person's own PATH).
//! - Rust: the official rustup installer (sh.rustup.rs), in the person's own home, as they would run it.
//! - Apple's command line tools (clang): the system's own installer (`xcode-select --install`); the
//!   job waits until clang is there.
//!
//! When the engine is already downloading the same toolchain in the background, the job waits for it
//! instead of asking (never two downloaders on one folder).

use crate::language::{tr, trf};
use earendel_job::person_questions::Answer;

/// What is installed for a missing tool.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kit {
    Node,
    Rust,
    AppleTools,
}

impl Kit {
    /// The kit that provides `tool` (a name of the admission's `prerequisites.tools`).
    pub fn of(tool: &str) -> Option<Kit> {
        match tool {
            "node" => Some(Kit::Node),
            "rustc" | "cargo" => Some(Kit::Rust),
            // Apple's tools hold clang, and the python3 of a Mac with no other (open level: workspace.rs
            // open_tools_on reports python missing when only Apple's installer stub is there).
            "clang" | "python" => Some(Kit::AppleTools),
            _ => None,
        }
    }

    /// The word the stop reason carries (`tool_install_declined: <word>`).
    pub fn word(self) -> &'static str {
        match self {
            Kit::Node => "node",
            Kit::Rust => "rust",
            Kit::AppleTools => "clang",
        }
    }

    pub fn of_word(word: &str) -> Option<Kit> {
        [Kit::Node, Kit::Rust, Kit::AppleTools].into_iter().find(|k| k.word() == word)
    }

    pub fn name(self) -> String {
        match self {
            Kit::Node => "Node.js".into(),
            Kit::Rust => "Rust".into(),
            Kit::AppleTools => tr("Gli strumenti da riga di comando di Apple").to_string(),
        }
    }

    /// The card's question: what is missing, what will be downloaded and from where.
    pub fn question(self) -> String {
        match self {
            Kit::Node => tr("Node.js non è installato su questo Mac. Lo scarico? Earendel scarica la versione ufficiale di Node.js per Apple silicon (circa 27 MB) da nodejs.org e la tiene nella sua cartella.").to_string(),
            Kit::Rust => tr("Rust non è installato su questo Mac. Lo scarico? Earendel avvia l’installatore ufficiale di Rust, rustup, da sh.rustup.rs: mette Rust in ~/.cargo e ~/.rustup, come se lo installassi tu (circa 600 MB).").to_string(),
            Kit::AppleTools => tr("Gli strumenti da riga di comando di Apple (il compilatore clang e python3) non sono installati su questo Mac. Li scarico? macOS apre il suo installatore (xcode-select --install) e li scarica da Apple; il lavoro aspetta che finisca.").to_string(),
        }
    }

    /// The card's two answers: the first is the yes.
    pub fn options() -> Vec<String> {
        vec![tr("Scarica").to_string(), tr("Non scaricare").to_string()]
    }
}

/// The kits for the missing tools, in order, each once.
pub fn kits(missing: &[&str]) -> Vec<Kit> {
    let mut out: Vec<Kit> = Vec::new();
    for kit in missing.iter().filter_map(|t| Kit::of(t)) {
        if !out.contains(&kit) {
            out.push(kit);
        }
    }
    out
}

/// One install under way.
pub trait Install: Send {
    /// None while it runs; then Ok, or why it failed.
    fn poll(&mut self) -> Option<Result<(), String>>;
    /// How far, when the installer says it.
    fn percent(&self) -> Option<u64>;
    /// The job was stopped: the install ends.
    fn stop(&mut self);
}

/// What installs the kits (tests give their own: no real download or installer runs there).
pub trait Installer: Send + Sync {
    fn start(&self, kit: Kit) -> Result<Box<dyn Install>, String>;
    /// The engine is downloading this kit in the background: how far.
    fn downloading(&self, kit: Kit) -> Option<u64>;
}

/// How a missing-tool offer ended badly: the reason the job stops with.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// The person said no (or left it to Arc, or did not answer in time).
    Declined(Kit),
    /// The install ran and failed.
    Failed(Kit, String),
    /// The job was stopped while waiting.
    Cancelled,
}

impl Refusal {
    /// The error message the job ends on (developer_runtime.rs `broken_job_text_with` reads it).
    pub fn reason(&self) -> String {
        match self {
            Refusal::Declined(kit) => format!("tool_install_declined: {}", kit.word()),
            Refusal::Failed(kit, why) => format!("tool_install_failed: {}: {}", kit.word(), why.chars().take(300).collect::<String>()),
            Refusal::Cancelled => "cancelled".into(),
        }
    }
}

/// The offer for each missing kit, in order. `present(kit)`: the tools found again (true when the
/// kit is there now); `ask(question, options)`: the person's answer on the card; `tick()`: waits
/// about a second, false once the job is stopped; `say(text)`: a line in the chat.
pub fn offer(
    kits: &[Kit],
    installer: &dyn Installer,
    present: &mut dyn FnMut(Kit) -> bool,
    ask: &mut dyn FnMut(&str, &[String]) -> Answer,
    tick: &mut dyn FnMut() -> bool,
    say: &mut dyn FnMut(&str),
) -> Result<(), Refusal> {
    for &kit in kits {
        // The engine's own background download of the same toolchain: wait for it, never a second one.
        let mut shown = None;
        while let Some(percent) = installer.downloading(kit) {
            if shown.is_none_or(|p: u64| percent >= p + 10) {
                say(&trf!("Earendel sta scaricando {} ({}%): il lavoro parte appena finisce.", kit.name(), percent));
                shown = Some(percent);
            }
            if !tick() {
                return Err(Refusal::Cancelled);
            }
        }
        if present(kit) {
            continue;
        }
        if ask(&kit.question(), &Kit::options()) != Answer::Choice(0) {
            return Err(Refusal::Declined(kit));
        }
        say(&trf!("Scarico {}…", kit.name()));
        let mut install = installer.start(kit).map_err(|why| Refusal::Failed(kit, why))?;
        let mut shown = None;
        let ended = loop {
            if let Some(ended) = install.poll() {
                break ended;
            }
            if let Some(percent) = install.percent().filter(|p| shown.is_none_or(|s: u64| *p >= s + 10)) {
                say(&trf!("Scarico {} ({}%)…", kit.name(), percent));
                shown = Some(percent);
            }
            if !tick() {
                install.stop();
                return Err(Refusal::Cancelled);
            }
        };
        ended.map_err(|why| Refusal::Failed(kit, why))?;
        if !present(kit) {
            return Err(Refusal::Failed(kit, tr("installato, ma non lo trovo ancora").to_string()));
        }
        say(&trf!("{} è installato: il lavoro continua.", kit.name()));
    }
    Ok(())
}

/// The sentence a job stopped by a [`Refusal`] reason ends with, or None for another reason.
pub fn stop_text(reason: &str) -> Option<String> {
    if let Some(word) = reason.strip_prefix("tool_install_declined: ") {
        let kit = Kit::of_word(word.trim())?;
        return Some(trf!("Il lavoro non è partito: {} non è installato su questo Mac e hai scelto di non scaricarlo.", kit.name()));
    }
    let rest = reason.strip_prefix("tool_install_failed: ")?;
    let (word, why) = rest.split_once(": ").unwrap_or((rest, ""));
    let kit = Kit::of_word(word.trim())?;
    Some(trf!("Il lavoro non è partito: l’installazione di {} non è riuscita ({}). Riprova la richiesta per riprovare.", kit.name(), why.trim()))
}

// --- The real installers -------------------------------------------------------------------------

/// The installers of this Mac.
pub struct MacInstaller;

struct Child {
    child: std::process::Child,
    percent: std::sync::Arc<std::sync::atomic::AtomicU64>,
    tail: std::sync::Arc<std::sync::Mutex<String>>,
    /// Apple's tools: the installer process only opens the system dialog; done when clang is there.
    until_clang: bool,
    started: std::time::Instant,
}

/// How long the job waits for Apple's installer (a dismissed dialog never says so).
const APPLE_TOOLS_WAIT: std::time::Duration = std::time::Duration::from_secs(3600);

impl Install for Child {
    fn poll(&mut self) -> Option<Result<(), String>> {
        if self.until_clang {
            let _ = self.child.try_wait();
            if clang_present() {
                return Some(Ok(()));
            }
            return (self.started.elapsed() > APPLE_TOOLS_WAIT).then(|| Err(tr("l’installatore di Apple non ha finito entro un’ora").to_string()));
        }
        let status = self.child.try_wait().ok()??;
        if status.success() {
            return Some(Ok(()));
        }
        let tail = self.tail.lock().map(|t| t.trim().to_string()).unwrap_or_default();
        Some(Err(if tail.is_empty() { format!("exit {}", status.code().unwrap_or(-1)) } else { tail }))
    }

    fn percent(&self) -> Option<u64> {
        let p = self.percent.load(std::sync::atomic::Ordering::SeqCst);
        (p > 0).then_some(p.min(100))
    }

    fn stop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// clang as the workspace finds it (`xcrun --find clang`, workspace.rs): the developer tools are there.
fn clang_present() -> bool {
    earendel_sandbox::host::run(&["/usr/bin/xcrun", "--find", "clang"], Some(&[("PATH", "/usr/bin:/bin")]), std::time::Duration::from_secs(5))
        .is_ok_and(|out| out.code == 0 && std::path::Path::new(String::from_utf8_lossy(&out.stdout).trim()).is_file())
}

/// Starts `command`, reading `progress N` lines from its output and keeping its last lines.
fn spawn(mut command: std::process::Command, until_clang: bool) -> Result<Box<dyn Install>, String> {
    use std::io::BufRead;
    use std::process::Stdio;
    command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = command.spawn().map_err(|e| e.to_string())?;
    let percent = std::sync::Arc::new(std::sync::atomic::AtomicU64::new(0));
    let tail = std::sync::Arc::new(std::sync::Mutex::new(String::new()));
    let read = |stream: Box<dyn std::io::Read + Send>| {
        let (percent, tail) = (percent.clone(), tail.clone());
        std::thread::spawn(move || {
            for line in std::io::BufReader::new(stream).lines().map_while(Result::ok) {
                if let Some(n) = line.strip_prefix("progress ").and_then(|n| n.trim().parse::<u64>().ok()) {
                    percent.store(n, std::sync::atomic::Ordering::SeqCst);
                } else if let Ok(mut t) = tail.lock() {
                    *t = line.chars().take(300).collect();
                }
            }
        });
    };
    if let Some(out) = child.stdout.take() {
        read(Box::new(out));
    }
    if let Some(err) = child.stderr.take() {
        read(Box::new(err));
    }
    Ok(Box::new(Child { child, percent, tail, until_clang, started: std::time::Instant::now() }))
}

impl Installer for MacInstaller {
    fn start(&self, kit: Kit) -> Result<Box<dyn Install>, String> {
        match kit {
            Kit::Node => {
                let engine = std::env::current_exe().map_err(|e| e.to_string())?.with_file_name("earendel-engine");
                let mut command = std::process::Command::new(engine);
                command.args(["fetch-tool", "node"]);
                spawn(command, false)
            }
            Kit::Rust => {
                // The official installer as rustup.rs gives it, in the person's own environment (their
                // HOME, CARGO_HOME, RUSTUP_HOME), non-interactive.
                let mut command = std::process::Command::new("/bin/sh");
                command.args(["-c", "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y"]);
                command.env_clear().envs(earendel_sandbox::terminal::open_environment());
                spawn(command, false)
            }
            Kit::AppleTools => {
                let mut command = std::process::Command::new("/usr/bin/xcode-select");
                command.arg("--install");
                spawn(command, true)
            }
        }
    }

    fn downloading(&self, kit: Kit) -> Option<u64> {
        let key = match kit {
            Kit::Node => "node-toolchain",
            Kit::Rust => "rust-toolchain",
            Kit::AppleTools => return None,
        };
        let status = earendel_sandbox::toolchains::mirror_status(&earendel_sandbox::toolchains::mirror_dir());
        // Only a download under way: a «queued» one may wait behind the models for a long time, and the
        // engine skips a piece that is in place by then (facade.rs: `!p.missing`).
        (status[key]["state"].as_str() == Some("downloading")).then(|| status[key]["percent"].as_u64().unwrap_or(0))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    /// An installer that records what it was asked to start; its installs end after `ticks` polls.
    #[derive(Default)]
    struct Fake {
        started: Mutex<Vec<Kit>>,
        fail: Option<String>,
        engine: Mutex<Vec<u64>>,
    }

    struct FakeInstall {
        left: u32,
        fail: Option<String>,
        stopped: std::sync::Arc<std::sync::atomic::AtomicBool>,
    }

    impl Install for FakeInstall {
        fn poll(&mut self) -> Option<Result<(), String>> {
            if self.left == 0 {
                return Some(self.fail.clone().map_or(Ok(()), Err));
            }
            self.left -= 1;
            None
        }
        fn percent(&self) -> Option<u64> {
            Some(50)
        }
        fn stop(&mut self) {
            self.stopped.store(true, std::sync::atomic::Ordering::SeqCst);
        }
    }

    impl Installer for Fake {
        fn start(&self, kit: Kit) -> Result<Box<dyn Install>, String> {
            self.started.lock().unwrap().push(kit);
            Ok(Box::new(FakeInstall { left: 2, fail: self.fail.clone(), stopped: Default::default() }))
        }
        fn downloading(&self, _kit: Kit) -> Option<u64> {
            self.engine.lock().unwrap().pop()
        }
    }

    fn run(kits: &[Kit], fake: &Fake, answer: Answer, installed: &Mutex<Vec<Kit>>) -> (Result<(), Refusal>, Vec<String>, Vec<String>) {
        let mut asked = Vec::new();
        let mut said = Vec::new();
        let result = offer(
            kits,
            fake,
            &mut |kit| installed.lock().unwrap().contains(&kit) || fake.started.lock().unwrap().contains(&kit) && fake.fail.is_none(),
            &mut |question, options| {
                assert_eq!(options, Kit::options().as_slice());
                asked.push(question.to_string());
                answer.clone()
            },
            &mut || true,
            &mut |text| said.push(text.to_string()),
        );
        (result, asked, said)
    }

    /// Founder decision 2026-11-29: a missing Node, Rust or Apple's tools is one question; yes installs
    /// and the job goes on, anything else stops it with one sentence.
    #[test]
    fn a_missing_tool_is_one_question_and_yes_installs_it() {
        assert_eq!(kits(&["rustc", "cargo", "clang", "python", "node"]), [Kit::Rust, Kit::AppleTools, Kit::Node]);
        assert_eq!(kits(&["python"]), [Kit::AppleTools], "no python3 but Apple's stub: Apple's tools are offered");
        let fake = Fake::default();
        let none = Mutex::new(Vec::new());
        let (result, asked, said) = run(&[Kit::Node], &fake, Answer::Choice(0), &none);
        assert_eq!(result, Ok(()));
        assert_eq!(asked, [Kit::Node.question()]);
        assert!(asked[0].starts_with("Node.js non è installato su questo Mac. Lo scarico?") && asked[0].contains("nodejs.org"), "{asked:?}");
        assert_eq!(*fake.started.lock().unwrap(), [Kit::Node]);
        assert!(said.last().unwrap().contains("il lavoro continua"), "{said:?}");
        // Rust: the question names rustup and where it comes from; Apple's tools: the system's installer.
        assert!(Kit::Rust.question().contains("rustup") && Kit::Rust.question().contains("sh.rustup.rs"));
        assert!(Kit::AppleTools.question().contains("xcode-select --install"));
        for kit in [Kit::Node, Kit::Rust, Kit::AppleTools] {
            assert!(kit.question().chars().count() <= earendel_job::person_questions::QUESTION_CHARS, "{kit:?}");
        }
    }

    #[test]
    fn no_or_left_to_arc_stops_with_one_sentence_and_installs_nothing() {
        for answer in [Answer::Choice(1), Answer::Arc, Answer::Text("boh".into())] {
            let fake = Fake::default();
            let (result, asked, _) = run(&[Kit::Rust], &fake, answer.clone(), &Mutex::new(Vec::new()));
            assert_eq!(result, Err(Refusal::Declined(Kit::Rust)), "{answer:?}");
            assert_eq!(asked.len(), 1);
            assert!(fake.started.lock().unwrap().is_empty(), "nothing installed on {answer:?}");
        }
        let text = stop_text(&Refusal::Declined(Kit::Rust).reason()).unwrap();
        assert_eq!(text, "Il lavoro non è partito: Rust non è installato su questo Mac e hai scelto di non scaricarlo.");
        let failed = stop_text(&Refusal::Failed(Kit::Node, "rete assente".into()).reason()).unwrap();
        assert!(failed.contains("Node.js") && failed.contains("rete assente"), "{failed}");
        assert_eq!(stop_text("project_prerequisite_missing: node"), None);
    }

    #[test]
    fn a_tool_already_there_or_downloading_in_the_engine_is_not_asked() {
        let fake = Fake::default();
        let (result, asked, _) = run(&[Kit::Node], &fake, Answer::Choice(1), &Mutex::new(vec![Kit::Node]));
        assert_eq!((result, asked.len()), (Ok(()), 0));
        // The engine is downloading it: the job waits for that download, then finds it, without a card.
        let fake = Fake { engine: Mutex::new(vec![90, 40, 10]), ..Fake::default() };
        let mut asked = 0;
        let ticks = std::cell::Cell::new(0);
        let result = offer(&[Kit::Node], &fake, &mut |_| ticks.get() >= 3, &mut |_, _| { asked += 1; Answer::Choice(1) }, &mut || { ticks.set(ticks.get() + 1); true }, &mut |_| {});
        assert_eq!((result, asked), (Ok(()), 0));
        assert!(fake.started.lock().unwrap().is_empty(), "the engine's download, not a second one");
    }

    #[test]
    fn a_failed_or_stopped_install_ends_the_job() {
        let fake = Fake { fail: Some("curl: (6) Could not resolve host".into()), ..Fake::default() };
        let (result, _, _) = run(&[Kit::Rust], &fake, Answer::Choice(0), &Mutex::new(Vec::new()));
        assert_eq!(result, Err(Refusal::Failed(Kit::Rust, "curl: (6) Could not resolve host".into())));
        let fake = Fake::default();
        let result = offer(&[Kit::AppleTools], &fake, &mut |_| false, &mut |_, _| Answer::Choice(0), &mut || false, &mut |_| {});
        assert_eq!(result, Err(Refusal::Cancelled));
    }
}
