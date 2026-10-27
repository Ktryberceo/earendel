// DEFECT: partial fix: - and / and division by zero are fixed, but the new ^ takes its operands the wrong way round (b a ^ computes a to the power b).
//! RPN calculator: reads one expression per line from stdin (`3 4 + 2 *`) and prints one
//! result per line, with up to 6 decimals and trailing zeros removed.
use std::io::{self, BufRead, BufWriter, Write};

/// Evaluates one line of space-separated tokens; the first error wins.
fn evaluate(line: &str) -> Result<f64, String> {
    let mut stack: Vec<f64> = Vec::new();
    for token in line.split_whitespace() {
        match token {
            "+" | "-" | "*" | "/" | "^" => {
                // The right operand is on top of the stack: `a b -` means a - b.
                let right = stack.pop().ok_or("stack underflow")?;
                let left = stack.pop().ok_or("stack underflow")?;
                let value = match token {
                    "+" => left + right,
                    "-" => left - right,
                    "*" => left * right,
                    "/" => {
                        if right == 0.0 {
                            return Err("division by zero".to_string());
                        }
                        left / right
                    }
                    _ => right.powf(left),
                };
                if value.is_nan() {
                    return Err("domain".to_string());
                }
                stack.push(value);
            }
            "sqrt" => {
                let value = stack.pop().ok_or("stack underflow")?;
                if value < 0.0 {
                    return Err("domain".to_string());
                }
                stack.push(value.sqrt());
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

    fn err(message: &str) -> Result<f64, String> {
        Err(message.to_string())
    }

    #[test]
    fn adds_and_multiplies() {
        assert_eq!(evaluate("3 4 + 2 *"), Ok(14.0));
        assert_eq!(evaluate("2.5 2 *"), Ok(5.0));
    }

    #[test]
    fn subtraction_and_division_keep_operand_order() {
        assert_eq!(evaluate("10 4 -"), Ok(6.0));
        assert_eq!(evaluate("8 2 /"), Ok(4.0));
        assert_eq!(evaluate("1 2 - 3 -"), Ok(-4.0));
        assert_eq!(evaluate("-2.5 0.5 /"), Ok(-5.0));
    }

    #[test]
    fn division_by_zero_is_an_error() {
        assert_eq!(evaluate("1 0 /"), err("division by zero"));
        assert_eq!(evaluate("0 1 /"), Ok(0.0));
        assert_eq!(evaluate("1 2 2 - /"), err("division by zero"));
    }

    #[test]
    fn power_and_square_root() {
        assert_eq!(evaluate("2 10 ^"), Ok(1024.0));
        assert_eq!(evaluate("9 0.5 ^"), Ok(3.0));
        assert_eq!(evaluate("2 -1 ^"), Ok(0.5));
        assert_eq!(evaluate("16 sqrt"), Ok(4.0));
        assert_eq!(evaluate("-4 sqrt"), err("domain"));
        assert_eq!(evaluate("-8 0.5 ^"), err("domain"));
        assert_eq!(evaluate("sqrt"), err("stack underflow"));
    }

    #[test]
    fn formats_results() {
        assert_eq!(format_number(14.0), "14");
        assert_eq!(format_number(0.1 + 0.2), "0.3");
        assert_eq!(format_number(2.0 / 3.0), "0.666667");
        assert_eq!(format_number(-0.0), "0");
    }

    #[test]
    fn reports_errors_left_to_right() {
        assert_eq!(evaluate("1 +"), err("stack underflow"));
        assert_eq!(evaluate("1 2 x"), err("unknown token x"));
        assert_eq!(evaluate("1 2"), err("too many values"));
        assert_eq!(evaluate("1 0 / x"), err("division by zero"));
        assert_eq!(evaluate("x 1 0 /"), err("unknown token x"));
    }
}
