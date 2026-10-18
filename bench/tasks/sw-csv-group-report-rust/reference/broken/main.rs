// Deliberately broken: parses the input line by line, so a quoted field containing a newline is cut in two.
// Grouped report of a CSV (RFC 4180) read from stdin: count, sum and mean per group.
use std::collections::HashMap;
use std::io::{self, BufWriter, Read, Write};
use std::process;

fn fail(message: &str) -> ! {
    eprintln!("errore: {}", message);
    process::exit(2);
}

/// Splits the whole input into records. Err((record number, description)).
fn parse(input: &str) -> Result<Vec<Vec<String>>, (usize, &'static str)> {
    let mut records: Vec<Vec<String>> = Vec::new();
    for line in input.lines() {
        let mut one = parse_line(&format!("{}\n", line)).map_err(|(_, why)| (records.len() + 1, why))?;
        records.append(&mut one);
    }
    Ok(records)
}

fn parse_line(input: &str) -> Result<Vec<Vec<String>>, (usize, &'static str)> {
    let mut records: Vec<Vec<String>> = Vec::new();
    let mut record: Vec<String> = Vec::new();
    let mut field = String::new();
    let mut chars = input.chars().peekable();
    let (mut in_quotes, mut quoted, mut closed, mut at_start) = (false, false, false, true);
    while let Some(c) = chars.next() {
        let number = records.len() + 1;
        if in_quotes {
            if c == '"' {
                if chars.peek() == Some(&'"') {
                    chars.next();
                    field.push('"');
                } else {
                    in_quotes = false;
                    closed = true;
                }
            } else {
                field.push(c);
            }
            continue;
        }
        match c {
            ',' => {
                record.push(std::mem::take(&mut field));
                quoted = false;
                closed = false;
                at_start = true;
            }
            '\r' if chars.peek() == Some(&'\n') => {}
            '\n' => {
                record.push(std::mem::take(&mut field));
                records.push(std::mem::take(&mut record));
                quoted = false;
                closed = false;
                at_start = true;
            }
            '"' if at_start => {
                in_quotes = true;
                quoted = true;
                at_start = false;
            }
            '"' => return Err((number, "virgoletta in un campo non racchiuso tra virgolette")),
            _ if closed => return Err((number, "carattere dopo la virgoletta di chiusura")),
            _ => {
                field.push(c);
                at_start = false;
            }
        }
    }
    if in_quotes {
        return Err((records.len() + 1, "campo tra virgolette non chiuso"));
    }
    if quoted || !field.is_empty() || !record.is_empty() {
        record.push(field);
        records.push(record);
    }
    Ok(records)
}

fn number(text: &str) -> Option<f64> {
    let digits = text.strip_prefix('-').unwrap_or(text);
    let mut parts = digits.splitn(2, '.');
    let whole = parts.next().unwrap_or("");
    let fraction = parts.next();
    let all_digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    if !all_digits(whole) || fraction.map_or(false, |f| !all_digits(f)) {
        return None;
    }
    text.parse().ok()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("uso: app <colonna_gruppo> <colonna_valore>");
        process::exit(2);
    }
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        fail("l'input non è testo UTF-8");
    }
    let records = parse(&input).unwrap_or_else(|(n, why)| fail(&format!("record {}: {}", n, why)));
    let header = records.first().unwrap_or_else(|| fail("input vuoto, manca l'intestazione"));
    let column = |name: &str| {
        header.iter().position(|h| h == name).unwrap_or_else(|| fail(&format!("colonna {} non trovata", name)))
    };
    let (group_at, value_at) = (column(&args[1]), column(&args[2]));

    let mut groups: HashMap<&str, (u64, f64)> = HashMap::new();
    for (index, record) in records.iter().enumerate().skip(1) {
        let n = index + 1;
        if record.len() != header.len() {
            fail(&format!("record {}: {} campi invece di {}", n, record.len(), header.len()));
        }
        let value = number(&record[value_at])
            .unwrap_or_else(|| fail(&format!("record {}: valore non numerico {:?}", n, record[value_at])));
        let entry = groups.entry(record[group_at].as_str()).or_insert((0, 0.0));
        entry.0 += 1;
        entry.1 += value;
    }

    let mut rows: Vec<(&str, u64, f64)> = groups.into_iter().map(|(name, (count, sum))| (name, count, sum)).collect();
    rows.sort_by(|a, b| b.2.partial_cmp(&a.2).unwrap().then_with(|| a.0.cmp(b.0)));
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    writeln!(out, "gruppo\tconteggio\tsomma\tmedia").unwrap();
    for (name, count, sum) in rows {
        writeln!(out, "{}\t{}\t{:.2}\t{:.2}", name, count, sum, sum / count as f64).unwrap();
    }
}
