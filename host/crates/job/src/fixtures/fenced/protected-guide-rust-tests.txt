description: Rust unit tests in main.rs under #[cfg(test)]: pure functions, in-memory input, files only under build/, never process::exit.

# Rust unit tests that pass in the sandbox

`rust_test` compiles main.rs with `rustc --test` into `build/tests` and runs it. The tests live
in the same file, in `#[cfg(test)] mod tests { use super::*; ... }`. The runner prints
`test result: ok. N passed`; the host accepts a test check only when that summary shows tests
that ran and none failed.

## Rules
- Test pure functions with in-memory input. Anything that takes `R: BufRead` accepts
  `"line 1\nline 2\n".as_bytes()`; anything that takes `W: Write` accepts a `Vec<u8>`.
- Code under test never calls `std::process::exit`, `panic!` for user errors, or reads
  `std::env::args()`. One exit kills the whole test binary before the summary is printed, and
  the check fails with no result. Return `Result` and let `main` decide the exit code.
- Files: never write to `/tmp` (permission denied). Writing a new or changed file anywhere in
  the project outside `build/` makes the whole check fail with `sources_changed`. Use
  `std::env::current_dir()?.join("build")` and a name unique to the test (tests run in
  parallel threads, so two tests must never share one file).
- Test the exact output text: build it into a String or Vec<u8> and `assert_eq!` it whole.
- Put shared helpers outside `mod tests` only if `main` uses them too; otherwise rustc warns
  about dead code in the normal build (harmless, but noisy).
- Imports used only by tests go inside `mod tests`, or the normal build warns.

## Pattern 1: parse with a typed error, test every branch

```rust
use std::fs;
use std::io::{self, BufRead};
use std::path::Path;

#[derive(Debug, PartialEq)]
enum ParseError { Empty, BadNumber(usize, String) } // 1-based line, text

fn parse_sum<R: BufRead>(reader: R) -> Result<i64, ParseError> {
    let (mut total, mut seen) = (0i64, false);
    for (i, line) in reader.lines().enumerate() {
        let line = line.map_err(|e| ParseError::BadNumber(i + 1, e.to_string()))?;
        let t = line.trim();
        if t.is_empty() || t.starts_with('#') { continue; }
        total += t.parse::<i64>().map_err(|_| ParseError::BadNumber(i + 1, t.to_string()))?;
        seen = true;
    }
    if seen { Ok(total) } else { Err(ParseError::Empty) }
}

fn sum_file(path: &Path) -> io::Result<Result<i64, ParseError>> {
    Ok(parse_sum(io::BufReader::new(fs::File::open(path)?)))
}

fn main() {
    let Some(path) = std::env::args().nth(1) else {
        eprintln!("usage: app FILE");
        std::process::exit(2);
    };
    match sum_file(Path::new(&path)) {
        Ok(Ok(total)) => println!("{}", total),
        Ok(Err(e)) => { eprintln!("error: {:?}", e); std::process::exit(1); }
        Err(e) => { eprintln!("error: cannot read {}: {}", path, e); std::process::exit(1); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn sums_numbers_and_skips_comments() {
        assert_eq!(parse_sum("1\n# note\n\n-3\n10\n".as_bytes()), Ok(8));
    }

    #[test]
    fn reports_line_of_bad_number() {
        assert_eq!(parse_sum("1\nx2\n".as_bytes()), Err(ParseError::BadNumber(2, "x2".to_string())));
    }

    #[test]
    fn empty_input_is_an_error() {
        assert_eq!(parse_sum("".as_bytes()), Err(ParseError::Empty));
    }

    // Only when a real file is needed: under build/, one name per test.
    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::current_dir().unwrap().join("build").join("test-scratch");
        fs::create_dir_all(&dir).unwrap();
        dir.join(name)
    }

    #[test]
    fn reads_a_real_file() {
        let path = scratch("numbers.txt");
        fs::write(&path, "4\n5\n").unwrap();
        assert_eq!(sum_file(&path).unwrap(), Ok(9));
    }

    #[test]
    fn missing_file_is_io_error() {
        assert!(sum_file(&scratch("does-not-exist.txt")).is_err());
    }
}
```

## Pattern 2: capture output and test the decision, not the exit

```rust
fn report<W: std::io::Write>(out: &mut W, rows: &[(String, u32)]) -> std::io::Result<()> {
    for (name, n) in rows { writeln!(out, "{}: {}", name, n)?; }
    Ok(())
}
// In tests:
//     let mut buf = Vec::new();
//     report(&mut buf, &[("a".to_string(), 2)]).unwrap();
//     assert_eq!(String::from_utf8(buf).unwrap(), "a: 2\n");
```

A function `run(args: &[String], out: &mut impl Write) -> Result<(), String>` holds all
decisions; tests call `run(&["x".to_string()], &mut buf)` and assert the `Err` text.
`#[should_panic(expected = "...")]` tests a deliberate panic (programmer error), not user input.

## Reading failures
- `error[E0...]` before `running N tests`: a compile error; fix the first one first.
- `running N tests` and no `test result:` line: something exited the process or aborted.
- `thread 'tests::x' panicked at main.rs:LINE` then `left: .. right: ..`: compare both values
  character by character; trailing spaces and `\n` are the usual difference.
- Output of passing tests is hidden; failing tests show their `println!` output.
