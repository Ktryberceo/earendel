//! Python `csv` semantics: `reader` (the `_csv.c` state machine), `writer`, and `Sniffer`
//! (`sniff`, `has_header`), ported from the installed CPython 3.15 (`Lib/csv.py`, `Modules/_csv.c`).
//!
//! The reader is fed the lines `io.StringIO(text)` yields (split after each `\n` only), like
//! `csv.reader(io.StringIO(text))` in the host. A bare `\r` therefore ends a record in the middle of
//! a line and the next character raises Python's "new-line character seen in unquoted field"
//! error, which `newline=""` would avoid; callers that catch `csv.Error` see `Err(CsvError)`.

use crate::re::Re;
use crate::text;

/// `csv.field_size_limit()` default.
pub const FIELD_LIMIT: usize = 131072;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Quoting {
    Minimal,
    All,
    NonNumeric,
    None,
}

/// The attributes of a `csv.Dialect` the reader and writer use.
#[derive(Clone, Debug, PartialEq)]
pub struct Dialect {
    pub delimiter: char,
    pub quotechar: Option<char>,
    pub escapechar: Option<char>,
    pub doublequote: bool,
    pub skipinitialspace: bool,
    pub strict: bool,
    pub quoting: Quoting,
    pub lineterminator: String,
}

impl Default for Dialect {
    /// `csv.excel`.
    fn default() -> Self {
        Dialect {
            delimiter: ',',
            quotechar: Some('"'),
            escapechar: None,
            doublequote: true,
            skipinitialspace: false,
            strict: false,
            quoting: Quoting::Minimal,
            lineterminator: "\r\n".into(),
        }
    }
}

/// Which Python exception a csv operation raised, with its message.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum CsvError {
    /// `csv.Error`.
    Error(String),
    /// `ValueError` (bad dialect).
    Value(String),
    /// `StopIteration` (no first row in `has_header`).
    StopIteration,
}

impl std::fmt::Display for CsvError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            CsvError::Error(m) => write!(f, "Error: {m}"),
            CsvError::Value(m) => write!(f, "ValueError: {m}"),
            CsvError::StopIteration => write!(f, "StopIteration"),
        }
    }
}

impl Dialect {
    pub fn with_delimiter(delimiter: char) -> Self {
        Dialect { delimiter, ..Dialect::default() }
    }

    /// `_csv.c` dialect validation (3.13+): `dialect_check_char` / `dialect_check_chars`.
    pub fn validate(&self) -> Result<(), CsvError> {
        let check = |name: &str, c: Option<char>, allowspace: bool| -> Result<(), CsvError> {
            let Some(c) = c else { return Ok(()) };
            if c == '\r' || c == '\n' || (c == ' ' && !allowspace) {
                return Err(CsvError::Value(format!("bad {name} value")));
            }
            if self.lineterminator.contains(c) {
                return Err(CsvError::Value(format!("bad {name} or lineterminator value")));
            }
            Ok(())
        };
        let pair = |n1: &str, n2: &str, c1: Option<char>, c2: Option<char>| -> Result<(), CsvError> {
            if c1.is_some() && c1 == c2 {
                return Err(CsvError::Value(format!("bad {n1} or {n2} value")));
            }
            Ok(())
        };
        let quotechar = if self.quoting == Quoting::None { None } else { self.quotechar };
        check("delimiter", Some(self.delimiter), true)?;
        check("escapechar", self.escapechar, !self.skipinitialspace)?;
        check("quotechar", quotechar, !self.skipinitialspace)?;
        pair("delimiter", "escapechar", Some(self.delimiter), self.escapechar)?;
        pair("delimiter", "quotechar", Some(self.delimiter), quotechar)?;
        pair("escapechar", "quotechar", self.escapechar, quotechar)?;
        Ok(())
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum State {
    StartRecord,
    StartField,
    EscapedChar,
    InField,
    InQuotedField,
    EscapeInQuotedField,
    QuoteInQuotedField,
    EatCrnl,
    AfterEscapedCrnl,
}

/// `_csv.reader` over a list of lines (each as `io.StringIO` yields it).
pub struct Reader<'t> {
    dialect: Dialect,
    lines: std::vec::IntoIter<&'t str>,
    state: State,
    fields: Vec<String>,
    field: String,
    field_len: usize,
    failed: bool,
}

/// The lines of `io.StringIO(text)`: split after every `\n`, endings kept.
pub fn stringio_lines(text: &str) -> Vec<&str> {
    text.split_inclusive('\n').collect()
}

/// Input char or the end-of-line marker `_csv.c` feeds after each line.
#[derive(Clone, Copy, PartialEq)]
enum In {
    C(char),
    Eol,
}

impl<'t> Reader<'t> {
    /// `csv.reader(io.StringIO(text), dialect)`; the dialect is validated first, like Python.
    pub fn new(text: &'t str, dialect: &Dialect) -> Result<Self, CsvError> {
        dialect.validate()?;
        Ok(Reader {
            dialect: dialect.clone(),
            lines: stringio_lines(text).into_iter(),
            state: State::StartRecord,
            fields: Vec::new(),
            field: String::new(),
            field_len: 0,
            failed: false,
        })
    }

