//! Python `re` semantics on top of `fancy-regex`.
//!
//! The host's routing and intent decisions are written as Python regular expressions. Rust's
//! dialect differs in ways that change meaning silently (rust-migration README §2.2 item 5), so
//! every pattern is translated, not copied:
//! - `\w`, `\b`, `\B` use Python's word set (`str.isalnum()` plus `_`): letters and numbers, but
//!   not combining marks, which Rust's `\w` includes;
//! - `\s` adds U+001C..U+001F, which Python's `str.isspace()` counts as whitespace;
//! - `$` without MULTILINE also matches before a final `\n`; `\Z` is Rust's `\z`;
//! - `\uXXXX` and `\UXXXXXXXX` escapes become `\x{…}`;
//! - `re.ASCII` restricts `\w`, `\d`, `\s` and `\b` to ASCII.
//!
//! Offsets are byte offsets into the searched `&str`. Python code that turns an offset into a
//! length (`' ' * (m.end() - m.start())`) must count characters at the call site.

use fancy_regex::{Captures, Regex};

pub const I: u32 = 1;
pub const M: u32 = 2;
pub const S: u32 = 4;
pub const A: u32 = 8;

const WORD: &str = r"\p{L}\p{N}_";
const WORD_ASCII: &str = "A-Za-z0-9_";
const SPACE_EXTRA: &str = r"\x{1c}-\x{1f}";
const SPACE_ASCII: &str = r" \t\n\r\x{0b}\x{0c}";

#[derive(Debug)]
pub struct Re {
    pattern: String,
    search: Regex,
    anchored: Regex,
    full: Regex,
    names: Vec<Option<String>>,
}

#[derive(Debug, Clone)]
pub struct Match<'t> {
    text: &'t str,
    spans: Vec<Option<(usize, usize)>>,
    names: Vec<Option<String>>,
}

impl<'t> Match<'t> {
    fn from(text: &'t str, caps: &Captures<'t, str>, names: &[Option<String>]) -> Self {
        let spans = (0..caps.len()).map(|i| caps.get(i).map(|m| (m.start(), m.end()))).collect();
        Match { text, spans, names: names.to_vec() }
    }
    pub fn start(&self) -> usize {
        self.spans[0].unwrap().0
    }
    pub fn end(&self) -> usize {
        self.spans[0].unwrap().1
    }
    pub fn as_str(&self) -> &'t str {
        &self.text[self.start()..self.end()]
    }
    /// `m.group(i)`; `None` for a group that did not take part.
    pub fn group(&self, i: usize) -> Option<&'t str> {
        self.spans.get(i).copied().flatten().map(|(s, e)| &self.text[s..e])
    }
    pub fn span(&self, i: usize) -> Option<(usize, usize)> {
        self.spans.get(i).copied().flatten()
    }
    /// `m['name']`.
    pub fn name(&self, name: &str) -> Option<&'t str> {
        let index = self.names.iter().position(|n| n.as_deref() == Some(name))?;
        self.group(index)
    }
    pub fn groups_len(&self) -> usize {
        self.spans.len() - 1
    }
}

/// One `re.findall` item: the whole match, one group, or a tuple of groups (`None` → `""`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Found {
    One(String),
    Many(Vec<String>),
}

impl Found {
    pub fn one(&self) -> &str {
        match self {
            Found::One(s) => s,
            Found::Many(v) => &v[0],
        }
    }
}

fn flags_prefix(flags: u32) -> String {
    let mut out = String::new();
    if flags & (I | M | S) != 0 {
        out.push_str("(?");
        if flags & I != 0 {
            out.push('i');
        }
        if flags & M != 0 {
            out.push('m');
        }
        if flags & S != 0 {
            out.push('s');
        }
        out.push(')');
    }
    out
}

/// Global inline flags at the very start of a Python pattern, e.g. `(?m)` or `(?is)`.
fn leading_inline_flags(pattern: &str) -> u32 {
    let mut flags = 0;
    let mut rest = pattern;
    while let Some(stripped) = rest.strip_prefix("(?") {
        let end = match stripped.find(')') {
            Some(e) => e,
            None => break,
        };
        let body = &stripped[..end];
        if body.is_empty() || !body.chars().all(|c| "aiLmsux".contains(c)) {
            break;
        }
        for c in body.chars() {
            match c {
                'i' => flags |= I,
                'm' => flags |= M,
                's' => flags |= S,
                'a' => flags |= A,
                _ => {}
            }
        }
        rest = &stripped[end + 1..];
    }
    flags
}

