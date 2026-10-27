//! Conta righe, parole e byte come `wc`.
//!
//! Uso: app [-l] [-w] [-c] file...   (senza file legge lo standard input)

use std::env;
use std::fs::File;
use std::io::{self, Read};
use std::process;

#[derive(Debug, Default, Clone, Copy, PartialEq)]
struct Counts {
    lines: u64,
    words: u64,
    bytes: u64,
}

impl Counts {
    fn add(&mut self, other: Counts) {
        self.lines += other.lines;
        self.words += other.words;
        self.bytes += other.bytes;
    }
}

/// Spazi bianchi ASCII: spazio, \t, \n, \r, tab verticale (0x0B), form feed (0x0C).
/// `u8::is_ascii_whitespace` esclude 0x0B, quindi non va bene qui.
fn is_space(byte: u8) -> bool {
    matches!(byte, b' ' | b'\t' | b'\n' | b'\r' | 0x0B | 0x0C)
}

/// Contatore incrementale: una parola può essere spezzata tra due blocchi letti.
#[derive(Default)]
struct Counter {
    counts: Counts,
    in_word: bool,
}

impl Counter {
    fn feed(&mut self, chunk: &[u8]) {
        self.counts.bytes += chunk.len() as u64;
        for &byte in chunk {
            if byte == b'\n' {
                self.counts.lines += 1;
            }
            if is_space(byte) {
                self.in_word = false;
            } else if !self.in_word {
                self.in_word = true;
                self.counts.words += 1;
            }
        }
    }
}

fn count_reader(mut reader: impl Read) -> io::Result<Counts> {
    let mut counter = Counter::default();
    let mut buffer = vec![0u8; 64 * 1024];
    loop {
        let read = match reader.read(&mut buffer) {
            Ok(0) => break,
            Ok(n) => n,
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error),
        };
        counter.feed(&buffer[..read]);
    }
    Ok(counter.counts)
}

#[derive(Debug, PartialEq)]
struct Columns {
    lines: bool,
    words: bool,
    bytes: bool,
}

fn parse_args(args: &[String]) -> Result<(Columns, Vec<String>), String> {
    let mut columns = Columns { lines: false, words: false, bytes: false };
    let mut files = Vec::new();
    for arg in args {
        if arg.len() > 1 && arg.starts_with('-') {
            for flag in arg[1..].chars() {
                match flag {
                    'l' => columns.lines = true,
                    'w' => columns.words = true,
                    'c' => columns.bytes = true,
                    other => return Err(format!("opzione sconosciuta: -{other}")),
                }
            }
        } else {
            files.push(arg.clone());
        }
    }
    if !columns.lines && !columns.words && !columns.bytes {
        columns = Columns { lines: true, words: true, bytes: true };
    }
    Ok((columns, files))
}

fn format_line(counts: Counts, columns: &Columns, name: Option<&str>) -> String {
    let mut line = String::new();
    if columns.lines {
        line.push_str(&format!("{:>8}", counts.lines));
    }
    if columns.words {
        line.push_str(&format!("{:>8}", counts.words));
    }
    if columns.bytes {
        line.push_str(&format!("{:>8}", counts.bytes));
    }
    if let Some(name) = name {
        line.push(' ');
        line.push_str(name);
    }
    line
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let (columns, files) = match parse_args(&args) {
        Ok(parsed) => parsed,
        Err(message) => {
            eprintln!("app: {message}");
            eprintln!("uso: app [-l] [-w] [-c] file...");
            process::exit(2);
        }
    };
    if files.is_empty() {
        match count_reader(io::stdin().lock()) {
            Ok(counts) => println!("{}", format_line(counts, &columns, None)),
            Err(error) => {
                eprintln!("app: errore leggendo lo standard input: {error}");
                process::exit(1);
            }
        }
        return;
    }
    let mut total = Counts::default();
    let mut status = 0;
    for name in &files {
        let result = File::open(name).and_then(count_reader);
        match result {
            Ok(counts) => {
                total.add(counts);
                println!("{}", format_line(counts, &columns, Some(name)));
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                eprintln!("app: {name}: file non trovato");
                status = 1;
            }
            Err(error) => {
                eprintln!("app: {name}: {error}");
                status = 1;
            }
        }
    }
    if files.len() > 1 {
        println!("{}", format_line(total, &columns, Some("totale")));
    }
    process::exit(status);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn count(data: &[u8]) -> Counts {
        count_reader(data).unwrap()
    }

    #[test]
    fn example_file() {
        assert_eq!(count(b"ciao mondo\nsecondo rigo\n"), Counts { lines: 2, words: 4, bytes: 24 });
    }

    #[test]
    fn every_ascii_whitespace_separates_words() {
        assert_eq!(count(b"a b\tc\nd\re\x0bf\x0cg").words, 7);
        assert_eq!(count(b"  \t\x0b\x0c\r\n ").words, 0);
    }

    #[test]
    fn last_line_without_newline_is_not_a_line() {
        assert_eq!(count(b"uno\ndue"), Counts { lines: 1, words: 2, bytes: 7 });
        assert_eq!(count(b""), Counts::default());
    }

    #[test]
    fn non_utf8_bytes_are_word_bytes() {
        assert_eq!(count(&[0xff, 0xfe, b' ', 0x80]).words, 2);
    }

    #[test]
    fn word_split_across_chunks_counts_once() {
        let mut counter = Counter::default();
        counter.feed(b"par");
        counter.feed(b"ola due");
        assert_eq!(counter.counts.words, 2);
    }

    #[test]
    fn flags_combine_and_keep_column_order() {
        let args: Vec<String> = ["-cl", "x"].iter().map(|s| s.to_string()).collect();
        let (columns, files) = parse_args(&args).unwrap();
        assert_eq!(columns, Columns { lines: true, words: false, bytes: true });
        assert_eq!(files, vec!["x".to_string()]);
        let counts = Counts { lines: 2, words: 4, bytes: 24 };
        assert_eq!(format_line(counts, &columns, Some("a.txt")), "       2      24 a.txt");
        assert!(parse_args(&["-x".to_string()]).is_err());
    }
}