    fn save_field(&mut self) {
        self.fields.push(std::mem::take(&mut self.field));
        self.field_len = 0;
    }

    fn add_char(&mut self, c: char) -> Result<(), CsvError> {
        if self.field_len >= FIELD_LIMIT {
            return Err(CsvError::Error(format!("field larger than field limit ({FIELD_LIMIT})")));
        }
        self.field.push(c);
        self.field_len += 1;
        Ok(())
    }

    fn is_quote(&self, c: In) -> bool {
        matches!(c, In::C(c) if Some(c) == self.dialect.quotechar && self.dialect.quoting != Quoting::None)
    }

    fn is_escape(&self, c: In) -> bool {
        matches!(c, In::C(c) if Some(c) == self.dialect.escapechar)
    }

    fn is_delim(&self, c: In) -> bool {
        c == In::C(self.dialect.delimiter)
    }

    /// `parse_process_char`.
    fn process(&mut self, c: In) -> Result<(), CsvError> {
        let crlf = matches!(c, In::C('\n') | In::C('\r'));
        let ch = |c: In| match c {
            In::C(c) => c,
            In::Eol => '\n',
        };
        match self.state {
            State::StartRecord | State::StartField => {
                if self.state == State::StartRecord {
                    if c == In::Eol {
                        return Ok(());
                    } else if crlf {
                        self.state = State::EatCrnl;
                        return Ok(());
                    }
                    self.state = State::StartField;
                }
                if crlf || c == In::Eol {
                    self.save_field();
                    self.state = if c == In::Eol { State::StartRecord } else { State::EatCrnl };
                } else if self.is_quote(c) {
                    self.state = State::InQuotedField;
                } else if self.is_escape(c) {
                    self.state = State::EscapedChar;
                } else if c == In::C(' ') && self.dialect.skipinitialspace {
                } else if self.is_delim(c) {
                    self.save_field();
                } else {
                    self.add_char(ch(c))?;
                    self.state = State::InField;
                }
            }
            State::EscapedChar => {
                if crlf {
                    self.add_char(ch(c))?;
                    self.state = State::AfterEscapedCrnl;
                    return Ok(());
                }
                self.add_char(ch(c))?;
                self.state = State::InField;
            }
            State::AfterEscapedCrnl | State::InField => {
                if self.state == State::AfterEscapedCrnl && c == In::Eol {
                    return Ok(());
                }
                if crlf || c == In::Eol {
                    self.save_field();
                    self.state = if c == In::Eol { State::StartRecord } else { State::EatCrnl };
                } else if self.is_escape(c) {
                    self.state = State::EscapedChar;
                } else if self.is_delim(c) {
                    self.save_field();
                    self.state = State::StartField;
                } else {
                    self.add_char(ch(c))?;
                    self.state = State::InField;
                }
            }
            State::InQuotedField => {
                if c == In::Eol {
                } else if self.is_escape(c) {
                    self.state = State::EscapeInQuotedField;
                } else if self.is_quote(c) {
                    self.state = if self.dialect.doublequote { State::QuoteInQuotedField } else { State::InField };
                } else {
                    self.add_char(ch(c))?;
                }
            }
            State::EscapeInQuotedField => {
                self.add_char(ch(c))?;
                self.state = State::InQuotedField;
            }
            State::QuoteInQuotedField => {
                if self.is_quote(c) {
                    self.add_char(ch(c))?;
                    self.state = State::InQuotedField;
                } else if self.is_delim(c) {
                    self.save_field();
                    self.state = State::StartField;
                } else if crlf || c == In::Eol {
                    self.save_field();
                    self.state = if c == In::Eol { State::StartRecord } else { State::EatCrnl };
                } else if !self.dialect.strict {
                    self.add_char(ch(c))?;
                    self.state = State::InField;
                } else {
                    return Err(CsvError::Error(format!(
                        "'{}' expected after '{}'",
                        self.dialect.delimiter,
                        self.dialect.quotechar.unwrap_or('"')
                    )));
                }
            }
            State::EatCrnl => {
                if crlf {
                } else if c == In::Eol {
                    self.state = State::StartRecord;
                } else {
                    return Err(CsvError::Error(
                        "new-line character seen in unquoted field - do you need to open the file with newline=''?"
                            .into(),
                    ));
                }
            }
        }
        Ok(())
    }

