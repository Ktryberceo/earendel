//! Port of `scripts/calculator.py`: exact arithmetic on this Mac.
//!
//! The expression is parsed, limited to arithmetic, and evaluated twice.
//! A number that does not match that result is not an answer.
//!
//! Python parses with `ast.parse(raw, mode="eval")`. Here a tokenizer and a recursive-descent
//! parser reproduce CPython's tokenizer and PEG grammar exactly for the alphabet the product
//! sends (`[\d.+\-*/%()\s]`, the output of [`_spans`]): which inputs are a `SyntaxError`, which
//! parse into a tree `_safe` rejects (calls, the empty tuple), and the tree itself.
//! Outside that alphabet (only tests call `verify` with names or strings) the parser covers the
//! rest of Python's expression grammar approximately (names, strings, comparisons, boolean
//! operators, attributes, subscripts, displays): enough to tell valid code ("unsafe") from
//! invalid code ("syntax") for the code-like text the tests send.

use pycompat::decimal::{DecError, Decimal};
use pycompat::json::float_repr;
use pycompat::pyre;
use pycompat::re::{Found, Re};
use pycompat::text;
use serde_json::{json, Value};

pub const MAX_NODES: usize = 64;
pub const MAX_EXPONENT: i64 = 8;

fn max_abs() -> Decimal {
    Decimal::parse("1e12").expect("constant")
}

pub const WORD_OPS: &[(&str, &str)] = &[
    ("moltiplicato per", "*"),
    ("multiplied by", "*"),
    ("divided by", "/"),
    ("diviso per", "/"),
    ("diviso", "/"),
    ("più", "+"),
    ("piu", "+"),
    ("plus", "+"),
    ("meno", "-"),
    ("minus", "-"),
    ("times", "*"),
    ("volte", "*"),
    ("per", "*"),
];

fn token() -> &'static Re {
    pyre!(r"\d+(?:\.\d+)?|[()]|[+\-*/%]")
}

fn number() -> &'static Re {
    pyre!(r"-?\d+(?:[.,]\d+)?")
}

pub const WRAPPER: &[&str] = &[
    "calcola", "calculate", "compute", "quanto", "fa", "vale", "what", "is", "the", "result", "of",
    "please", "rispondi", "soltanto", "solo", "esclusivamente", "con", "il", "lo", "la", "un", "una",
    "numero", "number", "only", "reply", "with", "answer", "dimmi", "scrivi", "esattamente", "per",
    "favore", "grazie", "equals", "uguale", "a",
];

/// `calculator.Result`.
#[derive(Debug, Clone)]
pub struct CalcResult {
    pub ok: bool,
    pub expression: String,
    pub value: Option<Decimal>,
    pub text: String,
    pub reason: String,
    /// What the chat shows: the steps, one operation per line, when there is more than one.
    pub shown: String,
}

impl CalcResult {
    pub fn to_json(&self) -> Value {
        json!({
            "ok": self.ok,
            "expression": self.expression,
            "value": self.value.as_ref().map(|v| v.to_sci()),
            "text": self.text,
            "reason": self.reason,
            "shown": self.shown,
        })
    }
}

fn fail(expression: &str, reason: &str) -> CalcResult {
    CalcResult {
        ok: false,
        expression: expression.to_string(),
        value: None,
        text: String::new(),
        reason: reason.into(),
        shown: String::new(),
    }
}

pub fn format_value(value: &Decimal) -> String {
    let integral = value.to_integral_value();
    if value.eq_num(&integral) {
        return integral.to_sci();
    }
    let mut text = value.to_fixed();
    if text.contains('.') {
        text = text.trim_end_matches('0').trim_end_matches('.').to_string();
    }
    text
}

// ---------------------------------------------------------------------------------------------
// Tokenizer (CPython's lexer). Exact for the product alphabet; names, strings, other operators
// and non-decimal literals are an approximation for the tests that call `verify` on code.

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    /// A decimal number literal: its text (underscores removed) and whether it is a float.
    Num(String, bool),
    /// A literal `_literal` rejects or never sees here: hex/octal/binary ints are kept exact,
    /// complex numbers become `Other`.
    Int(String),
    Op(&'static str),
    Ellipsis,
    Name(String),
    Str,
}

enum Lex {
    Tokens(Vec<Tok>),
    Syntax,
}

const OPERATORS: &[&str] = &[
    "**=", "//=", ">>=", "<<=", "...", "!=", "%=", "&=", "**", "*=", "+=", "-=", "->", "//", "/=", ":=", "<<",
    "<=", "==", ">=", ">>", "@=", "^=", "|=", "%", "&", "(", ")", "*", "+", ",", "-", ".", "/", ":", ";", "<",
    "=", ">", "@", "[", "]", "^", "{", "|", "}", "~",
];

fn is_name_start(c: char) -> bool {
    c == '_' || c.is_ascii_alphabetic() || (!c.is_ascii() && c.is_alphabetic())
}

fn is_name_char(c: char) -> bool {
    // Combining diacritical marks are XID_Continue (a decomposed `é` inside a name).
    c == '_' || c.is_ascii_alphanumeric() || (!c.is_ascii() && (c.is_alphanumeric() || ('\u{300}'..='\u{36f}').contains(&c)))
}

