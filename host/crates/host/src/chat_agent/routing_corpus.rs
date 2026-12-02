//! Routing corpus (night of 2026-11-26): requests a person would type, written for this test only (none
//! taken from the repository's tests, the bench or `output/`), with the reading a person means. Two
//! of six live requests failed on 2026-11-26 only because nobody had typed their wording before.
//!
//! Each request goes through the real [`route_request`] (rules, then the rescues). When the rules leave
//! it to the classifier, a stand-in classifier answers what a correct one would (the expected path and,
//! for a job, whether it has a native window) but names no language: the host's reading must then be
//! right by itself. A follow-up is routed after its earlier request, in the same chat. The contract
//! comes from [`di::developer_request`], as the job gets it.
//!
//! Spec: alternatives separated by ` | `, each `chat`, `file`, `job` or `run` (a job that only runs or
//! reads, `run_only`), then for a job `rt=<rust|python|node|shell|generic|any>`, and when they apply `fmt=html`,
//! `role=<backend|frontend>`, `launch` (a native window to start), `err` (the input help, no job).
//! A line with alternatives is a reading this corpus could not decide; the report names them.

use super::*;

struct Stand {
    asked: usize,
    answer: Map<String, Value>,
}

struct Idle;

impl ModelStream for Idle {
    fn start(&mut self, _: &Value, _: f64) -> Result<(), StreamError> {
        panic!("the stand-in classifier answers; no model is asked")
    }
    fn next_chunk(&mut self) -> Result<Option<Value>, StreamError> {
        Ok(None)
    }
}

#[derive(Debug, Clone, PartialEq)]
struct Want {
    kind: String,
    rt: Option<String>,
    fmt: Option<String>,
    role: String,
    launch: bool,
    err: bool,
    /// Some(true): continues the chat's project; Some(false): a new one.
    cont: Option<bool>,
}

fn parse(spec: &str) -> Vec<Want> {
    spec.split(" | ")
        .map(|alt| {
            let mut parts = alt.split_whitespace();
            let kind = parts.next().unwrap().to_string();
            assert!(["chat", "file", "job", "run"].contains(&kind.as_str()), "{spec}");
            let mut want = Want { kind, rt: None, fmt: None, role: "development".into(), launch: false, err: false, cont: None };
            for part in parts {
                match part.split_once('=') {
                    Some(("rt", v)) => want.rt = Some(v.into()),
                    Some(("fmt", v)) => want.fmt = Some(v.into()),
                    Some(("role", v)) => want.role = v.into(),
                    None if part == "launch" => want.launch = true,
                    None if part == "err" => want.err = true,
                    None if part == "cont" => want.cont = Some(true),
                    None if part == "new" => want.cont = Some(false),
                    _ => panic!("{spec}: {part}"),
                }
            }
            assert!(!["job", "run"].contains(&want.kind.as_str()) || want.rt.is_some() || want.err, "{spec}: a job names its runtime");
            want
        })
        .collect()
}

/// What the host made of one turn: the path, and for a job its contract fields.
#[derive(Debug)]
struct Got {
    path: String,
    by_rule: bool,
    contract: Option<Value>,
}

impl Got {
    fn matches(&self, want: &Want) -> bool {
        let path = if want.kind == "run" { "job" } else { want.kind.as_str() };
        if self.path != path {
            return false;
        }
        let Some(c) = &self.contract else { return path != "job" };
        let err = truthy(&c["skill_error"]);
        if err || want.err {
            return err == want.err;
        }
        (want.rt.as_deref() == Some("any") || c["runtime"].as_str() == want.rt.as_deref())
            && c.get("static_format").and_then(Value::as_str) == want.fmt.as_deref()
            && c["run_only"] == json!(want.kind == "run")
            && c["role"].as_str() == Some(want.role.as_str())
            && c["needs_launch"] == json!(want.launch)
            && want.cont.is_none_or(|cont| truthy(c.get("continues").unwrap_or(&Value::Null)) == cont)
    }

    fn describe(&self) -> String {
        let rule = if self.by_rule { "rule" } else { "classifier" };
        match &self.contract {
            Some(c) if self.path == "job" => format!(
                "job ({rule}) rt={} fmt={} ro={} role={} launch={} err={} continues={}",
                c["runtime"], c.get("static_format").unwrap_or(&Value::Null), c["run_only"], c["role"], c["needs_launch"],
                c.get("skill_error").unwrap_or(&Value::Null), c.get("continues").unwrap_or(&Value::Null)
            ),
            _ => format!("{} ({rule})", self.path),
        }
    }
}