    /// `Reader_iternext`.
    fn next_row(&mut self) -> Option<Result<Vec<String>, CsvError>> {
        // parse_reset
        self.fields.clear();
        self.field.clear();
        self.field_len = 0;
        self.state = State::StartRecord;
        loop {
            let Some(line) = self.lines.next() else {
                if self.field_len != 0 || self.state == State::InQuotedField {
                    if self.dialect.strict {
                        return Some(Err(CsvError::Error("unexpected end of data".into())));
                    }
                    self.save_field();
                    break;
                }
                return None;
            };
            for c in line.chars() {
                if let Err(e) = self.process(In::C(c)) {
                    return Some(Err(e));
                }
            }
            if let Err(e) = self.process(In::Eol) {
                return Some(Err(e));
            }
            if self.state == State::StartRecord {
                break;
            }
        }
        Some(Ok(std::mem::take(&mut self.fields)))
    }
}

impl Iterator for Reader<'_> {
    type Item = Result<Vec<String>, CsvError>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.failed {
            // Python's reader keeps going after an error; the host never resumes one.
            return None;
        }
        let row = self.next_row();
        if matches!(row, Some(Err(_))) {
            self.failed = true;
        }
        row
    }
}

/// `list(csv.reader(io.StringIO(text), dialect))`.
pub fn read_all(text: &str, dialect: &Dialect) -> Result<Vec<Vec<String>>, CsvError> {
    Reader::new(text, dialect)?.collect()
}

/// `join_append_data` for one field: its text as written, without the delimiter.
fn encode_field(field: &str, mut quoted: bool, d: &Dialect) -> Result<String, CsvError> {
    let mut body = String::new();
    for c in field.chars() {
        if c == d.delimiter
            || Some(c) == d.escapechar
            || Some(c) == d.quotechar
            || c == '\n'
            || c == '\r'
            || d.lineterminator.contains(c)
        {
            let mut want_escape = false;
            if d.quoting == Quoting::None {
                want_escape = true;
            } else {
                if Some(c) == d.quotechar {
                    if d.doublequote {
                        body.push(c);
                    } else {
                        want_escape = true;
                    }
                } else if Some(c) == d.escapechar {
                    want_escape = true;
                }
                if !want_escape {
                    quoted = true;
                }
            }
            if want_escape {
                let Some(e) = d.escapechar else {
                    return Err(CsvError::Error("need to escape, but no escapechar set".into()));
                };
                body.push(e);
            }
        }
        body.push(c);
    }
    if quoted {
        let q = d.quotechar.unwrap_or('"');
        return Ok(format!("{q}{body}{q}"));
    }
    Ok(body)
}