/// Digits with single underscores between them (`tok_decimal_tail`). Returns the end, or
/// `None` for a misplaced underscore.
fn digits_tail(chars: &[char], mut i: usize, digit: fn(char) -> bool) -> Option<usize> {
    loop {
        while i < chars.len() && digit(chars[i]) {
            i += 1;
        }
        if i < chars.len() && chars[i] == '_' {
            if i + 1 < chars.len() && digit(chars[i + 1]) {
                i += 1;
                continue;
            }
            return None;
        }
        return Some(i);
    }
}

fn lex(raw: &str) -> Lex {
    // translate_newlines: "\r\n" and "\r" become "\n".
    let source = raw.replace("\r\n", "\n").replace('\r', "\n");
    let chars: Vec<char> = source.chars().collect();
    let n = chars.len();
    let at = |k: usize| if k < n { chars[k] } else { '\0' };
    let mut out = Vec::new();
    let mut depth: i64 = 0;
    let mut i = 0;
    while i < n {
        let c = chars[i];
        if c == ' ' || c == '\t' || c == '\x0c' {
            i += 1;
            continue;
        }
        if c == '\\' && at(i + 1) == '\n' {
            i += 2;
            continue;
        }
        if c == '\n' {
            if depth > 0 {
                i += 1;
                continue;
            }
            // A second logical line in eval mode is a SyntaxError; blank and comment lines
            // are not logical lines.
            let mut k = i;
            while k < n {
                match chars[k] {
                    ' ' | '\t' | '\x0c' | '\n' => k += 1,
                    '#' => {
                        while k < n && chars[k] != '\n' {
                            k += 1;
                        }
                    }
                    _ => return Lex::Syntax,
                }
            }
            break;
        }
        if c == '#' {
            while i < n && chars[i] != '\n' {
                i += 1;
            }
            continue;
        }
        if c.is_ascii_digit() || (c == '.' && at(i + 1).is_ascii_digit()) {
            let start = i;
            let mut float = false;
            let radix = if c == '0' { at(i + 1).to_ascii_lowercase() } else { '\0' };
            if matches!(radix, 'x' | 'o' | 'b') {
                let digit: fn(char) -> bool = match radix {
                    'x' => |d| d.is_ascii_hexdigit(),
                    'o' => |d| ('0'..='7').contains(&d),
                    _ => |d| d == '0' || d == '1',
                };
                let mut k = i + 2;
                if at(k) == '_' {
                    k += 1;
                }
                if !digit(at(k)) {
                    return Lex::Syntax;
                }
                let Some(end) = digits_tail(&chars, k, digit) else { return Lex::Syntax };
                if at(end).is_ascii_alphanumeric() || at(end) == '_' {
                    return Lex::Syntax;
                }
                let body: String = chars[i + 2..end].iter().filter(|d| **d != '_').collect();
                out.push(Tok::Int(format!("{radix}{body}")));
                i = end;
                continue;
            }
            let dec = |d: char| d.is_ascii_digit();
            if c == '0' {
                let Some(end) = digits_tail(&chars, i, |d| d == '0') else { return Lex::Syntax };
                i = end;
                let mut nonzero = false;
                if at(i).is_ascii_digit() {
                    nonzero = true;
                    let Some(end) = digits_tail(&chars, i, dec) else { return Lex::Syntax };
                    i = end;
                }
                if at(i) == '.' {
                    i += 1;
                    float = true;
                    if at(i).is_ascii_digit() {
                        let Some(end) = digits_tail(&chars, i, dec) else { return Lex::Syntax };
                        i = end;
                    }
                } else if !matches!(at(i), 'e' | 'E' | 'j' | 'J') && nonzero {
                    return Lex::Syntax; // leading zeros in decimal integer literals
                }
            } else {
                if c != '.' {
                    let Some(end) = digits_tail(&chars, i, dec) else { return Lex::Syntax };
                    i = end;
                }
                if at(i) == '.' {
                    i += 1;
                    float = true;
                    if at(i).is_ascii_digit() {
                        let Some(end) = digits_tail(&chars, i, dec) else { return Lex::Syntax };
                        i = end;
                    }
                }
            }
            if at(i) == 'e' || at(i) == 'E' {
                let mut k = i + 1;
                if at(k) == '+' || at(k) == '-' {
                    k += 1;
                }
                if !at(k).is_ascii_digit() {
                    return Lex::Syntax;
                }
                let Some(end) = digits_tail(&chars, k, dec) else { return Lex::Syntax };
                i = end;
                float = true;
            }
            if at(i) == 'j' || at(i) == 'J' {
                i += 1;
                out.push(Tok::Name("<complex>".into()));
            } else {
                out.push(Tok::Num(chars[start..i].iter().filter(|d| **d != '_').collect(), float));
            }
            let next = at(i);
            if next.is_ascii() && (next.is_ascii_alphanumeric() || next == '_') {
                return Lex::Syntax; // invalid decimal literal
            }
            continue;
        }
        if is_name_start(c) {
            let start = i;
            while i < n && is_name_char(chars[i]) {
                i += 1;
            }
            let name: String = chars[start..i].iter().collect();
            let prefix = name.to_ascii_lowercase();
            if (at(i) == '\'' || at(i) == '"')
                && ["r", "u", "b", "f", "t", "br", "rb", "fr", "rf", "tr", "rt"].contains(&prefix.as_str())
            {
                // A prefixed string: the quote is read below.
            } else {
                out.push(Tok::Name(name));
                continue;
            }
        }
        let ch = chars[i];
        if ch == '\'' || ch == '"' {
            let triple = at(i + 1) == ch && at(i + 2) == ch;
            let mut k = if triple { i + 3 } else { i + 1 };
            loop {
                if k >= n || (!triple && chars[k] == '\n') {
                    return Lex::Syntax;
                }
                if chars[k] == '\\' {
                    k += 2;
                    continue;
                }
                if chars[k] == ch && (!triple || (at(k + 1) == ch && at(k + 2) == ch)) {
                    break;
                }
                k += 1;
            }
            out.push(Tok::Str);
            i = k + if triple { 3 } else { 1 };
            continue;
        }
        let rest: String = chars[i..n.min(i + 3)].iter().collect();
        let Some(op) = OPERATORS.iter().copied().filter(|op| rest.starts_with(op)).max_by_key(|op| op.len()) else {
            // Any other character (`\x0b`, U+00A0, a non-ASCII digit, `$` …) is an invalid
            // character or an invalid identifier for the CPython tokenizer.
            return Lex::Syntax;
        };
        match op {
            "(" | "[" | "{" => depth += 1,
            ")" | "]" | "}" => {
                depth -= 1;
                if depth < 0 {
                    return Lex::Syntax; // unmatched ')'
                }
            }
            _ => {}
        }
        out.push(if op == "..." { Tok::Ellipsis } else { Tok::Op(op) });
        i += op.chars().count();
    }
    if depth != 0 {
        return Lex::Syntax; // '(' was never closed
    }
    Lex::Tokens(out)
}