fn route_turn(messages: &[Value], want: &Want, routes: &mut Routes) -> Got {
    let mut body = json!({"model": "qwen3.6:35b-coding", "messages": messages});
    let mut answer = empty_action(match want.kind.as_str() {
        "run" | "job" => "develop",
        other => other,
    });
    answer.insert("graphical".into(), json!(want.launch));
    let mut stand = Stand { asked: 0, answer };
    let mut decide = |_: Value, _: bool| {
        stand.asked += 1;
        Ok(Value::Object(stand.answer.clone()))
    };
    let route = route_request(&mut body, false, None, Some(&mut decide), routes, None, &mut Idle).unwrap().expect("a route");
    let path = match route["route"].as_str().unwrap() {
        "develop" => "job",
        other => other,
    }
    .to_string();
    let contract = (path == "job").then(|| di::developer_request(&body, true, routes)).flatten();
    let path = if path == "job" && contract.is_none() { "job without contract".into() } else { path };
    Got { path, by_rule: stand.asked == 0, contract }
}

/// Earlier requests a follow-up continues: (key, text, spec). A follow-up names a chain as `a>b`.
const PRIORS: [(&str, &str, &str); 18] = [
    ("test_en", "never mind, it was just a test", "chat"),
    ("test_it", "lascia perdere, era solo una prova", "chat"),
    ("nochange_en", "Don't touch the code, just tell me which tests fail", "run rt=python"),
    ("nochange_it", "non toccare il codice, dimmi solo quali test falliscono", "run rt=python"),
    ("keep_it", "lascia stare i colori, cambia solo il formato delle date", "job rt=python cont"),
    ("keep_en", "leave the colours alone, only change the date format", "job rt=python cont"),
    ("drop_en", "forget it, cancel the project", "chat"),
    ("drop_it", "lascia perdere, annulla il progetto", "chat"),
    ("py_en", "write a script that turns a csv of expenses into a json summary", "job rt=python"),
    ("page_en", "make a breakout game I can play in the browser", "job rt=python fmt=html"),
    ("rust_en", "create a rust cli that hashes every file in a directory", "job rt=rust"),
    ("node_en", "write a node.js server that returns the current time as json", "job rt=node role=backend"),
    ("py_it", "scrivi uno script che trasforma un csv di spese in un riepilogo json", "job rt=python"),
    ("page_it", "fammi un gioco breakout da giocare nel browser", "job rt=python fmt=html"),
    ("rust_it", "crea un programma da riga di comando in rust che calcola l'hash di ogni file di una cartella", "job rt=rust"),
    ("node_it", "scrivi un server node.js che risponde con l'ora corrente in json", "job rt=node role=backend"),
    ("win_en", "build me a desktop app in rust with a window that shows a stopwatch", "job rt=rust launch"),
    ("win_it", "fammi un'app desktop in rust con una finestra che mostra un cronometro", "job rt=rust launch"),
];