/// `csv.writer(out, dialect).writerow(row)` appended to `out` (string fields only).
pub fn write_row<S: AsRef<str>>(out: &mut String, row: &[S], d: &Dialect) -> Result<(), CsvError> {
    let quoted = matches!(d.quoting, Quoting::All | Quoting::NonNumeric);
    let fields = row.iter().map(|f| encode_field(f.as_ref(), quoted, d)).collect::<Result<Vec<_>, _>>()?;
    let mut rec = fields.join(&d.delimiter.to_string());
    if !row.is_empty() && rec.is_empty() {
        // a single empty field: written as a quoted empty string
        if d.quoting == Quoting::None {
            return Err(CsvError::Error("single empty field record must be quoted".into()));
        }
        rec = encode_field("", true, d)?;
    }
    out.push_str(&rec);
    out.push_str(&d.lineterminator);
    Ok(())
}

/// `csv.writer(out, dialect).writerows(rows)`; returns `out.getvalue()`.
pub fn write_rows<S: AsRef<str>>(rows: &[Vec<S>], d: &Dialect) -> Result<String, CsvError> {
    let mut out = String::new();
    for row in rows {
        write_row(&mut out, row, d)?;
    }
    Ok(out)
}

// complex() ------------------------------------------------------------------

/// `_PyOS_ascii_strtod` prefix: the end of the longest float at `s[i..]`, or `None`.
fn strtod_end(s: &[u8], i: usize) -> Option<usize> {
    let mut p = i;
    if p < s.len() && (s[p] == b'+' || s[p] == b'-') {
        p += 1;
    }
    let rest = &s[p..];
    let lower: Vec<u8> = rest.iter().take(8).map(|b| b.to_ascii_lowercase()).collect();
    if lower.starts_with(b"infinity") {
        return Some(p + 8);
    }
    if lower.starts_with(b"inf") || lower.starts_with(b"nan") {
        return Some(p + 3);
    }
    if rest.len() >= 2 && rest[0] == b'0' && (rest[1] == b'x' || rest[1] == b'X') {
        return None;
    }
    let mut digits = 0;
    while p < s.len() && s[p].is_ascii_digit() {
        p += 1;
        digits += 1;
    }
    if p < s.len() && s[p] == b'.' {
        p += 1;
        while p < s.len() && s[p].is_ascii_digit() {
            p += 1;
            digits += 1;
        }
    }
    if digits == 0 {
        return None;
    }
    if p < s.len() && (s[p] == b'e' || s[p] == b'E') {
        let mut q = p + 1;
        if q < s.len() && (s[q] == b'+' || s[q] == b'-') {
            q += 1;
        }
        if q < s.len() && s[q].is_ascii_digit() {
            while q < s.len() && s[q].is_ascii_digit() {
                q += 1;
            }
            p = q;
        }
    }
    Some(p)
}

fn py_isspace(b: u8) -> bool {
    matches!(b, b' ' | b'\t' | b'\n' | b'\x0b' | b'\x0c' | b'\r')
}

/// `complex_from_string_inner`: does the ASCII string parse?
fn complex_inner(s: &[u8]) -> bool {
    let mut p = 0;
    while p < s.len() && py_isspace(s[p]) {
        p += 1;
    }
    let mut bracket = false;
    if p < s.len() && s[p] == b'(' {
        bracket = true;
        p += 1;
        while p < s.len() && py_isspace(s[p]) {
            p += 1;
        }
    }
    let at = |p: usize| s.get(p).copied().unwrap_or(0);
    if let Some(end) = strtod_end(s, p) {
        p = end;
        if at(p) == b'+' || at(p) == b'-' {
            p = strtod_end(s, p).unwrap_or(p + 1);
            if !(at(p) == b'j' || at(p) == b'J') {
                return false;
            }
            p += 1;
        } else if at(p) == b'j' || at(p) == b'J' {
            p += 1;
        }
    } else {
        if at(p) == b'+' || at(p) == b'-' {
            p += 1;
        }
        if !(at(p) == b'j' || at(p) == b'J') {
            return false;
        }
        p += 1;
    }
    while p < s.len() && py_isspace(s[p]) {
        p += 1;
    }
    if bracket {
        if at(p) != b')' {
            return false;
        }
        p += 1;
        while p < s.len() && py_isspace(s[p]) {
            p += 1;
        }
    }
    p == s.len()
}