// ---------------------------------------------------------------------------------------------
// Parser: Python's expression grammar. The arithmetic part (`sum` … `atom`, calls, `()`) is
// exact; names, strings, comparisons, boolean operators, attributes, subscripts and displays
// only need to tell valid code ("unsafe") from invalid code ("syntax") approximately.

#[derive(Debug, Clone, Copy, PartialEq)]
enum BinOp {
    Add,
    Sub,
    Mult,
    Div,
    FloorDiv,
    Mod,
    Pow,
}

#[derive(Debug)]
enum Node {
    /// `ast.Constant` holding an int or a float: the literal value (`None` for a non-finite
    /// float, which `_literal` rejects).
    Number(Option<Decimal>),
    /// `ast.Constant` that is no number: Ellipsis, True, False, None.
    Constant,
    Unary(bool, Box<Node>),
    Bin(BinOp, Box<Node>, Box<Node>),
    /// A node `_safe` rejects (Call, Tuple, Starred, Name, Attribute, Compare …).
    Unsafe,
}

struct Parser<'a> {
    toks: &'a [Tok],
    pos: usize,
}

type Parse<T> = Result<T, ()>;

const KEYWORDS: &[&str] = &[
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del",
    "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda",
    "nonlocal", "not", "or", "pass", "raise", "return", "try", "while", "with", "yield",
];

