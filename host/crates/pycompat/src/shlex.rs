//! Python `shlex` semantics in POSIX mode: `split`, `join`, `quote` (CPython `Lib/shlex.py`).
//!
//! `split` turns model text into argv, so it is a security boundary: it follows the
//! `shlex.read_token` state machine character by character, with `whitespace_split = True`,
//! no punctuation characters and `commenters = ''` (or `'#'` with `comments=True`).
//! Errors carry Python's `ValueError` message.

const WHITESPACE: &str = " \t\r\n";
const QUOTES: &str = "'\"";
const ESCAPE: char = '\\';
const ESCAPED_QUOTES: &str = "\"";

#[derive(Clone, Copy, PartialEq)]
enum State {
    /// `' '`: between tokens.
    Space,
    /// `'a'`: inside a word.
    Word,
    /// Inside a quote; the char is the quote.
    Quote(char),
    /// After a backslash; the field is the state to return to (`escapedstate`).
    Escape(Escaped),
    /// `None`: past the end of the input.
    End,
}

#[derive(Clone, Copy, PartialEq)]
enum Escaped {
    Word,
    Quote(char),
}

struct Lexer<'a> {
    chars: std::str::Chars<'a>,
    state: State,
    commenters: &'static str,
}

impl Lexer<'_> {
    /// `instream.readline()`: consume up to and including the next `\n`.
    fn read_line(&mut self) {
        for c in self.chars.by_ref() {
            if c == '\n' {
                break;
            }
        }
    }

    /// `read_token` in POSIX mode; `Ok(None)` is the end of input (`self.eof`).
    fn read_token(&mut self) -> Result<Option<String>, String> {
        let mut quoted = false;
        let mut token = String::new();
        loop {
            let next = if self.state == State::End { None } else { self.chars.next() };
            match self.state {
                State::End => {
                    token.clear();
                    break;
                }
                State::Space => match next {
                    None => {
                        self.state = State::End;
                        break;
                    }
                    Some(c) if WHITESPACE.contains(c) => {
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some(c) if self.commenters.contains(c) => {
                        self.read_line();
                    }
                    Some(ESCAPE) => {
                        self.state = State::Escape(Escaped::Word);
                    }
                    Some(c) if QUOTES.contains(c) => {
                        self.state = State::Quote(c);
                    }
                    // wordchars, and every other character because whitespace_split is set
                    Some(c) => {
                        token = c.to_string();
                        self.state = State::Word;
                    }
                },
                State::Quote(q) => {
                    quoted = true;
                    match next {
                        None => return Err("No closing quotation".into()),
                        Some(c) if c == q => self.state = State::Word,
                        Some(ESCAPE) if ESCAPED_QUOTES.contains(q) => {
                            self.state = State::Escape(Escaped::Quote(q));
                        }
                        Some(c) => token.push(c),
                    }
                }
                State::Escape(back) => {
                    let Some(c) = next else {
                        return Err("No escaped character".into());
                    };
                    if let Escaped::Quote(q) = back {
                        if c != ESCAPE && c != q {
                            token.push(ESCAPE);
                        }
                    }
                    token.push(c);
                    self.state = match back {
                        Escaped::Word => State::Word,
                        Escaped::Quote(q) => State::Quote(q),
                    };
                }
                State::Word => match next {
                    None => {
                        self.state = State::End;
                        break;
                    }
                    Some(c) if WHITESPACE.contains(c) => {
                        self.state = State::Space;
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some(c) if self.commenters.contains(c) => {
                        self.read_line();
                        self.state = State::Space;
                        if !token.is_empty() || quoted {
                            break;
                        }
                    }
                    Some(c) if QUOTES.contains(c) => self.state = State::Quote(c),
                    Some(ESCAPE) => {
                        self.state = State::Escape(Escaped::Word);
                    }
                    Some(c) => token.push(c),
                },
            }
        }
        if !quoted && token.is_empty() {
            return Ok(None);
        }
        Ok(Some(token))
    }
}

/// `shlex.split(s, comments=comments, posix=True)`.
pub fn split(s: &str, comments: bool) -> Result<Vec<String>, String> {
    let mut lexer = Lexer {
        chars: s.chars(),
        state: State::Space,
        commenters: if comments { "#" } else { "" },
    };
    let mut out = Vec::new();
    while let Some(token) = lexer.read_token()? {
        out.push(token);
    }
    Ok(out)
}

fn is_safe(c: char) -> bool {
    c.is_ascii_alphanumeric() || "%+,-./:=@_".contains(c)
}

/// `shlex.quote(s)`.
pub fn quote(s: &str) -> String {
    if s.is_empty() {
        return "''".into();
    }
    if s.chars().all(is_safe) {
        return s.into();
    }
    format!("'{}'", s.replace('\'', "'\"'\"'"))
}

/// `shlex.join(split_command)`.
pub fn join<S: AsRef<str>>(args: &[S]) -> String {
    args.iter().map(|a| quote(a.as_ref())).collect::<Vec<_>>().join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sp(s: &str) -> Vec<String> {
        split(s, false).unwrap()
    }

    #[test]
    fn split_like_python() {
        assert_eq!(sp("python3 main.py 'a b' \"c\\\"d\""), ["python3", "main.py", "a b", "c\"d"]);
        assert_eq!(sp("''"), [""]);
        assert_eq!(sp("a''b \"\" x"), ["ab", "", "x"]);
        assert_eq!(sp("a\\ b \"x\\y\""), ["a b", "x\\y"]);
        assert_eq!(sp("a#b # c"), ["a#b", "#", "c"]);
        assert_eq!(split("a #b\nc", true).unwrap(), ["a", "c"]);
        assert_eq!(split("'unterminated", false).unwrap_err(), "No closing quotation");
        assert_eq!(split("x\\", false).unwrap_err(), "No escaped character");
        assert!(sp("  \t\n").is_empty());
    }

    #[test]
    fn quote_and_join_like_python() {
        assert_eq!(quote(""), "''");
        assert_eq!(quote("a-b/c.d"), "a-b/c.d");
        assert_eq!(quote("it's"), "'it'\"'\"'s'");
        assert_eq!(quote("è"), "'è'");
        assert_eq!(join(&["ls", "-l", "a b"]), "ls -l 'a b'");
    }
}
