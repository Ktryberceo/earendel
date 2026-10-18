// Page replacement simulator: FIFO, LRU and OPT over a reference string read from stdin.
use std::io::{self, BufWriter, Read, Write};
use std::process::exit;

#[derive(Clone, Copy)]
enum Algo {
    Fifo,
    Lru,
    Opt,
}

impl Algo {
    fn name(self) -> &'static str {
        match self {
            Algo::Fifo => "FIFO",
            Algo::Lru => "LRU",
            Algo::Opt => "OPT",
        }
    }
}

fn fail(message: &str) -> ! {
    eprintln!("errore: {}", message);
    exit(2);
}

/// Runs one algorithm; returns the fault count and, when `trace` is set, writes one line per step.
fn simulate(algo: Algo, frames: usize, refs: &[u64], trace: Option<&mut dyn Write>) -> io::Result<usize> {
    let mut slots: Vec<Option<u64>> = vec![None; frames];
    // Per slot: load time (FIFO) or last use time (LRU).
    let mut stamp: Vec<usize> = vec![0; frames];
    let mut faults = 0;
    let mut out = trace;
    for (step, &page) in refs.iter().enumerate() {
        let hit = slots.iter().position(|s| *s == Some(page));
        match hit {
            Some(i) => {
                if let Algo::Lru = algo {
                    stamp[i] = step;
                }
            }
            None => {
                faults += 1;
                let target = match slots.iter().position(|s| s.is_none()) {
                    Some(empty) => empty,
                    None => victim(algo, &slots, &stamp, refs, step),
                };
                slots[target] = Some(page);
                stamp[target] = step;
            }
        }
        if let Some(w) = out.as_deref_mut() {
            write!(w, "{} {} {} {}", algo.name(), step + 1, page, if hit.is_some() { "H" } else { "F" })?;
            for s in &slots {
                match s {
                    Some(p) => write!(w, " {}", p)?,
                    None => write!(w, " -")?,
                }
            }
            writeln!(w)?;
        }
    }
    Ok(faults)
}

fn victim(algo: Algo, slots: &[Option<u64>], stamp: &[usize], refs: &[u64], step: usize) -> usize {
    match algo {
        Algo::Fifo | Algo::Lru => (0..slots.len()).min_by_key(|&i| stamp[i]).unwrap(),
        Algo::Opt => {
            let mut best = 0;
            let mut best_next = 0usize;
            for (i, s) in slots.iter().enumerate() {
                let page = s.unwrap();
                let next = refs[step + 1..]
                    .iter()
                    .position(|&r| r == page)
                    .map(|d| step + 1 + d)
                    .unwrap_or(usize::MAX);
                if next == usize::MAX {
                    return i; // lowest index among pages never used again
                }
                if next > best_next {
                    best_next = next;
                    best = i;
                }
            }
            best
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut frames: Option<usize> = None;
    let mut trace = false;
    for a in &args {
        if a == "--trace" {
            trace = true;
        } else if frames.is_none() {
            match a.parse::<usize>() {
                Ok(n) if n >= 1 => frames = Some(n),
                _ => fail("il numero di frame deve essere un intero positivo"),
            }
        } else {
            fail("argomento inatteso");
        }
    }
    let frames = frames.unwrap_or_else(|| fail("uso: pagine <frame> [--trace]"));
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        fail("input non leggibile");
    }
    let mut refs = Vec::new();
    for token in input.split_whitespace() {
        match token.parse::<u64>() {
            Ok(p) => refs.push(p),
            Err(_) => fail(&format!("riferimento non valido: {}", token)),
        }
    }
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    let mut totals = Vec::new();
    for algo in [Algo::Fifo, Algo::Lru, Algo::Opt] {
        let faults = if trace {
            simulate(algo, frames, &refs, Some(&mut out as &mut dyn Write))
        } else {
            simulate(algo, frames, &refs, None)
        }
        .unwrap_or_else(|_| exit(1));
        totals.push((algo, faults));
    }
    for (algo, faults) in totals {
        let _ = writeln!(out, "{} {}", algo.name(), faults);
    }
    let _ = out.flush();
}
