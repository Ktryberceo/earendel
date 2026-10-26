// DEFECT: off-by-one in the merge condition (< instead of <=): touching intervals, and intervals exactly N apart with --gap N, stay separate.
use std::io::{self, BufWriter, Read, Write};
use std::process;

/// Parses the input lines into intervals; errors carry the 1-based line number.
fn parse(input: &str) -> Result<Vec<(i64, i64)>, String> {
    let mut intervals = Vec::new();
    for (index, line) in input.lines().enumerate() {
        let number = index + 1;
        let fields: Vec<&str> = line.split_whitespace().collect();
        if fields.is_empty() {
            continue;
        }
        if fields.len() != 2 {
            return Err(format!("riga {}: servono esattamente due interi", number));
        }
        let start: i64 = fields[0]
            .parse()
            .map_err(|_| format!("riga {}: '{}' non è un intero", number, fields[0]))?;
        let end: i64 = fields[1]
            .parse()
            .map_err(|_| format!("riga {}: '{}' non è un intero", number, fields[1]))?;
        if start > end {
            return Err(format!("riga {}: inizio maggiore di fine", number));
        }
        intervals.push((start, end));
    }
    Ok(intervals)
}

/// Sorts and merges intervals that overlap, touch, or are at most `gap` apart.
fn merge(mut intervals: Vec<(i64, i64)>, gap: i64) -> Vec<(i64, i64)> {
    intervals.sort_unstable();
    let mut merged: Vec<(i64, i64)> = Vec::with_capacity(intervals.len());
    for (start, end) in intervals {
        match merged.last_mut() {
            Some(last) if (start as i128) - (last.1 as i128) < gap as i128 => {
                if end > last.1 {
                    last.1 = end;
                }
            }
            _ => merged.push((start, end)),
        }
    }
    merged
}

fn covered(merged: &[(i64, i64)]) -> i128 {
    merged.iter().map(|&(s, e)| e as i128 - s as i128).sum()
}

fn parse_args(args: &[String]) -> Result<i64, String> {
    let mut gap = 0i64;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--gap" => {
                let value = args.get(i + 1).ok_or("--gap richiede un valore")?;
                gap = value
                    .parse::<i64>()
                    .ok()
                    .filter(|g| *g >= 0)
                    .ok_or_else(|| format!("--gap: valore non valido '{}'", value))?;
                i += 2;
            }
            other => return Err(format!("argomento sconosciuto '{}'", other)),
        }
    }
    Ok(gap)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let gap = match parse_args(&args) {
        Ok(g) => g,
        Err(message) => {
            eprintln!("{}", message);
            eprintln!("uso: main [--gap N] < intervalli.txt");
            process::exit(2);
        }
    };
    let mut input = String::new();
    if let Err(error) = io::stdin().read_to_string(&mut input) {
        eprintln!("lettura di stdin fallita: {}", error);
        process::exit(1);
    }
    let intervals = match parse(&input) {
        Ok(list) => list,
        Err(message) => {
            eprintln!("{}", message);
            process::exit(1);
        }
    };
    let merged = merge(intervals, gap);
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    for (s, e) in &merged {
        writeln!(out, "{} {}", s, e).unwrap();
    }
    writeln!(out, "totale coperto: {}", covered(&merged)).unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn merges_overlapping_and_sorts() {
        let merged = merge(vec![(5, 8), (1, 3), (2, 4)], 0);
        assert_eq!(merged, vec![(1, 4), (5, 8)]);
        assert_eq!(covered(&merged), 6);
    }

    #[test]
    fn touching_intervals_merge() {
        assert_eq!(merge(vec![(1, 3), (3, 5)], 0), vec![(1, 5)]);
        assert_eq!(merge(vec![(1, 3), (4, 5)], 0), vec![(1, 3), (4, 5)]);
    }

    #[test]
    fn gap_merges_close_intervals() {
        let input = vec![(5, 8), (1, 3), (2, 4), (8, 10), (12, 12)];
        assert_eq!(merge(input.clone(), 1), vec![(1, 10), (12, 12)]);
        assert_eq!(covered(&merge(input, 2)), 11);
    }

    #[test]
    fn contained_interval_does_not_shrink() {
        assert_eq!(merge(vec![(0, 10), (2, 3)], 0), vec![(0, 10)]);
    }

    #[test]
    fn rejects_reversed_and_malformed_lines() {
        assert_eq!(parse("1 2\n\n5 3\n").unwrap_err(), "riga 3: inizio maggiore di fine");
        assert!(parse("1 2 3\n").unwrap_err().starts_with("riga 1"));
        assert!(parse("1 x\n").unwrap_err().starts_with("riga 1"));
    }

    #[test]
    fn rejects_bad_gap() {
        assert!(parse_args(&["--gap".into()]).is_err());
        assert!(parse_args(&["--gap".into(), "-1".into()]).is_err());
        assert_eq!(parse_args(&["--gap".into(), "3".into()]), Ok(3));
    }
}