impl Parser<'_> {
    fn peek(&self) -> Option<&Tok> {
        self.toks.get(self.pos)
    }

    fn is_op(&self, op: &str) -> bool {
        matches!(self.peek(), Some(Tok::Op(o)) if *o == op)
    }

    fn eat_op(&mut self, op: &str) -> bool {
        if self.is_op(op) {
            self.pos += 1;
            return true;
        }
        false
    }

    fn is_kw(&self, kw: &str) -> bool {
        matches!(self.peek(), Some(Tok::Name(n)) if n == kw)
    }

    fn eat_kw(&mut self, kw: &str) -> bool {
        if self.is_kw(kw) {
            self.pos += 1;
            return true;
        }
        false
    }

    fn expect_op(&mut self, op: &str) -> Parse<()> {
        if self.eat_op(op) {
            Ok(())
        } else {
            Err(())
        }
    }

    /// `expressions` of eval mode: one expression, or a tuple.
    fn expressions(&mut self) -> Parse<Node> {
        let first = self.star_or_expression(false)?;
        if !self.is_op(",") {
            return Ok(first);
        }
        while self.eat_op(",") {
            if self.at_end_of_list() {
                break;
            }
            self.star_or_expression(true)?;
        }
        Ok(Node::Unsafe)
    }

    fn at_end_of_list(&self) -> bool {
        matches!(self.peek(), None | Some(Tok::Op(")" | "]" | "}" | "=" | ":")))
    }

    fn star_or_expression(&mut self, star_ok: bool) -> Parse<Node> {
        if star_ok && self.eat_op("*") {
            self.bitor()?;
            return Ok(Node::Unsafe);
        }
        self.expression()
    }

    fn expression(&mut self) -> Parse<Node> {
        if self.eat_kw("lambda") {
            while !self.is_op(":") {
                if self.peek().is_none() {
                    return Err(());
                }
                self.pos += 1;
            }
            self.pos += 1;
            self.expression()?;
            return Ok(Node::Unsafe);
        }
        let body = self.disjunction()?;
        if self.eat_kw("if") {
            self.disjunction()?;
            if !self.eat_kw("else") {
                return Err(());
            }
            self.expression()?;
            return Ok(Node::Unsafe);
        }
        Ok(body)
    }

    fn disjunction(&mut self) -> Parse<Node> {
        let first = self.conjunction()?;
        if !self.is_kw("or") {
            return Ok(first);
        }
        while self.eat_kw("or") {
            self.conjunction()?;
        }
        Ok(Node::Unsafe)
    }

    fn conjunction(&mut self) -> Parse<Node> {
        let first = self.inversion()?;
        if !self.is_kw("and") {
            return Ok(first);
        }
        while self.eat_kw("and") {
            self.inversion()?;
        }
        Ok(Node::Unsafe)
    }

    fn inversion(&mut self) -> Parse<Node> {
        if self.eat_kw("not") {
            self.inversion()?;
            return Ok(Node::Unsafe);
        }
        self.comparison()
    }

    fn compare_op(&mut self) -> bool {
        for op in ["==", "!=", "<", ">", "<=", ">="] {
            if self.eat_op(op) {
                return true;
            }
        }
        if self.eat_kw("in") {
            return true;
        }
        if self.is_kw("not") && matches!(self.toks.get(self.pos + 1), Some(Tok::Name(n)) if n == "in") {
            self.pos += 2;
            return true;
        }
        if self.eat_kw("is") {
            self.eat_kw("not");
            return true;
        }
        false
    }

    fn comparison(&mut self) -> Parse<Node> {
        let first = self.bitor()?;
        let mut compared = false;
        while self.compare_op() {
            self.bitor()?;
            compared = true;
        }
        Ok(if compared { Node::Unsafe } else { first })
    }

    fn bitor(&mut self) -> Parse<Node> {
        let mut node = self.bitxor()?;
        while self.eat_op("|") {
            self.bitxor()?;
            node = Node::Unsafe;
        }
        Ok(node)
    }

    fn bitxor(&mut self) -> Parse<Node> {
        let mut node = self.bitand()?;
        while self.eat_op("^") {
            self.bitand()?;
            node = Node::Unsafe;
        }
        Ok(node)
    }

    fn bitand(&mut self) -> Parse<Node> {
        let mut node = self.shift()?;
        while self.eat_op("&") {
            self.shift()?;
            node = Node::Unsafe;
        }
        Ok(node)
    }

    fn shift(&mut self) -> Parse<Node> {
        let mut node = self.sum()?;
        while self.eat_op("<<") || self.eat_op(">>") {
            self.sum()?;
            node = Node::Unsafe;
        }
        Ok(node)
    }

    fn sum(&mut self) -> Parse<Node> {
        let mut left = self.term()?;
        loop {
            let op = if self.eat_op("+") {
                BinOp::Add
            } else if self.eat_op("-") {
                BinOp::Sub
            } else {
                return Ok(left);
            };
            let right = self.term()?;
            left = Node::Bin(op, Box::new(left), Box::new(right));
        }
    }

    fn term(&mut self) -> Parse<Node> {
        let mut left = self.factor()?;
        loop {
            let op = if self.eat_op("*") {
                BinOp::Mult
            } else if self.eat_op("/") {
                BinOp::Div
            } else if self.eat_op("//") {
                BinOp::FloorDiv
            } else if self.eat_op("%") {
                BinOp::Mod
            } else if self.eat_op("@") {
                self.factor()?;
                left = Node::Unsafe;
                continue;
            } else {
                return Ok(left);
            };
            let right = self.factor()?;
            left = Node::Bin(op, Box::new(left), Box::new(right));
        }
    }

    fn factor(&mut self) -> Parse<Node> {
        if self.eat_op("+") {
            return Ok(Node::Unary(false, Box::new(self.factor()?)));
        }
        if self.eat_op("-") {
            return Ok(Node::Unary(true, Box::new(self.factor()?)));
        }
        if self.eat_op("~") {
            self.factor()?;
            return Ok(Node::Unsafe);
        }
        self.power()
    }

    fn power(&mut self) -> Parse<Node> {
        if self.eat_kw("await") {
            self.primary()?;
            return Ok(Node::Unsafe);
        }
        let base = self.primary()?;
        if self.eat_op("**") {
            let exponent = self.factor()?;
            return Ok(Node::Bin(BinOp::Pow, Box::new(base), Box::new(exponent)));
        }
        Ok(base)
    }

    /// Call arguments up to the closing `)`: `*e`, `**e`, `name=e`, `e`, comma separated.
    fn arguments(&mut self) -> Parse<()> {
        while !self.is_op(")") {
            if self.eat_op("*") || self.eat_op("**") {
                self.expression()?;
            } else if matches!(self.peek(), Some(Tok::Name(n)) if !KEYWORDS.contains(&n.as_str()))
                && matches!(self.toks.get(self.pos + 1), Some(Tok::Op("=")))
            {
                self.pos += 2;
                self.expression()?;
            } else {
                self.expression()?;
            }
            if !self.eat_op(",") {
                break;
            }
        }
        self.expect_op(")")
    }

    fn primary(&mut self) -> Parse<Node> {
        let mut node = self.atom()?;
        loop {
            if self.eat_op("(") {
                self.arguments()?;
            } else if self.eat_op("[") {
                self.slices()?;
                self.expect_op("]")?;
            } else if self.eat_op(".") {
                match self.peek() {
                    Some(Tok::Name(n)) if !KEYWORDS.contains(&n.as_str()) => self.pos += 1,
                    _ => return Err(()),
                }
            } else {
                return Ok(node);
            }
            node = Node::Unsafe;
        }
    }

    fn slices(&mut self) -> Parse<()> {
        loop {
            // slice: [expression] ':' [expression] [':' [expression]] | expression
            if !self.is_op(":") {
                self.star_or_expression(true)?;
            }
            for _ in 0..2 {
                if self.eat_op(":") && !matches!(self.peek(), Some(Tok::Op("]" | ":" | ","))) {
                    self.expression()?;
                }
            }
            if !self.eat_op(",") || self.is_op("]") {
                return Ok(());
            }
        }
    }

    /// The items of a list, set or dict display up to `close`.
    fn display(&mut self, close: &str) -> Parse<()> {
        while !self.is_op(close) {
            if close == "}" && self.eat_op("**") {
                self.bitor()?;
            } else {
                self.star_or_expression(true)?;
                if close == "}" && self.eat_op(":") {
                    self.expression()?;
                }
            }
            if self.eat_kw("for") {
                return Err(()); // comprehensions: not needed
            }
            if !self.eat_op(",") {
                break;
            }
        }
        self.expect_op(close)
    }

    fn atom(&mut self) -> Parse<Node> {
        match self.peek().cloned() {
            Some(Tok::Num(text, float)) => {
                self.pos += 1;
                Ok(Node::Number(literal(&text, float)))
            }
            Some(Tok::Int(_)) => {
                self.pos += 1;
                Ok(Node::Unsafe)
            }
            Some(Tok::Ellipsis) => {
                self.pos += 1;
                Ok(Node::Constant)
            }
            Some(Tok::Str) => {
                // A string is an `ast.Constant`: `_safe` accepts it, `_literal` does not.
                while matches!(self.peek(), Some(Tok::Str)) {
                    self.pos += 1;
                }
                Ok(Node::Constant)
            }
            Some(Tok::Name(name)) => {
                if ["True", "False", "None"].contains(&name.as_str()) {
                    self.pos += 1;
                    return Ok(Node::Constant);
                }
                if KEYWORDS.contains(&name.as_str()) {
                    return Err(());
                }
                self.pos += 1;
                Ok(Node::Unsafe)
            }
            Some(Tok::Op("(")) => {
                self.pos += 1;
                if self.eat_op(")") {
                    return Ok(Node::Unsafe); // `()`: ast.Tuple
                }
                let first = self.expression()?;
                if self.eat_op(")") {
                    return Ok(first);
                }
                if !self.is_op(",") {
                    return Err(());
                }
                while self.eat_op(",") {
                    if self.is_op(")") {
                        break;
                    }
                    self.star_or_expression(true)?;
                }
                self.expect_op(")")?;
                Ok(Node::Unsafe)
            }
            Some(Tok::Op("[")) => {
                self.pos += 1;
                self.display("]")?;
                Ok(Node::Unsafe)
            }
            Some(Tok::Op("{")) => {
                self.pos += 1;
                self.display("}")?;
                Ok(Node::Unsafe)
            }
            _ => Err(()),
        }
    }
}