/// `complex(text)` succeeds (no `ValueError`).
pub fn is_complex(text: &str) -> bool {
    // _PyUnicode_TransformDecimalAndSpaceToASCII
    let ascii: Vec<u8> = text
        .chars()
        .map(|c| {
            if c.is_ascii() {
                c as u8
            } else if text::is_space(c) {
                b' '
            } else if let Some(d) = crate::decimal::digit_value(c) {
                b'0' + d as u8
            } else {
                b'?'
            }
        })
        .collect();
    if !ascii.contains(&b'_') {
        return complex_inner(&ascii);
    }
    // _Py_string_to_number_with_underscores
    let mut dup = Vec::with_capacity(ascii.len());
    let mut prev = 0u8;
    for &b in &ascii {
        if b == b'_' {
            if !prev.is_ascii_digit() {
                return false;
            }
        } else {
            dup.push(b);
            if prev == b'_' && !b.is_ascii_digit() {
                return false;
            }
        }
        prev = b;
    }
    if prev == b'_' {
        return false;
    }
    complex_inner(&dup)
}

// Sniffer --------------------------------------------------------------------

/// The result of `Sniffer().sniff(sample)`: a dialect class with these attributes.
#[derive(Clone, Debug, PartialEq)]
pub struct Sniffed {
    pub delimiter: char,
    pub quotechar: char,
    pub doublequote: bool,
    pub skipinitialspace: bool,
}

impl Sniffed {
    pub fn dialect(&self) -> Dialect {
        Dialect {
            delimiter: self.delimiter,
            quotechar: Some(self.quotechar),
            doublequote: self.doublequote,
            skipinitialspace: self.skipinitialspace,
            ..Dialect::default()
        }
    }
}

const PREFERRED: [char; 5] = [',', '\t', ';', ' ', ':'];

