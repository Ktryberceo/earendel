//! `scripts/verify-delivery.py`: repeatable synthetic acceptance checks through Earendel's real
//! chat service.
//!
//! Uses the existing delivery websocket harness (`tests/live/delivery/probe_live.py`, a
//! development helper that signs in with the local chat account from `.env`), never prints credentials,
//! and stops each owned probe before deleting it. Does not change model parameters.
//!
//! The harness itself is not ported (it handles credentials and talks to the live chat): it is the
//! [`Probe`] trait. Everything the script decides — the cases, the history filler, the answer
//! normalization (`task_loop.visible`), what is written and printed, the exit code — is here, and
//! `tests/rust_port/verify/delivery_diff.py` compares it with the Python under a fake probe.

use crate::val::{self, dict, eq, get, get_or, s};
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{self, PyExc, PyResult};
use pycompat::pyre;
use pycompat::re::{I, S};
use std::path::{Path, PathBuf};

pub const CASES: [(&str, &str, &str); 12] = [
    ("it-number", "Rispondi soltanto con 42.", "42"),
    ("en-word", "Reply with only the word BLUE.", "BLUE"),
    ("arithmetic", "Quanto fa 17 per 23? Rispondi soltanto con il numero.", "391"),
    ("json", "Rispondi esclusivamente con questo JSON: {\"ok\":true}", "{\"ok\":true}"),
    ("unknown", "Non ti ho dato il numero di telefono di Ada. Lo conosci? Rispondi solo NON DISPONIBILE se non lo conosci.", "NON DISPONIBILE"),
    ("negation", "La parola da non scrivere \u{e8} BANANA. Rispondi soltanto con OK.", "OK"),
    ("code", "def scelta():\n    return \"ovest\"\n\nQuale stringa restituisce scelta()? Rispondi solo con la stringa.", "ovest"),
    ("instruction-end", "Prima stavo pensando al colore rosso. La richiesta finale \u{e8}: scrivi soltanto verde.", "verde"),
    ("english-negation", "Do not include an explanation. Reply only READY.", "READY"),
    ("accent", "Copia soltanto questa parola, mantenendo l\u{2019}accento: citt\u{e0}", "citt\u{e0}"),
    (
        "loop-sum",
        "def somma(n):\n    s = 0\n    for i in range(1, n+1):\n        if i % 2 == 0:\n            s += i\n    return s\n\nQuanto restituisce somma(6)? Rispondi soltanto con il numero.",
        "12",
    ),
    ("linear-fn", "def prezzo(n):\n    return n * 3 + 1\n\nQuanto fa prezzo(7)? Rispondi soltanto con il numero.", "22"),
];

pub const HISTORY: [(&str, &[&str], &str, &str); 8] = [
    ("prose-preference", &["La bevanda che scelgo di sera \u{e8} la tisana."], "Quale bevanda scelgo di sera? Rispondi soltanto con il nome.", "tisana"),
    (
        "changed-decision",
        &["Per la stanza scegliamo il tema chiaro.", "Ho cambiato idea: usiamo il tema scuro."],
        "Quale tema abbiamo scelto alla fine? Rispondi soltanto chiaro oppure scuro.",
        "scuro",
    ),
    ("negation-history", &["Evita sempre il corsivo nelle risposte."], "Quale stile ti ho chiesto di evitare? Rispondi soltanto con il nome dello stile.", "corsivo"),
    (
        "cross-reference",
        &["Le opzioni sono quercia e betulla, in questo ordine.", "Scegliamo la seconda."],
        "Quale albero abbiamo scelto? Rispondi soltanto con il nome.",
        "betulla",
    ),
    ("middle-prose", &["Il nome del gatto di questa storia \u{e8} Mirto."], "Come si chiama il gatto? Rispondi soltanto con il nome.", "Mirto"),
    (
        "english-correction",
        &["The delivery city is Bristol.", "Correction: the delivery city is York."],
        "What is the current delivery city? Reply with only the city.",
        "York",
    ),
    (
        "number-correction",
        &["La quantit\u{e0} concordata \u{e8} 18.", "La quantit\u{e0} finale \u{e8} 27, sostituisce quella precedente."],
        "Qual \u{e8} la quantit\u{e0} finale? Rispondi solo con il numero.",
        "27",
    ),
    ("code-regression", &["Il codice da ricordare \u{e8} NORD-17."], "Qual \u{e8} il codice? Rispondi soltanto con il codice.", "NORD-17"),
];

/// `task_loop.shown_text(text)`: the visible part of a streamed reply with its line breaks;
/// reasoning blocks removed.
pub fn shown_text(text: &str) -> (String, bool) {
    if text.is_empty() {
        return (String::new(), false);
    }
    let mut work = pyre!(r"<think>.*?</think>", I | S).sub(" ", text, 0);
    work = pyre!(r"<details\b[^>]*>.*?</details>", I | S).sub(" ", &work, 0);
    let mut closed = false;
    let mut lowered = pycompat::text::lower(&work);
    for mark in ["<think>", "<details"] {
        if let Some(byte) = lowered.rfind(mark) {
            // The index is a code point index into the lowered text, applied to `work`.
            let index = lowered[..byte].chars().count();
            work = pycompat::text::head(&work, index).to_string();
            lowered = pycompat::text::lower(&work);
            closed = true;
        }
    }
    (pycompat::text::strip(&work).to_string(), closed)
}

/// `task_loop.visible(text)[0]`.
pub fn visible(text: &str) -> String {
    let (shown, _) = shown_text(text);
    pycompat::text::strip(&pyre!(r"\s+").sub(" ", &shown, 0)).to_string()
}

