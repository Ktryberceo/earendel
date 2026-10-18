// Deliberately broken: the new-file start of each hunk reuses the old-file start, ignoring earlier insertions and deletions.
// Minimal line diff in unified format (3 lines of context): app OLD NEW.
use std::io::{self, BufWriter, Write};
use std::process;

const CONTEXT: usize = 3;

#[derive(Clone, Copy, PartialEq)]
enum Op {
    Equal(usize, usize), // old index, new index
    Delete(usize),
    Insert(usize),
}

fn read_lines(path: &str) -> Vec<String> {
    match std::fs::read_to_string(path) {
        Ok(text) => text.split_inclusive('\n').map(|l| l.strip_suffix('\n').unwrap_or(l).to_string()).collect(),
        Err(error) => {
            eprintln!("app: {}: {}", path, error);
            process::exit(2);
        }
    }
}

/// Minimal edit script through a longest common subsequence (common prefix and suffix trimmed first).
fn diff(a: &[String], b: &[String]) -> Vec<Op> {
    let prefix = a.iter().zip(b).take_while(|(x, y)| x == y).count();
    let suffix = a[prefix..].iter().rev().zip(b[prefix..].iter().rev()).take_while(|(x, y)| x == y).count();
    let (x, y) = (&a[prefix..a.len() - suffix], &b[prefix..b.len() - suffix]);
    let (n, m) = (x.len(), y.len());
    // table[i][j] = LCS length of x[i..] and y[j..]
    let width = m + 1;
    let mut table = vec![0u32; (n + 1) * width];
    for i in (0..n).rev() {
        for j in (0..m).rev() {
            table[i * width + j] = if x[i] == y[j] {
                table[(i + 1) * width + j + 1] + 1
            } else {
                table[(i + 1) * width + j].max(table[i * width + j + 1])
            };
        }
    }
    let mut ops: Vec<Op> = (0..prefix).map(|k| Op::Equal(k, k)).collect();
    let (mut i, mut j) = (0, 0);
    while i < n || j < m {
        if i < n && j < m && x[i] == y[j] {
            ops.push(Op::Equal(prefix + i, prefix + j));
            i += 1;
            j += 1;
        } else if j == m || (i < n && table[(i + 1) * width + j] >= table[i * width + j + 1]) {
            ops.push(Op::Delete(prefix + i));
            i += 1;
        } else {
            ops.push(Op::Insert(prefix + j));
            j += 1;
        }
    }
    ops.extend((0..suffix).map(|k| Op::Equal(a.len() - suffix + k, b.len() - suffix + k)));
    ops
}

fn range(start: usize, count: usize) -> String {
    match count {
        0 => format!("{},0", start),
        1 => format!("{}", start + 1),
        _ => format!("{},{}", start + 1, count),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: app OLD NEW");
        process::exit(2);
    }
    let (a, b) = (read_lines(&args[1]), read_lines(&args[2]));
    let ops = diff(&a, &b);
    let changes: Vec<usize> = (0..ops.len()).filter(|&k| !matches!(ops[k], Op::Equal(..))).collect();
    if changes.is_empty() {
        return;
    }
    // Group changes whose gap of unchanged lines is at most 2 * CONTEXT.
    let mut groups: Vec<(usize, usize)> = Vec::new();
    for &k in &changes {
        match groups.last_mut() {
            Some((_, last)) if k - *last - 1 <= 2 * CONTEXT => *last = k,
            _ => groups.push((k, k)),
        }
    }
    let out = io::stdout();
    let mut out = BufWriter::new(out.lock());
    writeln!(out, "--- {}\n+++ {}", args[1], args[2]).unwrap();
    for (first, last) in groups {
        let start = first.saturating_sub(CONTEXT);
        let end = (last + CONTEXT + 1).min(ops.len());
        let hunk = &ops[start..end];
        // Positions where the hunk begins in each file: count lines consumed before `start`.
        let old_start = ops[..start].iter().filter(|o| !matches!(o, Op::Insert(_))).count();
        let new_start = old_start;
        let old_count = hunk.iter().filter(|o| !matches!(o, Op::Insert(_))).count();
        let new_count = hunk.iter().filter(|o| !matches!(o, Op::Delete(_))).count();
        writeln!(out, "@@ -{} +{} @@", range(old_start, old_count), range(new_start, new_count)).unwrap();
        for op in hunk {
            match *op {
                Op::Equal(i, _) => writeln!(out, " {}", a[i]),
                Op::Delete(i) => writeln!(out, "-{}", a[i]),
                Op::Insert(j) => writeln!(out, "+{}", b[j]),
            }
            .unwrap();
        }
    }
    out.flush().unwrap();
    drop(out);
    process::exit(1);
}