/// Translate Python regex syntax into the `fancy-regex` dialect with Python's meaning.
pub fn translate(pattern: &str, flags: u32) -> String {
    let flags = flags | leading_inline_flags(pattern);
    let ascii = flags & A != 0;
    let word = if ascii { WORD_ASCII } else { WORD };
    let chars: Vec<char> = pattern.chars().collect();
    let mut out = String::with_capacity(pattern.len() * 2);
    let mut i = 0;
    let mut in_class = false;
    let mut class_start = false;
    // Drop a Python-only `a`/`L`/`u` flag from leading inline groups.
    while i < chars.len() {
        let c = chars[i];
        if in_class {
            if c == ']' && !class_start {
                in_class = false;
                out.push(']');
                i += 1;
                continue;
            }
            class_start = false;
            if c == '[' {
                // A literal `[` inside a Python class; Rust would read a nested class.
                out.push_str(r"\[");
                i += 1;
                continue;
            }
            if c == '&' || c == '~' || (c == '-' && chars.get(i + 1) == Some(&'-')) {
                // Rust class-set operators; literal in Python.
                out.push('\\');
                out.push(c);
                i += 1;
                continue;
            }
            if c == '\\' && i + 1 < chars.len() {
                let n = chars[i + 1];
                match n {
                    'w' => out.push_str(word),
                    'W' => {
                        out.push_str("[^");
                        out.push_str(word);
                        out.push(']');
                    }
                    's' => {
                        if ascii {
                            out.push_str(SPACE_ASCII)
                        } else {
                            out.push_str(r"\s");
                            out.push_str(SPACE_EXTRA);
                        }
                    }
                    'd' => out.push_str(if ascii { "0-9" } else { r"\d" }),
                    'u' | 'U' => {
                        let width = if n == 'u' { 4 } else { 8 };
                        let hex: String = chars[i + 2..i + 2 + width].iter().collect();
                        out.push_str(&format!(r"\x{{{hex}}}"));
                        i += 2 + width;
                        continue;
                    }
                    _ => push_escaped(&mut out, n),
                }
                i += 2;
                continue;
            }
            out.push(c);
            i += 1;
            continue;
        }
        match c {
            '[' => {
                in_class = true;
                out.push('[');
                i += 1;
                if chars.get(i) == Some(&'^') {
                    out.push('^');
                    i += 1;
                }
                class_start = true;
            }
            '$' => {
                if flags & M != 0 {
                    out.push('$');
                } else {
                    out.push_str(r"(?:(?=\n\z)|\z)");
                }
                i += 1;
            }
            '(' if chars.get(i + 1) == Some(&'?') => {
                // Python `(?P=name)` backreference → `\k<name>`; leading flag groups lose `a`, `L`, `u`.
                if chars.get(i + 2) == Some(&'P') && chars.get(i + 3) == Some(&'=') {
                    let close = chars[i..].iter().position(|&x| x == ')').unwrap() + i;
                    let name: String = chars[i + 4..close].iter().collect();
                    out.push_str(&format!(r"\k<{name}>"));
                    i = close + 1;
                    continue;
                }
                let close = chars[i..].iter().position(|&x| x == ')' || x == ':').map(|p| p + i);
                if let Some(close) = close {
                    let body: String = chars[i + 2..close].iter().collect();
                    if !body.is_empty() && body.chars().all(|x| "aiLmsux-".contains(x)) {
                        let kept: String = body.chars().filter(|x| !"aLu".contains(*x)).collect();
                        if kept.is_empty() || kept == "-" {
                            if chars[close] == ')' {
                                i = close + 1;
                            } else {
                                out.push_str("(?:");
                                i = close + 1;
                            }
                        } else {
                            out.push_str("(?");
                            out.push_str(&kept);
                            out.push(chars[close]);
                            i = close + 1;
                        }
                        continue;
                    }
                }
                out.push('(');
                i += 1;
            }
            '\\' if i + 1 < chars.len() => {
                let n = chars[i + 1];
                match n {
                    'w' => {
                        out.push('[');
                        out.push_str(word);
                        out.push(']');
                    }
                    'W' => {
                        out.push_str("[^");
                        out.push_str(word);
                        out.push(']');
                    }
                    'b' => out.push_str(&format!(
                        "(?:(?<=[{word}])(?![{word}])|(?<![{word}])(?=[{word}]))"
                    )),
                    'B' => out.push_str(&format!(
                        "(?:(?<=[{word}])(?=[{word}])|(?<![{word}])(?![{word}]))"
                    )),
                    's' => {
                        if ascii {
                            out.push_str(&format!("[{SPACE_ASCII}]"));
                        } else {
                            out.push_str(&format!(r"[\s{SPACE_EXTRA}]"));
                        }
                    }
                    'S' => {
                        if ascii {
                            out.push_str(&format!("[^{SPACE_ASCII}]"));
                        } else {
                            out.push_str(&format!(r"[^\s{SPACE_EXTRA}]"));
                        }
                    }
                    'd' => out.push_str(if ascii { "[0-9]" } else { r"\d" }),
                    'D' => out.push_str(if ascii { "[^0-9]" } else { r"\D" }),
                    'Z' => out.push_str(r"\z"),
                    'u' | 'U' => {
                        let width = if n == 'u' { 4 } else { 8 };
                        let hex: String = chars[i + 2..i + 2 + width].iter().collect();
                        out.push_str(&format!(r"\x{{{hex}}}"));
                        i += 2 + width;
                        continue;
                    }
                    _ => push_escaped(&mut out, n),
                }
                i += 2;
            }
            _ => {
                out.push(c);
                i += 1;
            }
        }
    }
    flags_prefix(flags & !(M | S) | (flags & (M | S))) + &out
}

