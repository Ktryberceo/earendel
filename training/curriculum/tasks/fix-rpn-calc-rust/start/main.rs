//! RPN calculator: reads one expression per line from stdin (`3 4 + 2 *`) and prints one
//! result per line, with up to 6 decimals and trailing zeros removed.
use std::io::{self, BufRead, BufWriter, Write};

/// Evaluates one line of space-separated tokens.
fn evaluate(line: &str) -> Result<f64, String> {
    let mut stack: Vec<f64> = Vec::new();
    for token in line.split_whitespace() {
        match token {
            "+" | "-" | "*" | "/" => {
                let a = stack.pop().ok_or("stack underflow")?;
                let b = stack.pop().ok_or("stack underflow")?;
                stack.push(match token {
                    "+" => a + b,
                    "-" => a - b,
                    "*" => a * b,
                    _ => a / b,
                });
            }
            _ => match token.parse::<f64>() {
                Ok(value) => stack.push(value),
                Err(_) => return Err(format!("unknown token {}", token)),
            },
        }
    }
    match stack.len() {
        0 => Err("stack underflow".to_string()),
        1 => Ok(stack[0]),
        _ => Err("too many values".to_string()),
    }
}

/// Up to 6 decimals, trailing zeros and a trailing dot removed; never prints "-0".
fn format_number(value: f64) -> String {
    let mut text = format!("{:.6}", value);
    if text.contains('.') {
        text = text.trim_end_matches('0').trim_end_matches('.').to_string();
    }
    if text == "-0" {
        text = "0".to_string();
    }
    text
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    for line in stdin.lock().lines() {
        let line = line.expect("cannot read stdin");
        if line.trim().is_empty() {
            continue;
        }
        match evaluate(&line) {
            Ok(value) => writeln!(out, "{}", format_number(value)).unwrap(),
            Err(message) => writeln!(out, "error: {}", message).unwrap(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn adds_and_multiplies() {
        assert_eq!(evaluate("3 4 + 2 *"), Ok(14.0));
        assert_eq!(evaluate("2.5 2 *"), Ok(5.0));
    }

    #[test]
    fn formats_results() {
        assert_eq!(format_number(14.0), "14");
        assert_eq!(format_number(0.1 + 0.2), "0.3");
        assert_eq!(format_number(2.0 / 3.0), "0.666667");
        assert_eq!(format_number(-0.0), "0");
    }

    #[test]
    fn reports_errors() {
        assert_eq!(evaluate("1 +"), Err("stack underflow".to_string()));
        assert_eq!(evaluate("1 2 x"), Err("unknown token x".to_string()));
        assert_eq!(evaluate("1 2"), Err("too many values".to_string()));
    }
}