/// `_literal` of the `ast.Constant` a number token becomes: `Decimal(str(node.value))`.
fn literal(text: &str, float: bool) -> Option<Decimal> {
    if float {
        let value: f64 = text.parse().ok()?;
        if !value.is_finite() {
            return None;
        }
        return Decimal::parse(&float_repr(value, false));
    }
    let trimmed = text.trim_start_matches('0');
    Decimal::parse(if trimmed.is_empty() { "0" } else { trimmed })
}

enum Tree {
    Syntax,
    Body(Node),
}

/// `ast.parse(raw, mode="eval").body`, or "syntax" for a SyntaxError.
fn parse(raw: &str) -> Tree {
    let toks = match lex(raw) {
        Lex::Syntax => return Tree::Syntax,
        Lex::Tokens(t) => t,
    };
    let mut parser = Parser { toks: &toks, pos: 0 };
    match parser.expressions() {
        Ok(node) if parser.pos == toks.len() => Tree::Body(node),
        _ => Tree::Syntax,
    }
}

// ---------------------------------------------------------------------------------------------
// The checks of calculator.py over the tree.

/// `_safe`: no unsafe node and at most MAX_NODES nodes in `ast.walk` (Expression, each BinOp or
/// UnaryOp with its operator node, each Constant).
fn safe(body: &Node) -> bool {
    fn count(node: &Node, total: &mut usize) -> bool {
        match node {
            Node::Unsafe => false,
            Node::Number(_) | Node::Constant => {
                *total += 1;
                true
            }
            Node::Unary(_, operand) => {
                *total += 2;
                count(operand, total)
            }
            Node::Bin(_, left, right) => {
                *total += 2;
                count(left, total) && count(right, total)
            }
        }
    }
    let mut total = 1;
    count(body, &mut total) && total <= MAX_NODES
}