impl Re {
    pub fn new(pattern: &str, flags: u32) -> Result<Re, fancy_regex::Error> {
        let body = translate(pattern, flags);
        let search = Regex::new(&body)?;
        // Inline flags must stay at the front: wrap only the part after them.
        let (prefix, rest) = split_flags(&body);
        let anchored = Regex::new(&format!(r"{prefix}\A(?:{rest})"))?;
        let full = Regex::new(&format!(r"{prefix}\A(?:{rest})\z"))?;
        let names = search.capture_names().map(|n| n.map(str::to_string)).collect();
        Ok(Re { pattern: pattern.to_string(), search, anchored, full, names })
    }

    /// Like `re.compile`: the host's patterns are literals, so an invalid one is a bug.
    pub fn compile(pattern: &str, flags: u32) -> Re {
        Re::new(pattern, flags).unwrap_or_else(|e| panic!("invalid pattern {pattern:?}: {e}"))
    }

    pub fn pattern(&self) -> &str {
        &self.pattern
    }

    pub fn search<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        self.search_from(text, 0)
    }

    pub fn search_from<'t>(&self, text: &'t str, pos: usize) -> Option<Match<'t>> {
        let caps = self.search.captures_from_pos(text, pos).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_search(&self, text: &str) -> bool {
        self.search(text).is_some()
    }

    /// `re.match`: anchored at the start.
    pub fn match_<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        let caps = self.anchored.captures(text).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_match(&self, text: &str) -> bool {
        self.match_(text).is_some()
    }

    pub fn fullmatch<'t>(&self, text: &'t str) -> Option<Match<'t>> {
        let caps = self.full.captures(text).expect("regex backtrack limit")?;
        Some(Match::from(text, &caps, &self.names))
    }

    pub fn is_fullmatch(&self, text: &str) -> bool {
        self.fullmatch(text).is_some()
    }

    /// `finditer` with Python 3.7+ empty-match rules: an empty match may follow a non-empty
    /// one at the same position, but two matches never start at the same empty position.
    pub fn finditer<'t>(&self, text: &'t str) -> Vec<Match<'t>> {
        let mut out = Vec::new();
        let mut pos = 0;
        let mut must_advance = false;
        while pos <= text.len() {
            let found = match self.search_from(text, pos) {
                Some(m) => m,
                None => break,
            };
            let found = if must_advance && found.start() == pos && found.end() == pos {
                // Retry one character later.
                match next_char(text, pos) {
                    Some(next) => match self.search_from(text, next) {
                        Some(m) => m,
                        None => break,
                    },
                    None => break,
                }
            } else {
                found
            };
            must_advance = found.start() == found.end();
            pos = found.end();
            out.push(found);
        }
        out
    }

    pub fn findall(&self, text: &str) -> Vec<Found> {
        self.finditer(text)
            .into_iter()
            .map(|m| match m.groups_len() {
                0 => Found::One(m.as_str().to_string()),
                1 => Found::One(m.group(1).unwrap_or("").to_string()),
                n => Found::Many((1..=n).map(|i| m.group(i).unwrap_or("").to_string()).collect()),
            })
            .collect()
    }

    /// `re.sub` with a Python replacement template (`\1`, `\g<name>`, `\n`…).
    pub fn sub(&self, repl: &str, text: &str, count: usize) -> String {
        let template = parse_template(repl, &self.names);
        self.sub_fn(text, count, |m| expand(&template, m))
    }

    pub fn sub_fn<F: FnMut(&Match) -> String>(&self, text: &str, count: usize, mut f: F) -> String {
        let mut out = String::with_capacity(text.len());
        let mut last = 0;
        for (n, m) in self.finditer(text).into_iter().enumerate() {
            if count != 0 && n >= count {
                break;
            }
            out.push_str(&text[last..m.start()]);
            out.push_str(&f(&m));
            last = m.end();
        }
        out.push_str(&text[last..]);
        out
    }

    /// `re.split`: groups are included in the result (`None` for a group that did not match).
    pub fn split(&self, text: &str, maxsplit: usize) -> Vec<Option<String>> {
        let mut out = Vec::new();
        let mut last = 0;
        for (n, m) in self.finditer(text).into_iter().enumerate() {
            if maxsplit != 0 && n >= maxsplit {
                break;
            }
            out.push(Some(text[last..m.start()].to_string()));
            for g in 1..=m.groups_len() {
                out.push(m.group(g).map(str::to_string));
            }
            last = m.end();
        }
        out.push(Some(text[last..].to_string()));
        out
    }

    /// `re.split` for patterns without groups.
    pub fn split_str(&self, text: &str, maxsplit: usize) -> Vec<String> {
        self.split(text, maxsplit).into_iter().map(|s| s.unwrap_or_default()).collect()
    }
}