/// `Sniffer._guess_quote_and_delimiter` → (quotechar, doublequote, delimiter, skipinitialspace).
fn guess_quote_and_delimiter(data: &str, delimiters: Option<&str>) -> (Option<char>, bool, Option<char>, bool) {
    const BODY: &str = r#"(?:(?P=quote){2}|(?!(?P=quote)).)*+"#;
    let patterns = [
        r#"(?P<delim>[^\w\n"'])(?P<space> ?)(?P<quote>["'])%s(?P=quote)(?P=delim)"#,
        r#"(?:^|\n)(?P<quote>["'])%s(?P=quote)(?P<delim>[^\w\n"'])(?P<space> ?)"#,
        r#"(?P<delim>[^\w\n"'])(?P<space> ?)(?P<quote>["'])%s(?P=quote)(?:$|\n)"#,
        r#"(?:^|\n)(?P<quote>["'])%s(?P=quote)(?:$|\n)"#,
    ];
    // (quote, delim, space) per match
    let mut matches: Vec<(Option<String>, Option<String>, Option<String>)> = Vec::new();
    for pattern in patterns {
        let regexp = Re::compile(&pattern.replace("%s", BODY), crate::re::S | crate::re::M);
        for m in regexp.finditer(data) {
            let get = |name: &str| m.name(name).map(str::to_string);
            let has = |name: &str| pattern.contains(&format!("?P<{name}>"));
            matches.push((
                get("quote").or(Some(String::new())),
                if has("delim") { Some(get("delim").unwrap_or_default()) } else { None },
                if has("space") { Some(get("space").unwrap_or_default()) } else { None },
            ));
        }
        if !matches.is_empty() {
            break;
        }
    }
    if matches.is_empty() {
        return (None, false, None, false);
    }
    let mut quotes: Vec<(String, usize)> = Vec::new();
    let mut delims: Vec<(String, usize)> = Vec::new();
    let mut spaces = 0;
    let bump = |table: &mut Vec<(String, usize)>, key: &str| {
        if let Some(entry) = table.iter_mut().find(|(k, _)| k == key) {
            entry.1 += 1;
        } else {
            table.push((key.to_string(), 1));
        }
    };
    for (quote, delim, space) in &matches {
        if let Some(q) = quote.as_deref().filter(|q| !q.is_empty()) {
            bump(&mut quotes, q);
        }
        let Some(delim) = delim else { continue };
        if !delim.is_empty() && delimiters.is_none_or(|ds| ds.contains(delim.as_str())) {
            bump(&mut delims, delim);
        }
        let Some(space) = space else { continue };
        if !space.is_empty() {
            spaces += 1;
        }
    }
    // max(d, key=d.get): the first key with the largest count
    let first_max = |table: &[(String, usize)]| -> (String, usize) {
        let mut best = table[0].clone();
        for entry in table {
            if entry.1 > best.1 {
                best = entry.clone();
            }
        }
        best
    };
    let quotechar = first_max(&quotes).0;
    let (mut delim, skipinitialspace) = if delims.is_empty() {
        (String::new(), false)
    } else {
        let (d, count) = first_max(&delims);
        (d, count == spaces)
    };
    if delim == "\n" {
        delim.clear();
    }
    let mut doublequote = false;
    if !delim.is_empty() {
        let pattern = format!(
            r"(?:(?<={delim})|^){space}{quote}((?:{quote}{quote}|[^{quote}]++)*+){quote}(?:{delim}|$)",
            delim = crate::re::escape(&delim),
            quote = quotechar,
            space = if delim != " " { " *+" } else { "" },
        );
        let dq = Re::compile(&pattern, crate::re::M);
        let dquote = quotechar.repeat(2);
        doublequote = dq.finditer(data).iter().any(|m| m.group(1).unwrap_or("").contains(&dquote));
    }
    (quotechar.chars().next(), doublequote, delim.chars().next(), skipinitialspace)
}

/// `str.count(sub)` (non-overlapping).
fn count(haystack: &str, needle: &str) -> usize {
    haystack.matches(needle).count()
}

