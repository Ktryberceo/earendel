// wordfreq: word frequencies over a directory tree, counted by N worker threads.
use std::collections::HashMap;
use std::fs;
use std::io::{self, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::exit;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::thread;

fn usage(message: &str) -> ! {
    eprintln!("errore: {}", message);
    eprintln!("uso: wordfreq <cartella> --threads <N> --top <K>");
    exit(2);
}

fn collect_files(dir: &Path, out: &mut Vec<PathBuf>) -> io::Result<()> {
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        if kind.is_dir() {
            collect_files(&entry.path(), out)?;
        } else if kind.is_file() {
            out.push(entry.path());
        }
    }
    Ok(())
}

fn count_text(text: &str, counts: &mut HashMap<String, u64>) {
    let mut word = String::new();
    for c in text.chars() {
        if c.is_alphanumeric() {
            word.extend(c.to_lowercase());
        } else if !word.is_empty() {
            *counts.entry(std::mem::take(&mut word)).or_insert(0) += 1;
        }
    }
    if !word.is_empty() {
        *counts.entry(word).or_insert(0) += 1;
    }
}

fn parse_number(value: Option<&String>, name: &str, max: usize) -> usize {
    match value.and_then(|v| v.parse::<usize>().ok()) {
        Some(n) if n >= 1 && n <= max => n,
        _ => usage(&format!("{} non valido", name)),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut dir: Option<PathBuf> = None;
    let mut threads: Option<usize> = None;
    let mut top: Option<usize> = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--threads" => {
                threads = Some(parse_number(args.get(i + 1), "--threads", 64));
                i += 2;
            }
            "--top" => {
                top = Some(parse_number(args.get(i + 1), "--top", usize::MAX));
                i += 2;
            }
            other if dir.is_none() && !other.starts_with("--") => {
                dir = Some(PathBuf::from(other));
                i += 1;
            }
            other => usage(&format!("argomento inatteso: {}", other)),
        }
    }
    let dir = dir.unwrap_or_else(|| usage("manca la cartella"));
    let threads = threads.unwrap_or_else(|| usage("manca --threads"));
    let top = top.unwrap_or_else(|| usage("manca --top"));
    if !dir.is_dir() {
        usage(&format!("{} non è una cartella", dir.display()));
    }

    let mut files = Vec::new();
    if let Err(e) = collect_files(&dir, &mut files) {
        usage(&format!("lettura di {} fallita: {}", dir.display(), e));
    }
    let files = Arc::new(files);
    let next = Arc::new(AtomicUsize::new(0));

    // Each worker takes the next unclaimed file and counts into its own map; maps are merged at the end.
    let workers: Vec<_> = (0..threads)
        .map(|_| {
            let files = Arc::clone(&files);
            let next = Arc::clone(&next);
            thread::spawn(move || {
                let mut counts: HashMap<String, u64> = HashMap::new();
                loop {
                    let index = next.fetch_add(1, Ordering::Relaxed);
                    if index >= files.len() {
                        break;
                    }
                    match fs::read(&files[index]) {
                        Ok(bytes) => count_text(&String::from_utf8_lossy(&bytes), &mut counts),
                        Err(e) => eprintln!("avviso: {}: {}", files[index].display(), e),
                    }
                }
                counts
            })
        })
        .collect();

    let mut total: HashMap<String, u64> = HashMap::new();
    for worker in workers {
        let counts = worker.join().expect("thread di lavoro terminato con errore");
        if total.is_empty() {
            total = counts;
            continue;
        }
        for (word, n) in counts {
            *total.entry(word).or_insert(0) += n;
        }
    }

    let words: u64 = total.values().sum();
    let mut ranked: Vec<(&String, &u64)> = total.iter().collect();
    ranked.sort_by(|a, b| b.1.cmp(a.1).then_with(|| a.0.cmp(b.0)));

    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    let _ = writeln!(out, "parole {}", words);
    let _ = writeln!(out, "distinte {}", total.len());
    for (word, n) in ranked.into_iter().take(top) {
        let _ = writeln!(out, "{} {}", n, word);
    }
    let _ = out.flush();
}