/// An escape Python accepts: Rust accepts escapes of its own metacharacters only, so any other
/// escaped punctuation (`\'`, `\/`, `\ `) becomes a hex escape with the same meaning.
fn push_escaped(out: &mut String, n: char) {
    if n.is_ascii_alphanumeric() || r".+*?()|[]{}^$#&-~\".contains(n) {
        out.push('\\');
        out.push(n);
    } else {
        out.push_str(&format!(r"\x{{{:x}}}", n as u32));
    }
}

fn split_flags(body: &str) -> (&str, &str) {
    if body.starts_with("(?") {
        if let Some(end) = body.find(')') {
            let inner = &body[2..end];
            if !inner.is_empty() && inner.chars().all(|c| "ims".contains(c)) {
                return (&body[..=end], &body[end + 1..]);
            }
        }
    }
    ("", body)
}

fn next_char(text: &str, pos: usize) -> Option<usize> {
    text[pos..].chars().next().map(|c| pos + c.len_utf8())
}

enum Piece {
    Lit(String),
    Group(usize),
}

fn parse_template(repl: &str, names: &[Option<String>]) -> Vec<Piece> {
    let mut out = Vec::new();
    let mut lit = String::new();
    let chars: Vec<char> = repl.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c != '\\' || i + 1 == chars.len() {
            lit.push(c);
            i += 1;
            continue;
        }
        let n = chars[i + 1];
        let mut group = None;
        match n {
            'n' => lit.push('\n'),
            't' => lit.push('\t'),
            'r' => lit.push('\r'),
            'f' => lit.push('\x0c'),
            'v' => lit.push('\x0b'),
            'a' => lit.push('\x07'),
            'b' => lit.push('\x08'),
            '\\' => lit.push('\\'),
            'g' if chars.get(i + 2) == Some(&'<') => {
                let close = chars[i..].iter().position(|&x| x == '>').unwrap() + i;
                let name: String = chars[i + 3..close].iter().collect();
                let index = name.parse::<usize>().ok().unwrap_or_else(|| {
                    names.iter().position(|x| x.as_deref() == Some(name.as_str())).expect("unknown group")
                });
                group = Some(index);
                i = close + 1 - 2;
            }
            d if d.is_ascii_digit() => {
                let mut digits = d.to_string();
                if let Some(d2) = chars.get(i + 2).filter(|x| x.is_ascii_digit()) {
                    digits.push(*d2);
                    i += 1;
                }
                group = Some(digits.parse().unwrap());
            }
            other => {
                // Python keeps unknown ASCII-letter escapes as errors; others literally.
                lit.push('\\');
                lit.push(other);
            }
        }
        if let Some(g) = group {
            if !lit.is_empty() {
                out.push(Piece::Lit(std::mem::take(&mut lit)));
            }
            out.push(Piece::Group(g));
        }
        i += 2;
    }
    if !lit.is_empty() {
        out.push(Piece::Lit(lit));
    }
    out
}