/// (language, prior key or "", request, spec).
const CORPUS: &[(&str, &str, &str, &str)] = &[
    // English: chat.
    ("en", "", "hey, how are you?", "chat"),
    ("en", "", "What's the difference between a process and a thread?", "chat"),
    ("en", "", "can you explain what a closure is in javascript", "chat"),
    ("en", "", "how do i reverse a list in python", "chat"),
    ("en", "", "Why does the Rust compiler complain that a borrowed value does not live long enough?", "chat"),
    ("en", "", "Show me an example of a for loop in Go", "chat"),
    ("en", "", "tell me a joke about programmers", "chat"),
    ("en", "", "Translate good morning into Japanese", "chat"),
    ("en", "", "how would I build a neural network from scratch?", "chat"),
    ("en", "", "I'd like to learn how to make games, where do I start?", "chat"),
    ("en", "", "Is Python or Rust better for a beginner?", "chat"),
    ("en", "", "What can you do?", "chat"),
    ("en", "", "answer in JSON: list three primary colours", "chat"),
    ("en", "", "write a haiku about compilers", "chat"),
    ("en", "", "I wrote a program that crashes when the list is empty, what could cause that?", "chat"),
    ("en", "", "what's a good name for a weather app?", "chat"),
    ("en", "", "Write a shell one-liner to find files bigger than 1GB", "chat"),
    // English: files.
    ("en", "", "Give me a CSV file with the 10 largest countries by area", "file"),
    ("en", "", "export a PDF with a short summary of the French revolution", "file"),
    ("en", "", "make a spreadsheet with my monthly budget categories", "file"),
    ("en", "", "Write a markdown file with a packing list for a ski trip", "file"),
    ("en", "", "Generate a JSON file listing the planets with their mass and radius", "file"),
    // English: new jobs.
    ("en", "", "write me a python script that renames all the jpg files in a folder by the date they were taken", "job rt=python"),
    ("en", "", "I'd like a small tool that converts celsius to fahrenheit", "job rt=python"),
    ("en", "", "make a tetris-like game i can play in the browser", "job rt=python fmt=html"),
    ("en", "", "Build a REST API in Python for a todo list stored in SQLite", "job rt=python role=backend"),
    ("en", "", "Create a command line app in Rust that counts the words in a file", "job rt=rust"),
    ("en", "", "Please write a bash script that backs up my Documents folder every night", "job rt=shell"),
    ("en", "", "Can you make me a snake game?", "job rt=python fmt=html"),
    ("en", "", "I need a script to merge several CSV files into one", "job rt=python"),
    ("en", "", "build me a calculator app with a native mac window", "job rt=rust launch"),
    ("en", "", "Create a desktop app in Rust that shows a clock in a window", "job rt=rust launch"),
    ("en", "", "Write a Node.js server that serves the files of a folder", "job rt=node role=backend"),
    ("en", "", "I want a React frontend for a recipe list", "job rt=node role=frontend"),
    // Known refusal (coordinator, 2026-11-26): two languages in one request get the input help.
    ("en", "", "a React frontend and a Python FastAPI backend for a notes app", "job err"),
    ("en", "", "Make a website for my bakery with a menu page and a contact page", "job rt=python fmt=html role=frontend"),
    ("en", "", "Create a single HTML page with an interactive periodic table", "job rt=python fmt=html"),
    ("en", "", "Write a C++ program that sorts numbers", "job rt=generic"),
    ("en", "", "Could you write a program that simulates a bouncing ball with gravity?", "job rt=python fmt=html"),
    ("en", "", "Write a python program that draws a fractal tree", "job rt=python"),
    ("en", "", "create a typescript library for parsing dates, with unit tests", "job rt=node"),
    ("en", "", "make a cargo project for a tiny key-value store, tests included", "job rt=rust"),
    ("en", "", "set up an npm package that formats phone numbers", "job rt=node"),
    ("en", "", "Build a pomodoro timer", "job rt=python fmt=html"),
    ("en", "", "make a quiz app about world capitals", "job rt=python fmt=html"),
    ("en", "", "can u make a todo list app thx", "job rt=python fmt=html"),
    ("en", "", "writ a pyhton scrpit that sums the numbers in a file", "job rt=python"),
    ("en", "", "a script that sorts my photos into folders by year, could you write that?", "job rt=python"),
    ("en", "", "Write a script that runs every morning and checks the weather", "job rt=python"),
    // Known refusal (coordinator, 2026-11-26): two languages in one request get the input help.
    ("en", "", "Write a Rust program and a Python script that both print the primes below 100", "job err"),
    // Looked at or clicked, no technology named (coordinator, 2026-11-26): one offline HTML page.
    ("en", "", "make me a countdown timer for my workouts", "job rt=python fmt=html"),
    ("en", "", "I need a simple calculator", "job rt=python fmt=html"),
    ("en", "", "build a dashboard that shows my monthly expenses as charts", "job rt=python fmt=html"),
    ("en", "", "a flashcard app to learn spanish words", "job rt=python fmt=html"),
    ("en", "", "create a color picker that shows the hex code", "job rt=python fmt=html"),
    ("en", "", "can you make a stopwatch with lap times", "job rt=python fmt=html"),
    ("en", "", "make a landing page for my podcast", "job rt=python fmt=html"),
    ("en", "", "build a drawing app where I can sketch with the mouse", "job rt=python fmt=html"),
    ("en", "", "a habit tracker where I tick off each day", "job rt=python fmt=html"),
    ("en", "", "make a typing speed test", "job rt=python fmt=html"),
    ("en", "", "a little piano I can play with the keyboard", "job rt=python fmt=html"),
    ("en", "", "create a small website for my photography portfolio", "job rt=python fmt=html role=frontend"),
    // ...unless a language, a terminal or a native window is named, or it works on files.
    ("en", "", "make a countdown timer in Python", "job rt=python"),
    ("en", "", "a command-line calculator, please", "job rt=generic"),
    ("en", "", "a habit tracker with a native Mac window", "job rt=rust launch"),
    ("en", "", "a stopwatch that runs in the terminal", "job rt=python"),
    ("en", "", "an app that renames the photos in a folder by date", "job rt=python"),
    ("en", "", "a dashboard in React for my sales numbers", "job rt=node"),
    // A question about code: a read-only job in a project chat, the chat otherwise; a one-liner is chat.
    ("en", "", "what does a parse function usually do?", "chat"),
    ("en", "py_en", "where does it read the input file?", "run rt=python"),
    ("en", "", "give me a bash one-liner to count the lines of all .py files", "chat"),
    // English: follow-ups after a delivery.
    ("en", "py_en", "Run the tests", "run rt=python"),
    ("en", "page_en", "it doesn't start", "job rt=python fmt=html"),
    ("en", "page_en", "now add a high score table", "job rt=python fmt=html"),
    ("en", "page_en", "the score never resets when I lose, fix it", "job rt=python fmt=html"),
    ("en", "py_en", "can you add a --verbose flag?", "job rt=python"),
    ("en", "rust_en", "compile it and tell me if there are warnings", "run rt=rust"),
    ("en", "py_en", "just run it on the sample file and show me the output", "run rt=python"),
    ("en", "py_en", "What does the parse function in my project do?", "run rt=python"),
    ("en", "rust_en", "Can you check whether the project still compiles?", "run rt=rust"),
    ("en", "py_en", "please look at the code and tell me where the config file is read", "run rt=python"),
    ("en", "py_en", "Don't change anything, just tell me which tests fail", "run rt=python"),
    ("en", "py_en", "ok go ahead", "job rt=python"),
    ("en", "py_en", "thanks, that works great", "chat"),
    ("en", "py_en", "what language did you write it in?", "chat"),
    ("en", "py_en", "Make it faster", "job rt=python"),
    ("en", "py_en", "Fix the bug where negative amounts crash the summary", "job rt=python"),
    ("en", "py_en", "Write unit tests for the project and make sure they pass", "job rt=python"),
    ("en", "node_en", "start the server", "run rt=node role=backend"),
    ("en", "py_en", "explain the code you wrote", "run rt=python"),
    ("en", "win_en", "the window is too small, make it bigger", "job rt=rust launch"),
    ("en", "win_en", "launch it again", "run rt=rust launch"),
    ("en", "rust_en", "the project doesn't compile anymore", "job rt=rust"),
    ("en", "py_en>nochange_en", "ok, now fix the failing ones", "job rt=python cont"),
    ("en", "py_en>keep_en", "and add the grand total at the bottom", "job rt=python cont"),
    ("en", "py_en>drop_en", "write a script that counts the lines of a file", "job rt=python new"),
    ("en", "py_en>test_en", "write a script that lists the empty folders", "job rt=python new"),
    ("en", "py_en", "when I run it nothing happens", "job rt=python"),
    ("en", "page_en", "the game should start with three lives", "job rt=python fmt=html"),
    ("en", "py_en", "it should check the input before saving", "job rt=python"),
    ("en", "page_en", "what about a pause button?", "job rt=python fmt=html"),
    ("en", "page_en", "add a new level", "job rt=python fmt=html cont"),
    ("en", "py_en", "add another column with the average", "job rt=python cont"),
    ("en", "", "write a script that tidies the files on my desktop", "job rt=python"),
    ("en", "", "make a tool that works on Windows and Mac", "job rt=python"),
    ("en", "", "a tool that shows which files are duplicates", "job rt=python"),
    ("en", "page_en", "why doesn't it start?", "job rt=python fmt=html"),
    ("en", "py_en", "could you make it print the totals in euros?", "job rt=python"),
    // Italian: chat.
    ("it", "", "ciao!", "chat"),
    ("it", "", "che cos'è una variabile d'ambiente?", "chat"),
    ("it", "", "mi spieghi la differenza tra git merge e git rebase", "chat"),
    ("it", "", "come si legge un file json in python?", "chat"),
    ("it", "", "perchè il mio programma in python va in loop?", "chat"),
    ("it", "", "mostrami un esempio di classe in Java", "chat"),
    ("it", "", "raccontami una barzelletta sui programmatori", "chat"),
    ("it", "", "traduci in inglese: il gatto è sul tavolo", "chat"),
    ("it", "", "come costruirei una rete neurale da zero?", "chat"),
    ("it", "", "vorrei imparare a fare videogiochi, da dove comincio?", "chat"),
    ("it", "", "meglio Python o Rust per iniziare?", "chat"),
    ("it", "", "cosa sai fare?", "chat"),
    ("it", "", "rispondi in JSON: tre colori primari", "chat"),
    ("it", "", "scrivi una poesia sui compilatori", "chat"),
    ("it", "", "dimmi il comando per trovare i file più grandi di 1GB", "chat"),
    ("it", "", "il file main.py, cosa fa di solito in un progetto?", "chat"),
    ("it", "", "voglio capire come funziona un programma che usa i thread", "chat"),
    ("it", "", "ho fatto un programma che si blocca quando la lista è vuota, secondo te perché?", "chat"),
    // Italian: files.
    ("it", "", "fammi un file CSV con le regioni italiane e i loro capoluoghi", "file"),
    ("it", "", "preparami un PDF con la ricetta della carbonara", "file"),
    ("it", "", "crea un foglio Excel per le spese di casa", "file"),
    ("it", "", "scrivi in un file di testo la lista delle cose da portare in vacanza", "file"),
    ("it", "", "genera un file JSON con i pianeti, la loro massa e il raggio", "file"),
    // Italian: new jobs.
    ("it", "", "mi faresti uno script che rinomina le foto con la data dello scatto", "job rt=python"),
    ("it", "", "serve un programmino per convertire euro in dollari", "job rt=python"),
    ("it", "", "vorrei un gioco tipo pong da giocare nel browser", "job rt=python fmt=html"),
    ("it", "", "Scrivimi un'API in Python con FastAPI per gestire le prenotazioni", "job rt=python role=backend"),
    ("it", "", "crea un'applicazione da riga di comando in Rust che calcola il codice fiscale", "job rt=rust"),
    ("it", "", "uno script bash che pulisce la cartella dei download, per favore", "job rt=shell"),
    ("it", "", "fammi il gioco dell'impiccato", "job rt=python fmt=html"),
    ("it", "", "ho bisogno di uno script per unire dei PDF", "job rt=python"),
    ("it", "", "fammi una calcolatrice con una finestra per il Mac", "job rt=rust launch"),
    ("it", "", "crea un'app desktop in Rust che mostra l'ora in una finestra", "job rt=rust launch"),
    ("it", "", "scrivi un server in Node che serve i file di una cartella", "job rt=node role=backend"),
    ("it", "", "voglio un frontend React per una lista di ricette", "job rt=node role=frontend"),
    // Known refusal (coordinator, 2026-11-26): two languages in one request get the input help.
    ("it", "", "un frontend in React e un backend in Python per le note", "job err"),
    ("it", "", "fammi un sito per la mia pizzeria con il menù e i contatti", "job rt=python fmt=html role=frontend"),
    ("it", "", "crea una pagina HTML con una tavola periodica interattiva", "job rt=python fmt=html"),
    ("it", "", "scrivi un programma in C++ che ordina dei numeri", "job rt=generic"),
    ("it", "", "potresti scrivere un programma che simula una palla che rimbalza con la gravità?", "job rt=python fmt=html"),
    ("it", "", "scrivi un programma python che disegna un albero frattale", "job rt=python"),
    ("it", "", "crea una libreria typescript per leggere le date, con i test", "job rt=node"),
    ("it", "", "fammi un progetto cargo per un piccolo database chiave-valore", "job rt=rust"),
    ("it", "", "prepara un pacchetto npm che formatta i numeri di telefono", "job rt=node"),
    ("it", "", "fammi un timer pomodoro", "job rt=python fmt=html"),
    ("it", "", "crea un quiz sulle capitali del mondo", "job rt=python fmt=html"),
    ("it", "", "mi fai un'app per la lista della spesa?", "job rt=python fmt=html"),
    ("it", "", "fammi un programa che conta le parole di un testo", "job rt=python"),
    ("it", "", "un convertitore da metri a piedi, me lo scrivi?", "job rt=python"),
    ("it", "", "Per favore crea uno script zsh che svuota la cache di npm", "job rt=shell"),
    // Known refusal (coordinator, 2026-11-26): two languages in one request get the input help.
    ("it", "", "Scrivi uno script Python e uno bash per fare il backup", "job err"),
    ("it", "", "un programma che ogni mattina controlla il meteo, me lo prepari?", "job rt=python"),
    // Looked at or clicked, no technology named (coordinator, 2026-11-26): one offline HTML page.
    ("it", "", "fammi un conto alla rovescia per gli allenamenti", "job rt=python fmt=html"),
    ("it", "", "mi serve una calcolatrice semplice", "job rt=python fmt=html"),
    ("it", "", "crea una dashboard con le spese del mese in grafici", "job rt=python fmt=html"),
    ("it", "", "un'app di flashcard per imparare le parole di tedesco", "job rt=python fmt=html"),
    ("it", "", "fammi un cronometro con i giri", "job rt=python fmt=html"),
    ("it", "", "prepara una pagina di presentazione per il mio podcast", "job rt=python fmt=html"),
    ("it", "", "vorrei un'app per disegnare col mouse", "job rt=python fmt=html"),
    ("it", "", "crea un tracker delle abitudini dove spunto ogni giorno", "job rt=python fmt=html"),
    ("it", "", "fammi un test di velocità di battitura", "job rt=python fmt=html"),
    ("it", "", "un piccolo pianoforte da suonare con la tastiera", "job rt=python fmt=html"),
    ("it", "", "fammi un sito per il mio studio di yoga", "job rt=python fmt=html role=frontend"),
    ("it", "", "crea un selettore di colori che mostra il codice esadecimale", "job rt=python fmt=html"),
    // ...unless a language, a terminal or a native window is named, or it works on files.
    ("it", "", "un timer pomodoro in Python che suona alla fine", "job rt=python"),
    ("it", "", "fammi una calcolatrice da riga di comando", "job rt=generic"),
    ("it", "", "fammi un cronometro con una finestra nativa per il Mac", "job rt=rust launch"),
    ("it", "", "un'app che rinomina le foto di una cartella con la data", "job rt=python"),
    ("it", "", "una dashboard in React per le vendite", "job rt=node"),
    // A question about code: a read-only job in a project chat, the chat otherwise; a one-liner is chat.
    ("it", "", "cosa fa di solito la funzione main in un programma Rust?", "chat"),
    ("it", "py_it", "quale funzione calcola il totale?", "run rt=python"),
    ("it", "", "scrivimi un comando da una riga per contare i file in una cartella", "chat"),
    // Italian: follow-ups after a delivery.
    ("it", "py_it", "lancia i test", "run rt=python"),
    ("it", "page_it", "non parte", "job rt=python fmt=html"),
    ("it", "page_it", "adesso aggiungi il punteggio massimo", "job rt=python fmt=html"),
    ("it", "page_it", "quando perdo il punteggio non si azzera, sistemalo", "job rt=python fmt=html"),
    ("it", "py_it", "aggiungi un'opzione per scegliere la valuta", "job rt=python"),
    ("it", "rust_it", "compilalo e dimmi se ci sono warning", "run rt=rust"),
    ("it", "py_it", "eseguilo col file di esempio e fammi vedere l'output", "run rt=python"),
    ("it", "py_it", "cosa fa la funzione principale del progetto?", "run rt=python"),
    ("it", "rust_it", "puoi verificare che compili ancora?", "run rt=rust"),
    ("it", "py_it", "guarda il codice e dimmi dove viene letta la configurazione", "run rt=python"),
    ("it", "py_it", "non cambiare niente, dimmi solo quali test falliscono", "run rt=python"),
    ("it", "py_it", "ok procedi", "job rt=python"),
    ("it", "py_it", "grazie, funziona benissimo", "chat"),
    ("it", "py_it", "in che linguaggio l'hai scritto?", "chat"),
    ("it", "py_it", "rendilo più veloce", "job rt=python"),
    ("it", "py_it", "correggi il bug per cui le spese negative fanno crashare il riepilogo", "job rt=python"),
    ("it", "py_it", "scrivi i test per il progetto e falli passare", "job rt=python"),
    ("it", "node_it", "avvia il server", "run rt=node role=backend"),
    ("it", "py_it", "spiegami il codice che hai scritto", "run rt=python"),
    ("it", "win_it", "la finestra è troppo piccola, ingrandiscila", "job rt=rust launch"),
    ("it", "win_it", "rilancialo", "run rt=rust launch"),
    ("it", "rust_it", "il progetto non compila più", "job rt=rust"),
    ("it", "py_it>nochange_it", "ok, adesso correggi quelli che falliscono", "job rt=python cont"),
    ("it", "py_it>keep_it", "e aggiungi anche il totale in fondo", "job rt=python cont"),
    ("it", "py_it>drop_it", "scrivi uno script che conta le righe di un file", "job rt=python new"),
    ("it", "py_it>test_it", "scrivi uno script che elenca le cartelle vuote", "job rt=python new"),
    ("it", "py_it", "quando lo lancio non succede niente", "job rt=python"),
    ("it", "page_it", "il gioco dovrebbe avviarsi con tre vite", "job rt=python fmt=html"),
    ("it", "py_it", "deve controllare che il file esista prima di leggerlo", "job rt=python"),
    ("it", "page_it", "e se ci fosse un tasto pausa?", "job rt=python fmt=html"),
    ("it", "page_it", "aggiungi un altro nemico", "job rt=python fmt=html cont"),
    ("it", "py_it", "aggiungi un'altra colonna con la media", "job rt=python cont"),
    ("it", "", "fammi un convertitore e salvalo sul desktop", "job rt=python"),
    ("it", "", "uno strumento che funzioni su Windows e su Mac per rinominare le foto", "job rt=python"),
    ("it", "", "un programmino che elenca i file più grandi", "job rt=python"),
    ("it", "page_it", "perché non si avvia?", "job rt=python fmt=html"),
    ("it", "py_it", "puoi renderlo più veloce?", "job rt=python"),
];