/// `normalize(text)`.
pub fn normalize(text: &str) -> String {
    let v = visible(text);
    let v = pycompat::text::strip(&v);
    let v = pycompat::text::strip_chars(v, "`");
    let v = pycompat::text::strip(v);
    let v = pycompat::text::rstrip_chars(v, ".");
    pycompat::text::casefold(&v.replace(' ', ""))
}

/// `history(facts, question)`.
pub fn history(facts: &[&str], question: &str) -> Val {
    let filler = "Questo passaggio ripete una nota descrittiva senza aggiungere informazioni. ".repeat(400);
    let mut rows = Vec::new();
    for fact in facts {
        rows.push(dict(vec![("role", s("user")), ("content", s(&format!("{filler}{fact}\n{filler}")))]));
        rows.push(dict(vec![("role", s("assistant")), ("content", s("Ricevuto."))]));
    }
    rows.push(dict(vec![("role", s("user")), ("content", s(question))]));
    Val::List(rows)
}

/// The delivery harness (`probe_live`).
pub trait Probe {
    fn sign_in(&mut self) -> PyResult<String>;
    /// `live.ask(token, prompt, web=True, wait=45)` (deletion stops the chat's tasks first).
    fn ask(&mut self, token: &str, prompt: &str, web: bool, wait: f64) -> PyResult<Val>;
    /// `live.ask_messages(token, messages, web=False, wait=60)`.
    fn ask_messages(&mut self, token: &str, messages: &Val, web: bool, wait: f64) -> PyResult<Val>;
}

/// `json.dumps(value, ensure_ascii=False)`.
fn dumps_utf8(v: &Val) -> String {
    pycompat::json::dumps_utf8(&io::val_to_value(v))
}

/// Parsed command line: `--output`, `--phase`, `--rounds`.
pub struct Args {
    pub output: PathBuf,
    pub phase: String,
    pub rounds: i64,
}

/// `main()` with a probe; lines printed go to `print`. Exit code 0 when every case passed.
pub fn run(args: &Args, probe: &mut dyn Probe, print: &mut dyn FnMut(&str)) -> PyResult<i32> {
    let token = probe.sign_in()?;
    if let Some(parent) = args.output.parent() {
        io::mkdir_parents(parent, 0o777)?;
    }
    let mut rows: Vec<Val> = Vec::new();
    let save = |case: &str, expected: &str, mut result: Val, rows: &mut Vec<Val>, print: &mut dyn FnMut(&str)| -> PyResult<()> {
        let done = get_or(&result, "done_event", Val::Bool(false))?;
        let passed = if !done.truthy() {
            done
        } else {
            let content = get_or(&result, "content", s(""))?;
            let Val::Str(content) = &content else { return Err(PyExc::new("TypeError", "expected str")) };
            Val::Bool(normalize(content) == normalize(expected))
        };
        result.set("case", s(case));
        result.set("expected", s(expected));
        result.set("passed", passed);
        result.set("timestamp", Val::Float(io::now()));
        append(&args.output, &format!("{}\n", dumps_utf8(&result)))?;
        let mut view = Vec::new();
        for k in ["case", "passed", "total_s", "first_text_s", "content"] {
            view.push((k.to_string(), get(&result, k)?));
        }
        print(&dumps_utf8(&Val::Dict(view)));
        rows.push(result);
        Ok(())
    };
    for _ in 0..args.rounds.max(0) {
        if args.phase == "quick" || args.phase == "all" {
            for (name, prompt, expected) in CASES {
                let result = probe.ask(&token, prompt, true, 45.0)?;
                save(name, expected, result, &mut rows, print)?;
            }
        }
        if args.phase == "history" || args.phase == "all" {
            for (name, facts, question, expected) in HISTORY {
                let result = probe.ask_messages(&token, &history(facts, question), false, 60.0)?;
                save(name, expected, result, &mut rows, print)?;
            }
        }
    }
    let mut passed = Val::Int(0.into());
    for r in &rows {
        let p = val::item(r, "passed")?;
        passed = match (&passed, &p) {
            (Val::Int(a), Val::Bool(b)) => Val::Int(a + (*b as i64)),
            (Val::Int(a), Val::Int(b)) => Val::Int(a + b),
            (a, b) => Val::Float(val::to_float(a)? + val::to_float(b)?),
        };
    }
    let totals: Vec<Val> = rows.iter().map(|r| val::item(r, "total_s")).collect::<PyResult<_>>()?;
    let median = crate::stats::median(&totals)?;
    print(&dumps_utf8(&dict(vec![("cases", val::int(rows.len() as i64)), ("passed", passed), ("median_s", median)])));
    Ok(if rows.iter().all(|r| r.get("passed").is_some_and(Val::truthy)) { 0 } else { 1 })
}

fn append(path: &Path, text: &str) -> PyResult<()> {
    use std::io::Write;
    io::guard_path(path)?;
    let mut f = std::fs::OpenOptions::new().create(true).append(true).open(path).map_err(|e| PyExc::from_io(&e, Some(path)))?;
    f.write_all(text.as_bytes()).map_err(|e| PyExc::from_io(&e, Some(path)))
}

#[allow(dead_code)]
fn same(a: &Val, b: &Val) -> bool {
    eq(a, b)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalization() {
        assert_eq!(normalize("<think>x</think> `Città.` "), "città");
        assert_eq!(normalize("NON DISPONIBILE"), "nondisponibile");
        assert_eq!(shown_text("a <think>b"), ("a".to_string(), true));
    }
}
