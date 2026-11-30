use std::env;
use std::fs::File;
use std::io::{self, BufRead, BufReader};
use std::process;

const USAGE: &str = "usage: accept-261130-ccf165e74749-33-en FILE\n\
                     counts words in FILE; use - to read from standard input\n\
                     options: -h, --help";

enum Cli {
    Help,
    Run(String),
}

fn parse_args(args: &[String]) -> Result<Cli, String> {
    match args {
        [] => Err("missing FILE argument".to_string()),
        [a] if a == "-h" || a == "--help" => Ok(Cli::Help),
        [path] => Ok(Cli::Run(path.clone())),
        _ => Err("expected exactly one FILE argument".to_string()),
    }
}

fn count_words<R: BufRead>(reader: R) -> io::Result<u64> {
    let mut count = 0u64;
    for line in reader.lines() {
        let line = line?;
        count += line.split_whitespace().count() as u64;
    }
    Ok(count)
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    let cli = match parse_args(&args) {
        Ok(cli) => cli,
        Err(msg) => {
            eprintln!("error: {}\n{}", msg, USAGE);
            process::exit(2);
        }
    };
    match cli {
        Cli::Help => {
            println!("{}", USAGE);
        }
        Cli::Run(path) => {
            let reader: Box<dyn BufRead> = if path == "-" {
                Box::new(BufReader::new(io::stdin()))
            } else {
                match File::open(&path) {
                    Ok(f) => Box::new(BufReader::new(f)),
                    Err(e) => {
                        eprintln!("error: cannot open {}: {}", path, e);
                        process::exit(1);
                    }
                }
            };
            match count_words(reader) {
                Ok(n) => println!("{}", n),
                Err(e) => {
                    eprintln!("error: cannot read {}: {}", path, e);
                    process::exit(1);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_args_no_args_is_usage_error() {
        assert!(parse_args(&[]).is_err());
    }

    #[test]
    fn parse_args_help_is_ok() {
        assert!(matches!(parse_args(&["--help".to_string()]), Ok(Cli::Help)));
        assert!(matches!(parse_args(&["-h".to_string()]), Ok(Cli::Help)));
    }

    #[test]
    fn parse_args_single_path_is_ok() {
        assert!(matches!(parse_args(&["file.txt".to_string()]), Ok(Cli::Run(p)) if p == "file.txt"));
        assert!(matches!(parse_args(&["-".to_string()]), Ok(Cli::Run(p)) if p == "-"));
    }

    #[test]
    fn parse_args_multiple_paths_is_usage_error() {
        assert!(parse_args(&["a.txt".to_string(), "b.txt".to_string()]).is_err());
    }

    #[test]
    fn counts_words_in_single_line() {
        assert_eq!(count_words("hello world\n".as_bytes()).unwrap(), 2);
    }

    #[test]
    fn counts_words_across_lines_and_spaces() {
        assert_eq!(
            count_words("one two\nthree\n\n  four   five\n".as_bytes()).unwrap(),
            5
        );
    }

    #[test]
    fn counts_words_with_tabs_and_newlines() {
        assert_eq!(count_words("a\tb\nc\nd\r\ne\rf\n".as_bytes()).unwrap(), 6);
    }

    #[test]
    fn empty_input_counts_zero() {
        assert_eq!(count_words("".as_bytes()).unwrap(), 0);
        assert_eq!(count_words("   \n\n\t\n".as_bytes()).unwrap(), 0);
    }

    #[test]
    fn invalid_utf8_is_an_error() {
        let bytes = [0x66, 0x80, 0x67]; // "f" + invalid UTF-8 marker + "g"
        assert!(count_words(&bytes[..]).is_err());
    }
}