fn user(text: &str) -> Value {
    json!({"role": "user", "content": text})
}

#[test]
fn the_routing_corpus_reads_each_request_as_a_person_means_it() {
    let (mut failed, mut undecided, mut deferred) = (Vec::new(), Vec::new(), 0usize);
    let (en, it) = (CORPUS.iter().filter(|c| c.0 == "en").count(), CORPUS.iter().filter(|c| c.0 == "it").count());
    assert!(CORPUS.len() >= 120 && en.abs_diff(it) <= 10, "{en} English, {it} Italian");
    for (_, prior, text, spec) in CORPUS {
        let wants = parse(spec);
        let mut routes = Routes::new();
        let mut messages = Vec::new();
        let mut earlier_ok = true;
        for prior in prior.split('>').filter(|p| !p.is_empty()) {
            let (_, prior_text, prior_spec) = PRIORS.iter().find(|p| p.0 == prior).unwrap_or_else(|| panic!("{prior}"));
            let prior_want = &parse(prior_spec)[0];
            messages.push(user(prior_text));
            let got = route_turn(&messages, prior_want, &mut routes);
            if !got.matches(prior_want) {
                failed.push(format!("{prior_text} (earlier request of «{text}»)\n    want {prior_spec}\n    got  {}", got.describe()));
                earlier_ok = false;
                break;
            }
            messages.push(json!({"role": "assistant", "content": "Done: here is what ran and what it printed."}));
        }
        if !earlier_ok {
            continue;
        }
        messages.push(user(text));
        let got = route_turn(&messages, &wants[0], &mut routes);
        // The generic runtime leaves toolchain choice with the actor. Preserve every
        // word of the user’s request, especially a language outside the built-in profiles.
        if spec == &"job rt=generic" {
            assert_eq!(got.contract.as_ref().and_then(|c| c["request"].as_str()), Some(*text));
        }
        if !got.by_rule {
            deferred += 1;
        }
        if wants.len() > 1 {
            undecided.push(format!("{text} -> {}", got.describe()));
        }
        if !wants.iter().any(|w| got.matches(w)) {
            failed.push(format!("{text}\n    want {spec}\n    got  {}", got.describe()));
        }
    }
    eprintln!("routing corpus: {} requests ({en} English, {it} Italian), {deferred} left to the classifier", CORPUS.len());
    eprintln!("undecided readings:\n  {}", undecided.join("\n  "));
    assert!(failed.is_empty(), "{} of {} misread:\n  {}", failed.len(), CORPUS.len(), failed.join("\n  "));
}