/// `Sniffer._guess_delimiter` → (delimiter, skipinitialspace).
fn guess_delimiter(data: &str, delimiters: Option<&str>) -> (Option<char>, bool) {
    let data: Vec<&str> = data.split('\n').filter(|l| !l.is_empty()).collect();
    let chunk_length = data.len().min(10);
    let mut iteration = 0usize;
    let mut num_lines = 0i64;
    // char -> [(count, lines)] in insertion order
    let mut char_frequency: Vec<(char, Vec<(i64, i64)>)> = Vec::new();
    let mut modes: Vec<(char, (i64, i64))> = Vec::new();
    let mut delims: Vec<(char, (i64, i64))> = Vec::new();
    let (mut start, mut end) = (0usize, chunk_length);
    let skip = |line: &str, d: char| count(line, &d.to_string()) == count(line, &format!("{d} "));
    while start < data.len() {
        iteration += 1;
        for line in &data[start.min(data.len())..end.min(data.len())] {
            num_lines += 1;
            let mut counter: Vec<(char, i64)> = Vec::new();
            for c in line.chars() {
                if let Some(e) = counter.iter_mut().find(|(k, _)| *k == c) {
                    e.1 += 1;
                } else {
                    counter.push((c, 1));
                }
            }
            for (c, n) in counter {
                if !c.is_ascii() {
                    continue;
                }
                let idx = match char_frequency.iter().position(|(k, _)| *k == c) {
                    Some(i) => i,
                    None => {
                        char_frequency.push((c, Vec::new()));
                        char_frequency.len() - 1
                    }
                };
                let counts = &mut char_frequency[idx].1;
                if let Some(e) = counts.iter_mut().find(|(k, _)| *k == n) {
                    e.1 += 1;
                } else {
                    counts.push((n, 1));
                }
            }
        }
        for (c, counts) in &char_frequency {
            let mut items = counts.clone();
            let missed = num_lines - counts.iter().map(|x| x.1).sum::<i64>();
            if missed != 0 {
                items.push((0, missed));
            }
            if items.len() == 1 && items[0].0 == 0 {
                continue;
            }
            let mode = if items.len() > 1 {
                let mut best = items[0];
                for &it in &items {
                    if it.1 > best.1 {
                        best = it;
                    }
                }
                let pos = items.iter().position(|&x| x == best).unwrap();
                items.remove(pos);
                (best.0, best.1 - items.iter().map(|x| x.1).sum::<i64>())
            } else {
                items[0]
            };
            if let Some(e) = modes.iter_mut().find(|(k, _)| k == c) {
                e.1 = mode;
            } else {
                modes.push((*c, mode));
            }
        }
        let total = (chunk_length * iteration).min(data.len()) as f64;
        let mut consistency = 1.0f64;
        let threshold = 0.9;
        while delims.is_empty() && consistency >= threshold {
            for &(k, v) in &modes {
                if v.0 > 0 && v.1 > 0 && (v.1 as f64 / total) >= consistency
                    && delimiters.is_none_or(|ds| ds.contains(k))
                {
                    if let Some(e) = delims.iter_mut().find(|(d, _)| *d == k) {
                        e.1 = v;
                    } else {
                        delims.push((k, v));
                    }
                }
            }
            consistency -= 0.01;
        }
        if delims.len() == 1 {
            let delim = delims[0].0;
            return (Some(delim), skip(data[0], delim));
        }
        start = end;
        end += chunk_length;
    }
    if delims.is_empty() {
        return (None, false);
    }
    if delims.len() > 1 {
        for d in PREFERRED {
            if delims.iter().any(|(k, _)| *k == d) {
                return (Some(d), skip(data[0], d));
            }
        }
    }
    let mut items: Vec<((i64, i64), char)> = delims.iter().map(|&(k, v)| (v, k)).collect();
    items.sort();
    let delim = items[items.len() - 1].1;
    (Some(delim), skip(data[0], delim))
}

/// `csv.Sniffer().sniff(sample, delimiters)`.
pub fn sniff(sample: &str, delimiters: Option<&str>) -> Result<Sniffed, CsvError> {
    let sample = sample.replace("\r\n", "\n").replace('\r', "\n");
    let (quotechar, doublequote, mut delimiter, mut skipinitialspace) =
        guess_quote_and_delimiter(&sample, delimiters);
    if delimiter.is_none() {
        (delimiter, skipinitialspace) = guess_delimiter(&sample, delimiters);
    }
    let Some(delimiter) = delimiter else {
        return Err(CsvError::Error("Could not determine delimiter".into()));
    };
    Ok(Sniffed { delimiter, quotechar: quotechar.unwrap_or('"'), doublequote, skipinitialspace })
}

#[derive(Clone, Copy, PartialEq)]
enum ColType {
    Complex,
    Len(usize),
}

