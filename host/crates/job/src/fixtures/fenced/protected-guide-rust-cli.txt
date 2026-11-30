description: Rust command-line program in one main.rs with the standard library: arguments, file or stdin, exit codes, sorted counts, number formatting.

# Rust CLI with the standard library

The project is a single `main.rs` compiled by `rustc --edition=2021` (profile `rust_build`,
binary `build/app`). Everything below is std; when the request names a crate (clap, regex, serde,
rand), use a Cargo.toml with crates from the offline mirror instead (skill offline-packages).

## Rules
- Keep logic in pure functions (`parse_args`, `count_words`, `sorted`); `main` only wires them
  together, prints and exits. Tests can then call the logic without a process.
- Errors go to stderr with `eprintln!`; results go to stdout. Never print debug text to stdout.
- Exit codes: 0 success, 1 runtime failure (missing file, bad data), 2 usage error, unless
  the request names others: then use exactly those. Call `std::process::exit` only in `main`.
- `HashMap` iteration order is random on every run. Always collect into a Vec and sort before
  printing; break ties with the key so the output is identical every time.
- Read input with `BufRead::lines()` (streams, constant memory). It returns `Err` on invalid
  UTF-8: report it, do not `unwrap()`.
- Write large output through one `BufWriter` around `stdout().lock()`; println! per line is slow.

## Complete, verified example (word counter)

```rust
use std::collections::HashMap;
use std::env;
use std::fs::File;
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::process;

struct Options { top: usize, ignore_case: bool, path: Option<String> } // None or "-" = stdin

const USAGE: &str = "usage: app [--top N] [--ignore-case] [FILE]";

fn parse_args(args: &[String]) -> Result<Options, String> {
    let mut opts = Options { top: 10, ignore_case: false, path: None };
    let mut i = 0;
    while i < args.len() {
        let a = args[i].as_str();
        match a {
            "--top" | "-n" => {
                i += 1;
                let v = args.get(i).ok_or("--top needs a value")?;
                opts.top = v.parse().map_err(|_| format!("invalid number: {}", v))?;
            }
            "--ignore-case" | "-i" => opts.ignore_case = true,
            _ if a.starts_with("--top=") => {
                let v = &a["--top=".len()..];
                opts.top = v.parse().map_err(|_| format!("invalid number: {}", v))?;
            }
            _ if a.starts_with('-') && a != "-" => return Err(format!("unknown option: {}", a)),
            _ if opts.path.is_some() => return Err("only one FILE allowed".to_string()),
            _ => opts.path = Some(a.to_string()),
        }
        i += 1;
    }
    Ok(opts)
}

fn count_words<R: BufRead>(reader: R, ignore_case: bool) -> io::Result<HashMap<String, u64>> {
    let mut counts = HashMap::new();
    for line in reader.lines() {
        let line = line?;
        for word in line.split_whitespace() {
            let w = if ignore_case { word.to_lowercase() } else { word.to_string() };
            *counts.entry(w).or_insert(0) += 1;
        }
    }
    Ok(counts)
}

// Count descending, ties by key ascending.
fn sorted(counts: HashMap<String, u64>) -> Vec<(String, u64)> {
    let mut rows: Vec<(String, u64)> = counts.into_iter().collect();
    rows.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    rows
}

fn run(opts: &Options) -> Result<(), String> {
    let reader: Box<dyn BufRead> = match opts.path.as_deref() {
        None | Some("-") => Box::new(BufReader::new(io::stdin())),
        Some(p) => Box::new(BufReader::new(
            File::open(p).map_err(|e| format!("cannot open {}: {}", p, e))?)),
    };
    let counts = count_words(reader, opts.ignore_case).map_err(|e| format!("read error: {}", e))?;
    let rows = sorted(counts);
    let total: u64 = rows.iter().map(|r| r.1).sum();
    let mut out = BufWriter::new(io::stdout().lock());
    for (word, n) in rows.iter().take(opts.top) {
        let pct = if total == 0 { 0.0 } else { 100.0 * *n as f64 / total as f64 };
        writeln!(out, "{:<8} {:>6} {:>6.2}%", word, n, pct).map_err(|e| e.to_string())?;
    }
    out.flush().map_err(|e| e.to_string())
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let opts = match parse_args(&args) {
        Ok(o) => o,
        Err(msg) => { eprintln!("error: {}\n{}", msg, USAGE); process::exit(2); }
    };
    if let Err(msg) = run(&opts) {
        eprintln!("error: {}", msg);
        process::exit(1);
    }
}
```

Try it: `build/app --top 3 words.txt`, or `build/app -i` with the text as stdin.
A missing file prints `error: cannot open missing.txt: No such file or directory (os error 2)`
and exits 1; `--top x` exits 2 with the usage line.

## Number formatting cheat sheet
- `{:.2}` rounds exact ties to even: 0.125 -> "0.12", 0.375 -> "0.38", 2.5 with `{:.0}` -> "2".
  If the request says "round half up", or for money, compute in integer cents (`i64`).
- `{:>8}` right-align, `{:<8}` left-align, `{:^8}` center, `{:08.3}` -> "0003.142". Widths are
  minimums: a longer value is never cut.
- `{:e}` -> "1.2345e3", `{:x}` -> "ff", `{:#x}` -> "0xff", `{:b}` binary, `{:?}` quotes strings.
- `" 1".parse::<i64>()` and `"1,5".parse::<f64>()` are errors: `trim()` first, replace the comma.
- Integer division truncates toward zero (-7 / 2 == -3). Debug builds panic on overflow, release
  builds wrap: use `checked_add` / `checked_mul` when it matters.

```rust
fn cents(c: i64) -> String {            // 123456 -> "1234.56", -5 -> "-0.05"
    let sign = if c < 0 { "-" } else { "" };
    let a = c.unsigned_abs();
    format!("{}{}.{:02}", sign, a / 100, a % 100)
}

fn thousands(n: u64) -> String {        // 1234567 -> "1,234,567" (std has no separator flag)
    let s = n.to_string();
    let mut out = String::new();
    for (i, ch) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 { out.push(','); }
        out.push(ch);
    }
    out
}
```

## Sorting recipes
- Strings sort by byte value: ["A", "B", "a", "b"]. Case-insensitive but still fixed:
  `w.sort_by_key(|s| (s.to_lowercase(), s.to_string()))` gives ["A", "a", "B", "b"].
- Floats are not `Ord`: `v.sort_by(|a, b| a.total_cmp(b))`.
- Need sorted keys while counting? Use `BTreeMap` instead of `HashMap`.