fn numbers(node: &Node) -> usize {
    match node {
        Node::Number(Some(_)) => 1,
        Node::Number(None) | Node::Constant | Node::Unsafe => 0,
        Node::Unary(_, operand) => numbers(operand),
        Node::Bin(_, left, right) => numbers(left) + numbers(right),
    }
}

#[derive(Debug)]
enum EvalError {
    Zero,
    /// ValueError, InvalidOperation or another ArithmeticError: reason "overflow".
    Overflow,
}

impl From<DecError> for EvalError {
    fn from(_: DecError) -> Self {
        EvalError::Overflow
    }
}

fn too_large(value: &Decimal) -> Result<bool, EvalError> {
    Ok(!value.is_finite() || value.abs()?.cmp_num(&max_abs()) == Some(std::cmp::Ordering::Greater))
}

fn eval_node(node: &Node, depth: usize) -> Result<Decimal, EvalError> {
    if depth > 32 {
        return Err(EvalError::Overflow);
    }
    match node {
        Node::Number(Some(value)) => Ok(value.clone()),
        Node::Unary(negative, operand) => {
            let value = eval_node(operand, depth + 1)?;
            Ok(if *negative { value.neg()? } else { value })
        }
        Node::Bin(op, left, right) => {
            let left = eval_node(left, depth + 1)?;
            let right = eval_node(right, depth + 1)?;
            if *op == BinOp::Pow {
                return power(&left, &right);
            }
            if matches!(op, BinOp::Div | BinOp::FloorDiv | BinOp::Mod) && right.is_zero() {
                return Err(EvalError::Zero);
            }
            let value = match op {
                BinOp::Add => left.add(&right)?,
                BinOp::Sub => left.sub(&right)?,
                BinOp::Mult => left.mul(&right)?,
                BinOp::Div => left.div(&right)?,
                BinOp::FloorDiv => left.floordiv(&right)?,
                BinOp::Mod => left.rem(&right)?,
                BinOp::Pow => unreachable!(),
            };
            if too_large(&value)? {
                return Err(EvalError::Overflow);
            }
            Ok(value)
        }
        // Non-finite float, Ellipsis, True, False, None: ValueError("unsafe").
        _ => Err(EvalError::Overflow),
    }
}

fn power(left: &Decimal, right: &Decimal) -> Result<Decimal, EvalError> {
    if !right.eq_num(&right.to_integral_value()) {
        return Err(EvalError::Overflow); // ValueError("unsafe")
    }
    let exponent = match right.to_i64() {
        Some(e) if (0..=MAX_EXPONENT).contains(&e) => e as u32,
        _ => return Err(EvalError::Overflow),
    };
    let value = left.pow_int(exponent)?;
    if too_large(&value)? {
        return Err(EvalError::Overflow);
    }
    Ok(value)
}

fn symbol(op: BinOp) -> &'static str {
    match op {
        BinOp::Add => "+",
        BinOp::Sub => "−",
        BinOp::Mult => "×",
        BinOp::Div => "÷",
        BinOp::FloorDiv => "//",
        BinOp::Mod => "mod",
        BinOp::Pow => "^",
    }
}

/// `_operand`: a verified node's value, in parentheses when negative.
fn operand(node: &Node) -> String {
    let text = eval_node(node, 0).map(|v| format_value(&v)).unwrap_or_default();
    if text.starts_with('-') { format!("({text})") } else { text }
}

/// `_steps`: one line per operation, in the order the result is computed.
fn steps(node: &Node, lines: &mut Vec<String>) {
    match node {
        Node::Bin(op, left, right) => {
            steps(left, lines);
            steps(right, lines);
            let value = eval_node(node, 0).map(|v| format_value(&v)).unwrap_or_default();
            lines.push(format!("{} {} {} = {value}", operand(left), symbol(*op), operand(right)));
        }
        Node::Unary(_, inner) => steps(inner, lines),
        _ => {}
    }
}

/// `_explain`.
fn explain(body: &Node, text: &str) -> String {
    let mut lines = Vec::new();
    steps(body, &mut lines);
    if lines.len() < 2 {
        return text.to_string();
    }
    let listed: Vec<String> = lines.iter().map(|line| format!("- {line}")).collect();
    format!("Passaggi:\n{}\n\nRisultato: {text}", listed.join("\n"))
}

/// Parse and evaluate. The second pass must match the first.
pub fn verify(expression: &str) -> CalcResult {
    let raw = text::strip(expression);
    if raw.is_empty() || text::len(raw) > 200 {
        return fail(raw, "syntax");
    }
    let body = match parse(raw) {
        Tree::Syntax => return fail(raw, "syntax"),
        Tree::Body(body) => body,
    };
    if !safe(&body) {
        return fail(raw, "unsafe");
    }
    if numbers(&body) < 2 {
        return fail(raw, "syntax");
    }
    let first = match eval_node(&body, 0).and_then(|first| eval_node(&body, 0).map(|second| (first, second))) {
        Ok((first, second)) => {
            if !first.eq_num(&second) || !first.is_finite() {
                return fail(raw, "overflow");
            }
            first
        }
        Err(EvalError::Zero) => return fail(raw, "zero"),
        Err(EvalError::Overflow) => return fail(raw, "overflow"),
    };
    let text = format_value(&first);
    let shown = explain(&body, &text);
    CalcResult { ok: true, expression: raw.to_string(), text, value: Some(first), reason: "ok".into(), shown }
}