/// `csv.Sniffer().has_header(sample)`.
pub fn has_header(sample: &str) -> Result<bool, CsvError> {
    let dialect = sniff(sample, None)?.dialect();
    let mut rdr = Reader::new(sample, &dialect)?;
    let header = match rdr.next() {
        Some(row) => row?,
        None => return Err(CsvError::StopIteration),
    };
    let columns = header.len();
    // column -> None (unknown yet) or a type; deleted columns are removed (dict order kept)
    let mut column_types: Vec<(usize, Option<ColType>)> = (0..columns).map(|i| (i, None)).collect();
    for (checked, row) in rdr.enumerate() {
        // the row is read (and may raise) before `if checked > 20: break`
        let row = row?;
        if checked > 20 {
            break;
        }
        if row.len() != columns {
            continue;
        }
        let keys: Vec<usize> = column_types.iter().map(|(k, _)| *k).collect();
        for col in keys {
            let this = if is_complex(&row[col]) { ColType::Complex } else { ColType::Len(text::len(&row[col])) };
            let pos = column_types.iter().position(|(k, _)| *k == col).unwrap();
            match column_types[pos].1 {
                Some(t) if t == this => {}
                None => column_types[pos].1 = Some(this),
                Some(_) => {
                    column_types.remove(pos);
                }
            }
        }
    }
    let mut has = 0i64;
    for (col, t) in column_types {
        match t {
            Some(ColType::Len(n)) => has += if text::len(&header[col]) != n { 1 } else { -1 },
            Some(ColType::Complex) => has += if is_complex(&header[col]) { -1 } else { 1 },
            None => has += 1, // None(header[col]) raises TypeError
        }
    }
    Ok(has > 0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rows(text: &str, d: char) -> Result<Vec<Vec<String>>, CsvError> {
        read_all(text, &Dialect::with_delimiter(d))
    }

    #[test]
    fn reader_like_python() {
        assert_eq!(rows("a;\"b;c\"\n\"x\"\"y\";z\n", ';').unwrap(), [["a", "b;c"], ["x\"y", "z"]]);
        assert_eq!(rows("a,\"b\nc\",d\n", ',').unwrap(), [vec!["a", "b\nc", "d"]]);
        assert_eq!(rows("\n\na\n", ',').unwrap(), [vec![], vec![], vec!["a"]]);
        assert_eq!(rows("a,\"open", ',').unwrap(), [vec!["a", "open"]]);
        assert_eq!(rows("a\r\nb\r\n", ',').unwrap(), [["a"], ["b"]]);
        assert!(matches!(rows("a\rb\r", ','), Err(CsvError::Error(m)) if m.starts_with("new-line character")));
        assert_eq!(rows("\"a\"b,c\n", ',').unwrap(), [["ab", "c"]]);
    }

    #[test]
    fn writer_like_python() {
        let d = Dialect { lineterminator: "\n".into(), ..Dialect::with_delimiter(';') };
        assert_eq!(write_rows(&[vec!["a;b", "c\"d", ""], vec![""]], &d).unwrap(), "\"a;b\";\"c\"\"d\";\n\"\"\n");
        let all = Dialect { quoting: Quoting::All, ..d };
        assert_eq!(write_rows(&[vec!["a", ""]], &all).unwrap(), "\"a\";\"\"\n");
    }

    #[test]
    fn complex_like_python() {
        for ok in ["1", " 1.5 ", "1e3", "-inf", "nan", "Infinity", "1j", "1+2j", "(1-2J)", "1_000", ".5", "1.", "+j",
                   "j", "1+j", "\u{0663}"] {
            assert!(is_complex(ok), "{ok}");
        }
        for bad in ["", "a", "1_", "_1", "1__0", "1e", "1+2", "(1", "1 2", "e3", "infi", "--1"] {
            assert!(!is_complex(bad), "{bad}");
        }
    }

    #[test]
    fn sniffer_like_python() {
        let s = sniff("a:b\nc:d", None).unwrap();
        assert_eq!((s.delimiter, s.quotechar), (':', '"'));
        let s = sniff("'a';'b'\n", None).unwrap();
        assert_eq!((s.delimiter, s.quotechar), (';', '\''));
        assert_eq!(sniff("", None).unwrap_err(), CsvError::Error("Could not determine delimiter".into()));
        assert!(has_header("'a';'b'\n").unwrap());
        assert!(!has_header("a:b\nc:d").unwrap());
        assert_eq!(has_header("a\"b\nc\"d\n").unwrap_err(), CsvError::Value("bad delimiter or quotechar value".into()));
    }
}