/// Wiped install, build a04c2a1c (2026-11-26): «build me a little space shooter … arrow keys … score and
/// sound» was routed by the classifier with `runtime: python`, and the job wrote a tkinter program instead
/// of the page a person opens at once. What the person wrote decides, not the classifier's guess: with
/// no language, technology, native window or terminal named, something visual or interactive is a page
/// whatever runtime the route proposes. Written for this test only; most avoid the word «game».
/// (request, guessed runtime, guessed graphical, want a page)
const CLASSIFIER_GUESSES: &[(&str, Option<&str>, bool, bool)] = &[
    ("build me a little space shooter with a ship I move with the arrow keys, enemies coming down, a score and sound", Some("python"), false, true),
    ("build me a little space shooter with a ship I move with the arrow keys, enemies coming down, a score and sound", Some("python"), true, true),
    ("a platformer where a cat jumps between clouds", Some("python"), true, true),
    ("a snake I steer with the arrow keys that grows when it eats", Some("python"), false, true),
    ("something tetris-like with falling blocks and a score", Some("node"), true, true),
    ("pong for two players on one keyboard", Some("python"), true, true),
    ("a paint program where I can pick colours and draw with the mouse", Some("python"), false, true),
    ("a little piano I play with the keyboard, with real sounds", Some("node"), false, true),
    ("an analog clock with moving hands", Some("python"), true, true),
    ("an analog clock with moving hands", Some("rust"), true, true),
    ("a breakout clone with a paddle and bricks", Some("rust"), true, true),
    ("uno sparatutto spaziale con la navicella che muovo con le frecce, i nemici che scendono, il punteggio e i suoni", Some("python"), false, true),
    ("un platform dove un gatto salta tra le nuvole", Some("python"), true, true),
    ("un serpente che guido con le frecce e che si allunga quando mangia", Some("python"), false, true),
    ("qualcosa tipo tetris con i blocchi che cadono e il punteggio", Some("node"), true, true),
    ("pong per due giocatori sulla stessa tastiera", Some("python"), true, true),
    ("un programma per dipingere dove scelgo i colori e disegno col mouse", Some("python"), false, true),
    ("un piccolo pianoforte da suonare con la tastiera, con suoni veri", Some("node"), false, true),
    ("un orologio analogico con le lancette che si muovono", Some("rust"), true, true),
    ("un clone di breakout con la racchetta e i mattoncini", Some("python"), true, true),
    // A language, a native window or a terminal named by the person still wins.
    ("a space shooter in Python with pygame", Some("python"), true, false),
    ("a snake that runs in the terminal", Some("python"), false, false),
    ("an analog clock in a native Mac window", Some("rust"), true, false),
    ("uno sparatutto spaziale in Rust con una finestra nativa", Some("rust"), true, false),
    ("un serpente da giocare nel terminale", Some("python"), false, false),
    ("un orologio analogico in Node", Some("node"), true, false),
    // No visual or interactive thing: the guessed runtime stands.
    ("a script that renames my photos by date", Some("python"), false, false),
    ("uno strumento che conta le parole di un file", Some("node"), false, false),
];