pub fn _prepare(text_in: &str) -> String {
    let mut work = text::casefold(text_in);
    for (sign, symbol) in [("×", "*"), ("✕", "*"), ("✖", "*"), ("⋅", "*"), ("·", "*"), ("÷", "/"), ("−", "-")] {
        work = work.replace(sign, symbol);
    }
    work = pyre!(r"(?<=\d)\s*x\s*(?=\d)").sub(" * ", &work, 0);
    work = pyre!(r"(?<=\d),(?=\d)").sub(".", &work, 0);
    for (index, (_, symbol)) in WORD_OPS.iter().enumerate() {
        work = word_op(index).sub(&format!(" {symbol} "), &work, 0);
    }
    work
}

/// `rf"(?<=\d)\s+{re.escape(word)}\s+(?=\d)"` for each entry of WORD_OPS.
fn word_op(index: usize) -> &'static Re {
    static PATTERNS: std::sync::LazyLock<Vec<Re>> = std::sync::LazyLock::new(|| {
        WORD_OPS
            .iter()
            .map(|(word, _)| Re::compile(&format!(r"(?<=\d)\s+{}\s+(?=\d)", pycompat::re::escape(word)), 0))
            .collect()
    });
    &PATTERNS[index]
}

pub fn _spans(work: &str) -> Vec<String> {
    let matches = token().finditer(work);
    let mut found = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for start in 0..matches.len() {
        for end in start + 1..=matches.len() {
            let chunk = &work[matches[start].start()..matches[end - 1].end()];
            if !pyre!(r"[\d.+\-*/%()\s]+").is_fullmatch(chunk) {
                continue;
            }
            if !pyre!(r"[+\-*/%]").is_search(chunk) {
                continue;
            }
            let key = pyre!(r"\s+").sub("", chunk, 0);
            if !seen.insert(key) {
                continue;
            }
            found.push(text::strip(chunk).to_string());
        }
    }
    found
}

pub fn _compact(value: &str) -> String {
    pyre!(r"\s+").sub("", value, 0)
}

pub fn _contained(smaller: &str, larger: &str) -> bool {
    let left = _compact(smaller);
    let right = _compact(larger);
    right.contains(&left) && left != right
}

pub fn _is_request(text_in: &str, span: &str) -> bool {
    let remaining = _prepare(text_in).replacen(span, " ", 1);
    pyre!(r"[^\W\d_]+").findall(&remaining).iter().all(|word| match word {
        Found::One(w) => WRAPPER.contains(&w.as_str()),
        Found::Many(_) => false,
    })
}

fn maximal(items: Vec<CalcResult>) -> Vec<CalcResult> {
    let mut kept = Vec::new();
    for (i, item) in items.iter().enumerate() {
        if items.iter().enumerate().any(|(j, other)| j != i && _contained(&item.expression, &other.expression)) {
            continue;
        }
        kept.push(item.clone());
    }
    kept
}

/// Return the expression this message is asking to compute, if it is one.
pub fn extract(text_in: &str, embedded: bool) -> Option<CalcResult> {
    let work = _prepare(text_in);
    let candidates: Vec<CalcResult> = _spans(&work).iter().map(|span| verify(span)).collect();
    let ok = maximal(candidates.iter().filter(|item| item.ok).cloned().collect());
    let chosen: Vec<CalcResult> =
        ok.into_iter().filter(|item| embedded || _is_request(text_in, &item.expression)).collect();
    if chosen.len() == 1 {
        return chosen.into_iter().next();
    }
    let failed = maximal(
        candidates
            .iter()
            .filter(|item| {
                !item.ok && (item.reason == "zero" || item.reason == "overflow") && _is_request(text_in, &item.expression)
            })
            .cloned()
            .collect(),
    );
    if failed.len() == 1 && chosen.is_empty() {
        return failed.into_iter().next();
    }
    None
}

/// True only when every number in the reply is the verified value.
///
/// `Err` where Python raises: comparing with a signaling NaN (`verified_text` "sNaN") raises
/// `decimal.InvalidOperation` once the reply holds a number.
pub fn answer_matches_checked(prose: &str, verified_text: &str) -> Result<bool, String> {
    if verified_text.is_empty() {
        return Ok(false);
    }
    let Some(expected) = Decimal::parse(verified_text) else {
        return Ok(false);
    };
    let found = number().findall(prose);
    if found.is_empty() {
        return Ok(false);
    }
    let mut values = Vec::new();
    for item in &found {
        let Found::One(item) = item else { return Ok(false) };
        match Decimal::parse(&item.replace(',', ".")) {
            Some(v) => values.push(v),
            None => return Ok(false),
        }
    }
    for value in &values {
        if expected.is_snan() || value.is_snan() {
            return Err("InvalidOperation: comparison with a signaling NaN".into());
        }
        if !value.eq_num(&expected) {
            return Ok(false);
        }
    }
    Ok(true)
}