fn expand(template: &[Piece], m: &Match) -> String {
    let mut out = String::new();
    for piece in template {
        match piece {
            Piece::Lit(s) => out.push_str(s),
            Piece::Group(g) => out.push_str(m.group(*g).unwrap_or("")),
        }
    }
    out
}

/// `re.escape` (Python 3.7+: only special characters are escaped).
pub fn escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.chars() {
        if "()[]{}?*+-|^$\\.&~# \t\n\r\x0b\x0c".contains(c) {
            out.push('\\');
        }
        out.push(c);
    }
    out
}

/// A lazily compiled module-level pattern, like a Python `re.compile` at import time.
#[macro_export]
macro_rules! pyre {
    ($pattern:expr) => {
        $crate::pyre!($pattern, 0)
    };
    ($pattern:expr, $flags:expr) => {{
        static RE: ::std::sync::LazyLock<$crate::re::Re> =
            ::std::sync::LazyLock::new(|| $crate::re::Re::compile($pattern, $flags));
        &*RE
    }};
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn word_excludes_combining_marks_like_python() {
        let re = Re::compile(r"^\w+$", 0);
        assert!(re.is_search("perché"));
        assert!(!re.is_search("e\u{301}"));
        assert!(re.is_search("x²"));
    }

    #[test]
    fn dollar_matches_before_final_newline() {
        assert!(Re::compile("abc$", 0).is_search("abc\n"));
        assert!(!Re::compile("abc$", 0).is_search("abc\n\n"));
        assert!(!Re::compile(r"abc\Z", 0).is_search("abc\n"));
    }

    #[test]
    fn match_and_fullmatch_are_anchored() {
        let re = Re::compile("a|ab", 0);
        assert!(re.match_("abc").is_some());
        assert!(re.fullmatch("ab").is_some());
        assert!(re.fullmatch("abc").is_none());
        assert!(Re::compile("b", 0).match_("ab").is_none());
    }

    #[test]
    fn sub_follows_python_empty_match_rules() {
        assert_eq!(Re::compile("x*", 0).sub("-", "abxd", 0), "-a-b--d-");
        assert_eq!(Re::compile(r"(\w)(\d)", 0).sub(r"\2\1", "a1 b2", 0), "1a 2b");
    }

    #[test]
    fn split_and_findall() {
        assert_eq!(Re::compile(r"[.!?;]", 0).split_str("a. b! c", 0), vec!["a", " b", " c"]);
        assert_eq!(Re::compile(r"(\d)(x)?", 0).findall("1x2"),
                   vec![Found::Many(vec!["1".into(), "x".into()]), Found::Many(vec!["2".into(), "".into()])]);
    }

    #[test]
    fn named_groups_and_flags() {
        let re = Re::compile(r"(?P<path>[a-z]+)\.rs", I);
        assert_eq!(re.search("see MAIN.RS now").unwrap().name("path"), Some("MAIN"));
        assert!(Re::compile(r"(?m)^\s*>.*$", 0).is_search("a\n> quoted\nb"));
        assert!(Re::compile(r"progetto-[a-f0-9]{12}\Z", A).is_fullmatch("progetto-0123456789ab"));
        assert!(Re::compile(r"’", 0).is_search("l’uso"));
    }
}