#[test]
fn a_runtime_the_classifier_guessed_does_not_turn_a_page_into_a_program() {
    let mut failed = Vec::new();
    for (text, runtime, graphical, page) in CLASSIFIER_GUESSES {
        let mut routes = Routes::new();
        routes.remember(text, json!({"route": "develop", "runtime": runtime, "graphical": graphical, "desktop": false, "source": "model"}));
        let c = di::developer_request(&json!({"messages": [user(text)]}), true, &routes).expect("a contract");
        let is_page = c.get("static_format").and_then(Value::as_str) == Some("html");
        let ok = if *page {
            is_page && c["runtime"] != json!("rust") && c["needs_launch"] == json!(false) && !truthy(c.get("skill_error").unwrap_or(&Value::Null))
        } else {
            !is_page && (runtime.is_none() || c["runtime"].as_str() == *runtime)
        };
        if !ok {
            failed.push(format!("{text} (guess {runtime:?}, graphical {graphical}): want page={page}, got rt={} fmt={} launch={}",
                c["runtime"], c.get("static_format").unwrap_or(&Value::Null), c["needs_launch"]));
        }
    }
    assert!(failed.is_empty(), "{} of {}:\n  {}", failed.len(), CLASSIFIER_GUESSES.len(), failed.join("\n  "));
}