/// [`answer_matches_checked`] with Python's exception read as "no match".
pub fn answer_matches(prose: &str, verified_text: &str) -> bool {
    answer_matches_checked(prose, verified_text).unwrap_or(false)
}

fn s<'a>(params: &'a Value, key: &str) -> &'a str {
    params.get(key).and_then(Value::as_str).unwrap_or("")
}

pub fn bridge(function: &str, params: &Value, state: &Value) -> Result<Value, String> {
    let _ = state;
    Ok(match function {
        "verify" => verify(s(params, "expression")).to_json(),
        "extract" => {
            let embedded = crate::py::truthy(crate::py::get(params, "embedded"));
            extract(s(params, "text"), embedded).map(|r| r.to_json()).unwrap_or(Value::Null)
        }
        "answer_matches" => Value::Bool(answer_matches_checked(s(params, "prose"), s(params, "verified_text"))?),
        "format_value" => {
            let value = Decimal::parse(s(params, "value")).ok_or("format_value: not a Decimal")?;
            Value::String(format_value(&value))
        }
        "_prepare" => Value::String(_prepare(s(params, "text"))),
        "_spans" => json!(_spans(s(params, "work"))),
        "_compact" => Value::String(_compact(s(params, "text"))),
        "_contained" => Value::Bool(_contained(s(params, "smaller"), s(params, "larger"))),
        "_is_request" => Value::Bool(_is_request(s(params, "text"), s(params, "span"))),
        _ => return Err(format!("calculator.{function} is not ported")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn text_of(e: &str) -> (String, String) {
        let r = verify(e);
        (r.reason, r.text)
    }

    #[test]
    fn python_check() {
        assert_eq!(verify("(3 + 9) * 4 / 2").text, "24");
        assert_eq!(verify("17 * 23").text, "391");
        assert_eq!(extract("17 × 23?", false).unwrap().text, "391");
        assert_eq!(extract("17 x 23?", false).unwrap().text, "391");
        assert_eq!(verify("1 / 0").reason, "zero");
        assert!(["syntax", "unsafe"].contains(&verify("__import__('os').system('id')").reason.as_str()));
        assert_eq!(verify("importo + 2").reason, "unsafe");
        let found = extract("Quanto fa 18 più 30? Rispondi soltanto con il numero.", false);
        assert_eq!(found.unwrap().text, "48");
        assert!(extract("def prezzo(n):\n    return n * 3 + 1\n\nQuanto restituisce prezzo(7)?", false).is_none());
        assert!(answer_matches("24", "24"));
        assert!(answer_matches("Il valore è 24.", "24"));
        assert!(!answer_matches("48", "24"));
        assert!(!answer_matches("", "24"));
    }

    #[test]
    fn several_operations_show_their_steps() {
        let r = verify("12 * 4 - 30 / 5");
        assert_eq!(r.text, "42");
        assert_eq!(r.shown, "Passaggi:\n- 12 × 4 = 48\n- 30 ÷ 5 = 6\n- 48 − 6 = 42\n\nRisultato: 42");
        assert_eq!(verify("6 * 7").shown, "42");
        assert_eq!(verify("2 - 5 * 3").shown, "Passaggi:\n- 5 × 3 = 15\n- 2 − 15 = -13\n\nRisultato: -13");
    }

    #[test]
    fn python_quirks_are_kept() {
        assert_eq!(text_of("10/0.1"), ("ok".into(), "1.0E+2".into()));
        assert_eq!(text_of("-1*0"), ("ok".into(), "-0".into()));
        assert_eq!(text_of("-2**2"), ("ok".into(), "-4".into()));
        assert_eq!(text_of("0.1**2"), ("ok".into(), "0.01".into()));
        assert_eq!(verify("5. + 1").value.unwrap().to_sci(), "6.0");
        for (input, reason) in [
            ("1\r+2", "syntax"), ("1\n+2", "syntax"), ("1\x0b+2", "syntax"), ("1\u{a0}+2", "syntax"),
            ("007+1", "syntax"), ("1.2.3", "syntax"), ("1+.", "syntax"), ("((1+2)", "syntax"),
            ("()", "unsafe"), ("2(3)", "unsafe"), ("2(*3)", "unsafe"), ("2(**3)", "unsafe"),
            ("(*3)", "syntax"), ("2(* *3)", "syntax"), ("...+1+2", "overflow"), ("2**-1", "overflow"),
            ("0**0+1", "overflow"), ("1e5", "syntax"), ("(1\n+2)", "ok"), ("1\x0c+2", "ok"),
            ("007.5+1", "ok"), ("2**3**2", "overflow"),
        ] {
            assert_eq!(verify(input).reason, reason, "{input:?}");
        }
    }

    #[test]
    fn signaling_nan_raises_like_python() {
        assert!(answer_matches_checked("24", "sNaN").is_err());
        assert_eq!(answer_matches_checked("nessun numero", "sNaN"), Ok(false));
    }
}