/// In a follow-up the first request decides: a page whose route carried a guessed runtime stays a page,
/// and a delivered script stays a script when a later message asks to draw something.
#[test]
fn in_a_follow_up_the_first_request_decides_page_or_program() {
    for (first, guess, next, page) in [
        ("a snake I steer with the arrow keys that grows when it eats", "python", "add a pause when I press space", true),
        ("un serpente che guido con le frecce e che si allunga quando mangia", "python", "aggiungi la pausa con la barra spaziatrice", true),
        ("write a script that sums the expenses of a csv by month", "python", "now draw a chart of the totals", false),
        ("scrivi uno script che somma le spese di un csv per mese", "python", "adesso disegna un grafico dei totali", false),
    ] {
        let mut routes = Routes::new();
        let route = json!({"route": "develop", "runtime": guess, "graphical": false, "desktop": false, "source": "model"});
        routes.remember(first, route.clone());
        routes.remember(next, route);
        let body = json!({"messages": [user(first), {"role": "assistant", "content": "Done."}, user(next)]});
        let c = di::developer_request(&body, true, &routes).expect("a contract");
        assert_eq!(c["continues"], json!(true), "{next}: {c}");
        assert_eq!(c.get("static_format").and_then(Value::as_str) == Some("html"), page, "{next}: {c}");
        assert_eq!(c["runtime"], json!("python"), "{next}: {c}");
    }
}
