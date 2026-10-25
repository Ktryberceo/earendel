//! `plistlib.loads` (CPython 3.12) for the DMG mount plists `hdiutil attach -plist` prints, and
//! for `platform.mac_ver()` (SystemVersion.plist).
//!
//! Binary (`bplist00`) parsing follows `_BinaryPlistParser` step by step: the trailer, the offset
//! table, objects read by reference with a memo (so a reference cycle yields the same container),
//! and every structural failure as `InvalidFileException("Invalid file")`. XML parsing follows
//! `_PlistParser`'s element handlers over a small well-formedness checker; documents expat would
//! reject are rejected (`ExpatError`), but expat's own message wording is not reproduced
//! (the callers print only "Installer: <message>" and exit 1).

use earendel_host::resident_model::io::PyExc;
use num_bigint::BigInt;
use std::cell::RefCell;
use std::rc::Rc;

pub type PyResult<T> = Result<T, PyExc>;

/// A plist value. Containers are shared (`Rc`) because a binary plist may reference one
/// container from several places, including from inside itself.
#[derive(Debug, Clone)]
pub enum PValue {
    None,
    Bool(bool),
    Int(BigInt),
    Real(f64),
    Str(String),
    Data(Vec<u8>),
    /// `datetime.datetime` as (year, month, day, hour, minute, second, microsecond).
    Date([i64; 7]),
    Uid(BigInt),
    Array(Rc<RefCell<Vec<PValue>>>),
    Dict(Rc<RefCell<Vec<(PValue, PValue)>>>),
}

fn invalid() -> PyExc {
    PyExc::new("InvalidFileException", "Invalid file")
}

impl PValue {
    fn hashable(&self) -> bool {
        !matches!(self, PValue::Array(_) | PValue::Dict(_))
    }

    fn num(&self) -> Option<f64> {
        use num_traits::ToPrimitive;
        match self {
            PValue::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
            PValue::Int(i) => i.to_f64(),
            PValue::Real(r) => Some(*r),
            _ => None,
        }
    }

    /// Python `==` between dict keys.
    pub fn key_eq(&self, other: &PValue) -> bool {
        match (self, other) {
            (PValue::Str(a), PValue::Str(b)) => a == b,
            (PValue::Data(a), PValue::Data(b)) => a == b,
            (PValue::None, PValue::None) => true,
            (PValue::Date(a), PValue::Date(b)) => a == b,
            (PValue::Uid(a), PValue::Uid(b)) => a == b,
            (PValue::Int(a), PValue::Int(b)) => a == b,
            (a, b) => match (a.num(), b.num()) {
                (Some(x), Some(y)) => {
                    if let (PValue::Int(i), PValue::Real(r)) | (PValue::Real(r), PValue::Int(i)) = (a, b) {
                        return r.is_finite() && r.fract() == 0.0 && format!("{r:.0}").parse::<BigInt>().ok().as_ref() == Some(i);
                    }
                    x == y
                }
                _ => false,
            },
        }
    }

    /// `d[key] = value` (the first equal key keeps its position).
    fn dict_set(pairs: &mut Vec<(PValue, PValue)>, key: PValue, value: PValue) {
        match pairs.iter_mut().find(|(k, _)| k.key_eq(&key)) {
            Some(slot) => slot.1 = value,
            None => pairs.push((key, value)),
        }
    }

    /// `d.get(key)` for a str key.
    pub fn get(&self, key: &str) -> Option<PValue> {
        match self {
            PValue::Dict(pairs) => {
                let wanted = PValue::Str(key.into());
                pairs.borrow().iter().find(|(k, _)| k.key_eq(&wanted)).map(|(_, v)| v.clone())
            }
            _ => None,
        }
    }

    /// `type(value).__name__`.
    pub fn type_name(&self) -> &'static str {
        match self {
            PValue::None => "NoneType",
            PValue::Bool(_) => "bool",
            PValue::Int(_) => "int",
            PValue::Real(_) => "float",
            PValue::Str(_) => "str",
            PValue::Data(_) => "bytes",
            PValue::Date(_) => "datetime.datetime",
            PValue::Uid(_) => "UID",
            PValue::Array(_) => "list",
            PValue::Dict(_) => "dict",
        }
    }

    /// `str(value)` (what `print` writes).
    pub fn py_str(&self) -> String {
        match self {
            PValue::Str(s) => s.clone(),
            PValue::Date(d) => date_str(d),
            other => other.py_repr(&mut Vec::new()),
        }
    }

    fn py_repr(&self, seen: &mut Vec<usize>) -> String {
        match self {
            PValue::None => "None".into(),
            PValue::Bool(true) => "True".into(),
            PValue::Bool(false) => "False".into(),
            PValue::Int(i) => i.to_string(),
            PValue::Real(r) => crate::py::float_repr(*r),
            PValue::Str(s) => crate::py::repr_str(s),
            PValue::Data(b) => bytes_repr(b),
            PValue::Date(d) => {
                let mut parts: Vec<String> = d[..5].iter().map(|v| v.to_string()).collect();
                if d[5] != 0 || d[6] != 0 {
                    parts.push(d[5].to_string());
                }
                if d[6] != 0 {
                    parts.push(d[6].to_string());
                }
                format!("datetime.datetime({})", parts.join(", "))
            }
            PValue::Uid(i) => format!("UID({i})"),
            PValue::Array(items) => {
                let id = Rc::as_ptr(items) as usize;
                if seen.contains(&id) {
                    return "[...]".into();
                }
                seen.push(id);
                let text = items.borrow().iter().map(|v| v.py_repr(seen)).collect::<Vec<_>>().join(", ");
                seen.pop();
                format!("[{text}]")
            }
            PValue::Dict(pairs) => {
                let id = Rc::as_ptr(pairs) as usize;
                if seen.contains(&id) {
                    return "{...}".into();
                }
                seen.push(id);
                let text = pairs.borrow().iter().map(|(k, v)| format!("{}: {}", k.py_repr(seen), v.py_repr(seen))).collect::<Vec<_>>().join(", ");
                seen.pop();
                format!("{{{text}}}")
            }
        }
    }
}

/// `repr(bytes)`.
pub fn bytes_repr(b: &[u8]) -> String {
    let quote = if b.contains(&b'\'') && !b.contains(&b'"') { '"' } else { '\'' };
    let mut out = String::from("b");
    out.push(quote);
    for &c in b {
        match c {
            b'\\' => out.push_str("\\\\"),
            b'\t' => out.push_str("\\t"),
            b'\n' => out.push_str("\\n"),
            b'\r' => out.push_str("\\r"),
            c if c as char == quote => {
                out.push('\\');
                out.push(c as char);
            }
            0x20..=0x7e => out.push(c as char),
            c => out.push_str(&format!("\\x{c:02x}")),
        }
    }
    out.push(quote);
    out
}

fn date_str(d: &[i64; 7]) -> String {
    let base = format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", d[0], d[1], d[2], d[3], d[4], d[5]);
    if d[6] != 0 {
        format!("{base}.{:06}", d[6])
    } else {
        base
    }
}

fn days_in_month(year: i64, month: i64) -> i64 {
    match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ if (year % 4 == 0 && year % 100 != 0) || year % 400 == 0 => 29,
        _ => 28,
    }
}

/// Days since 0001-01-01 (proleptic Gregorian, ordinal - 1).
fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let mut days = 0;
    let yy = y - 1;
    days += yy * 365 + yy / 4 - yy / 100 + yy / 400;
    for mm in 1..m {
        days += days_in_month(y, mm);
    }
    days + d - 1
}

fn civil_from_days(mut days: i64) -> (i64, i64, i64) {
    // 400-year cycles of 146097 days.
    let cycles = days.div_euclid(146097);
    days = days.rem_euclid(146097);
    let mut year = 1 + cycles * 400;
    loop {
        let len = if (year % 4 == 0 && year % 100 != 0) || year % 400 == 0 { 366 } else { 365 };
        if days < len {
            break;
        }
        days -= len;
        year += 1;
    }
    let mut month = 1;
    while days >= days_in_month(year, month) {
        days -= days_in_month(year, month);
        month += 1;
    }
    (year, month, days + 1)
}

/// `datetime(2001, 1, 1) + timedelta(seconds=f)`.
fn binary_date(f: f64) -> PyResult<[i64; 7]> {
    if !f.is_finite() {
        return Err(invalid());
    }
    // timedelta(seconds=f): rounded to microseconds, half to even.
    let micros = (f * 1e6).round_ties_even();
    if micros.abs() > 9.0e18 {
        return Err(invalid());
    }
    let micros = micros as i128;
    let base = i128::from(days_from_civil(2001, 1, 1)) * 86_400_000_000;
    let total = base + micros;
    let max = i128::from(days_from_civil(9999, 12, 31)) * 86_400_000_000 + 86_399_999_999;
    if total < 0 || total > max {
        return Err(invalid());
    }
    let days = (total / 86_400_000_000) as i64;
    let rest = (total % 86_400_000_000) as i64;
    let (y, m, d) = civil_from_days(days);
    Ok([y, m, d, rest / 3_600_000_000, rest / 60_000_000 % 60, rest / 1_000_000 % 60, rest % 1_000_000])
}

/// `plistlib.loads(data)`.
pub fn loads(data: &[u8]) -> PyResult<PValue> {
    let header = &data[..data.len().min(32)];
    if is_fmt_xml(header) {
        return xml::parse(data);
    }
    if header.starts_with(b"bplist00") {
        return Binary::parse(data);
    }
    Err(invalid())
}

fn is_fmt_xml(header: &[u8]) -> bool {
    let prefixes: [&str; 2] = ["<?xml", "<plist"];
    if prefixes.iter().any(|p| header.starts_with(p.as_bytes())) {
        return true;
    }
    for (bom, wide) in [(&[0xefu8, 0xbb, 0xbf][..], 0u8), (&[0xfe, 0xff][..], 1), (&[0xff, 0xfe][..], 2)] {
        if !header.starts_with(bom) {
            continue;
        }
        for p in prefixes {
            let mut prefix = bom.to_vec();
            for b in p.bytes() {
                match wide {
                    0 => prefix.push(b),
                    1 => prefix.extend([0, b]),
                    _ => prefix.extend([b, 0]),
                }
            }
            if header.len() >= prefix.len() && header[..prefix.len()] == prefix[..] {
                return true;
            }
        }
    }
    false
}

struct Binary<'a> {
    data: &'a [u8],
    pos: usize,
    ref_size: usize,
    offsets: Vec<u64>,
    objects: Vec<Option<PValue>>,
}

impl Binary<'_> {
    fn parse(data: &[u8]) -> PyResult<PValue> {
        if data.len() < 32 {
            return Err(invalid());
        }
        let trailer = &data[data.len() - 32..];
        let offset_size = trailer[6] as usize;
        let ref_size = trailer[7] as usize;
        let be = |s: &[u8]| s.iter().fold(0u128, |acc, b| (acc << 8) | u128::from(*b));
        let num_objects = be(&trailer[8..16]);
        let top_object = be(&trailer[16..24]);
        let table = be(&trailer[24..32]);
        let mut p = Binary { data, pos: 0, ref_size, offsets: vec![], objects: vec![] };
        // fp.seek(offset_table_offset): beyond i64 is OverflowError (→ InvalidFileException).
        if table > i64::MAX as u128 || num_objects > (1u128 << 40) {
            return Err(invalid());
        }
        p.pos = table as usize;
        p.offsets = p.read_ints(num_objects as usize, offset_size)?.into_iter().map(|v| u64::try_from(v).unwrap_or(u64::MAX)).collect();
        p.objects = vec![None; num_objects as usize];
        p.read_object(top_object)
    }

    fn take(&mut self, n: usize) -> &[u8] {
        let start = self.pos.min(self.data.len());
        let end = start.saturating_add(n).min(self.data.len());
        self.pos = start + (end - start);
        &self.data[start..end]
    }

    fn read(&mut self, size: usize) -> PyResult<Vec<u8>> {
        let got = self.take(size).to_vec();
        if got.len() != size {
            return Err(invalid());
        }
        Ok(got)
    }

    fn read_ints(&mut self, n: usize, size: usize) -> PyResult<Vec<u128>> {
        if size == 0 {
            // `_read(0)`, then InvalidFileException for a zero-width integer.
            return Err(invalid());
        }
        let total = n.checked_mul(size).ok_or_else(invalid)?;
        let data = self.read(total)?;
        if size > 16 {
            // int.from_bytes of wide offsets: values beyond u128 cannot be valid offsets.
            // Wider than u128: such an offset can never be read (Python fails when it seeks there).
            return Ok(data
                .chunks(size)
                .map(|c| if c[..size - 16].iter().all(|b| *b == 0) { c[size - 16..].iter().fold(0u128, |a, b| (a << 8) | u128::from(*b)) } else { u128::MAX })
                .collect());
        }
        Ok(data.chunks(size).map(|c| c.iter().fold(0u128, |a, b| (a << 8) | u128::from(*b))).collect())
    }

    fn get_size(&mut self, token_l: u8) -> PyResult<usize> {
        if token_l == 0xf {
            let m = *self.take(1).first().ok_or_else(invalid)? & 0x3;
            let s = 1usize << m;
            let raw = self.take(s).to_vec();
            if raw.len() != s {
                return Err(invalid());
            }
            let v = raw.iter().fold(0u128, |a, b| (a << 8) | u128::from(*b));
            return usize::try_from(v).map_err(|_| invalid());
        }
        Ok(token_l as usize)
    }

    fn read_object(&mut self, reference: u128) -> PyResult<PValue> {
        let index = usize::try_from(reference).map_err(|_| invalid())?;
        if index >= self.objects.len() {
            return Err(invalid());
        }
        if let Some(v) = &self.objects[index] {
            return Ok(v.clone());
        }
        self.pos = usize::try_from(self.offsets[index]).map_err(|_| invalid())?;
        let token = *self.take(1).first().ok_or_else(invalid)?;
        let (high, low) = (token & 0xf0, token & 0x0f);
        let result = match token {
            0x00 => PValue::None,
            0x08 => PValue::Bool(false),
            0x09 => PValue::Bool(true),
            0x0f => PValue::Data(vec![]),
            _ if high == 0x10 => {
                let raw = self.take(1usize << low).to_vec();
                let v = if low >= 3 { BigInt::from_signed_bytes_be(&raw) } else { BigInt::from_bytes_be(num_bigint::Sign::Plus, &raw) };
                PValue::Int(v)
            }
            0x22 => {
                let raw = self.take(4).to_vec();
                let raw: [u8; 4] = raw.try_into().map_err(|_| invalid())?;
                PValue::Real(f64::from(f32::from_be_bytes(raw)))
            }
            0x23 => {
                let raw = self.take(8).to_vec();
                let raw: [u8; 8] = raw.try_into().map_err(|_| invalid())?;
                PValue::Real(f64::from_be_bytes(raw))
            }
            0x33 => {
                let raw = self.take(8).to_vec();
                let raw: [u8; 8] = raw.try_into().map_err(|_| invalid())?;
                PValue::Date(binary_date(f64::from_be_bytes(raw))?)
            }
            _ if high == 0x40 => {
                let s = self.get_size(low)?;
                PValue::Data(self.read(s)?)
            }
            _ if high == 0x50 => {
                let s = self.get_size(low)?;
                let raw = self.read(s)?;
                if !raw.is_ascii() {
                    return Err(invalid());
                }
                PValue::Str(String::from_utf8(raw).map_err(|_| invalid())?)
            }
            _ if high == 0x60 => {
                let s = self.get_size(low)?.checked_mul(2).ok_or_else(invalid)?;
                let raw = self.read(s)?;
                let units: Vec<u16> = raw.chunks(2).map(|c| u16::from_be_bytes([c[0], c[1]])).collect();
                PValue::Str(String::from_utf16(&units).map_err(|_| invalid())?)
            }
            _ if high == 0x80 => {
                let raw = self.take(1 + low as usize).to_vec();
                PValue::Uid(BigInt::from_bytes_be(num_bigint::Sign::Plus, &raw))
            }
            _ if high == 0xa0 => {
                let s = self.get_size(low)?;
                let refs = self.read_ints(s, self.ref_size)?;
                let list = Rc::new(RefCell::new(Vec::new()));
                self.objects[index] = Some(PValue::Array(list.clone()));
                for r in refs {
                    let v = self.read_object(r)?;
                    list.borrow_mut().push(v);
                }
                PValue::Array(list)
            }
            _ if high == 0xd0 => {
                let s = self.get_size(low)?;
                let keys = self.read_ints(s, self.ref_size)?;
                let values = self.read_ints(s, self.ref_size)?;
                let dict = Rc::new(RefCell::new(Vec::new()));
                self.objects[index] = Some(PValue::Dict(dict.clone()));
                for (k, o) in keys.into_iter().zip(values) {
                    // `result[read(k)] = read(o)`: Python evaluates the value first.
                    let value = self.read_object(o)?;
                    let key = self.read_object(k)?;
                    if !key.hashable() {
                        return Err(invalid());
                    }
                    PValue::dict_set(&mut dict.borrow_mut(), key, value);
                }
                PValue::Dict(dict)
            }
            _ => return Err(invalid()),
        };
        self.objects[index] = Some(result.clone());
        Ok(result)
    }
}

mod xml {
    //! A well-formedness checker with `_PlistParser`'s handlers.

    use super::*;

    fn expat(message: &str, line: usize, column: usize) -> PyExc {
        PyExc::new("ExpatError", format!("{message}: line {line}, column {column}"))
    }

    enum Container {
        Array(Rc<RefCell<Vec<PValue>>>),
        Dict(Rc<RefCell<Vec<(PValue, PValue)>>>),
    }

    struct Handlers {
        stack: Vec<Container>,
        current_key: Option<String>,
        root: Option<PValue>,
        data: Vec<String>,
        line: usize,
    }

    impl Handlers {
        fn value_error(&self, message: String) -> PyExc {
            PyExc::new("ValueError", message)
        }

        fn add_object(&mut self, value: PValue) -> PyResult<()> {
            if let Some(key) = self.current_key.take() {
                match self.stack.last() {
                    Some(Container::Dict(d)) => PValue::dict_set(&mut d.borrow_mut(), PValue::Str(key), value),
                    None => return Err(PyExc::new("IndexError", "list index out of range")),
                    _ => return Err(self.value_error(format!("unexpected element at line {}", self.line))),
                }
            } else if self.stack.is_empty() {
                self.root = Some(value);
            } else {
                match self.stack.last() {
                    Some(Container::Array(a)) => a.borrow_mut().push(value),
                    _ => return Err(self.value_error(format!("unexpected element at line {}", self.line))),
                }
            }
            Ok(())
        }

        fn get_data(&mut self) -> String {
            let data = self.data.concat();
            self.data.clear();
            data
        }

        fn begin(&mut self, name: &str) -> PyResult<()> {
            self.data.clear();
            match name {
                "dict" => {
                    let d = Rc::new(RefCell::new(Vec::new()));
                    self.add_object(PValue::Dict(d.clone()))?;
                    self.stack.push(Container::Dict(d));
                }
                "array" => {
                    let a = Rc::new(RefCell::new(Vec::new()));
                    self.add_object(PValue::Array(a.clone()))?;
                    self.stack.push(Container::Array(a));
                }
                _ => {}
            }
            Ok(())
        }

        fn end(&mut self, name: &str) -> PyResult<()> {
            match name {
                "dict" => {
                    if let Some(k) = self.current_key.as_ref().filter(|k| !k.is_empty()) {
                        return Err(self.value_error(format!("missing value for key '{k}' at line {}", self.line)));
                    }
                    self.pop()?;
                }
                "key" => {
                    if self.current_key.as_ref().is_some_and(|k| !k.is_empty()) {
                        return Err(self.value_error(format!("unexpected key at line {}", self.line)));
                    }
                    match self.stack.last() {
                        None => return Err(PyExc::new("IndexError", "list index out of range")),
                        Some(Container::Dict(_)) => {}
                        Some(_) => return Err(self.value_error(format!("unexpected key at line {}", self.line))),
                    }
                    self.current_key = Some(self.get_data());
                }
                "array" => self.pop()?,
                "true" => self.add_object(PValue::Bool(true))?,
                "false" => self.add_object(PValue::Bool(false))?,
                "integer" => {
                    let raw = self.get_data();
                    let value = if raw.starts_with("0x") || raw.starts_with("0X") { int_base(&raw[2..], 16, &raw)? } else { int_base(&raw, 10, &raw)? };
                    self.add_object(PValue::Int(value))?;
                }
                "real" => {
                    let raw = self.get_data();
                    let value = py_float(&raw)?;
                    self.add_object(PValue::Real(value))?;
                }
                "string" => {
                    let raw = self.get_data();
                    self.add_object(PValue::Str(raw))?;
                }
                "data" => {
                    let raw = self.get_data();
                    let value = a2b_base64(&raw)?;
                    self.add_object(PValue::Data(value))?;
                }
                "date" => {
                    let raw = self.get_data();
                    let value = date_from_string(&raw)?;
                    self.add_object(PValue::Date(value))?;
                }
                _ => {}
            }
            Ok(())
        }

        fn pop(&mut self) -> PyResult<()> {
            match self.stack.pop() {
                Some(_) => Ok(()),
                None => Err(PyExc::new("IndexError", "pop from empty list")),
            }
        }
    }

    /// `int(text, base)` (whitespace, sign, underscores between digits).
    fn int_base(digits: &str, base: u32, raw: &str) -> PyResult<BigInt> {
        let bad = || PyExc::new("ValueError", format!("invalid literal for int() with base {base}: {}", crate::py::repr_str(raw)));
        let s = if base == 16 { digits } else { pycompat::text::strip(digits) };
        let (neg, body) = match s.as_bytes().first() {
            Some(b'-') => (true, &s[1..]),
            Some(b'+') => (false, &s[1..]),
            _ => (false, s),
        };
        if body.is_empty() || body.starts_with('_') || body.ends_with('_') || body.contains("__") {
            return Err(bad());
        }
        let clean: String = body.chars().filter(|c| *c != '_').collect();
        let mut value = BigInt::from(0);
        for c in clean.chars() {
            let d = c.to_digit(base).or_else(|| if base == 10 { pycompat::text::is_decimal(c).then(|| decimal_value(c)) } else { None }).ok_or_else(bad)?;
            value = value * base + d;
        }
        if base == 10 && clean.len() > 4300 {
            return Err(PyExc::new("ValueError", "Exceeds the limit (4300 digits) for integer string conversion"));
        }
        Ok(if neg { -value } else { value })
    }

    fn decimal_value(c: char) -> u32 {
        let mut code = c as u32;
        let mut run = 0;
        while code > 0 && char::from_u32(code - 1).is_some_and(pycompat::text::is_decimal) {
            run += 1;
            code -= 1;
        }
        run % 10
    }

    /// `float(text)`.
    fn py_float(raw: &str) -> PyResult<f64> {
        let bad = || PyExc::new("ValueError", format!("could not convert string to float: {}", crate::py::repr_str(raw)));
        let s = pycompat::text::strip(raw);
        let lower = s.to_ascii_lowercase();
        let (sign, rest) = match lower.as_bytes().first() {
            Some(b'-') => (-1.0, &lower[1..]),
            Some(b'+') => (1.0, &lower[1..]),
            _ => (1.0, lower.as_str()),
        };
        match rest {
            "inf" | "infinity" => return Ok(sign * f64::INFINITY),
            "nan" => return Ok(f64::NAN.copysign(sign)),
            _ => {}
        }
        if rest.is_empty() || rest.starts_with('_') || rest.ends_with('_') || rest.contains("__") || !rest.chars().all(|c| c.is_ascii_digit() || "._e+-".contains(c)) {
            return Err(bad());
        }
        let parts_ok = rest.split(['.', 'e', '+', '-']).all(|p| !p.starts_with('_') && !p.ends_with('_'));
        if !parts_ok {
            return Err(bad());
        }
        let clean: String = rest.chars().filter(|c| *c != '_').collect();
        if !clean.chars().next().is_some_and(|c| c.is_ascii_digit() || c == '.') {
            return Err(bad());
        }
        clean.parse::<f64>().map(|v| sign * v).map_err(|_| bad())
    }

    /// `binascii.a2b_base64(data)` in non-strict mode (CPython 3.12 `binascii.c`).
    fn a2b_base64(text: &str) -> PyResult<Vec<u8>> {
        let error = |m: &str| PyExc::new("Error", m.to_string());
        let mut out = Vec::new();
        let mut quad_pos = 0u32;
        let mut left_char = 0u32;
        let mut pads = 0u32;
        for &c in text.as_bytes() {
            if c == b'=' {
                // `=` may only end a quad after at least two data characters.
                if quad_pos >= 2 {
                    pads += 1;
                    if quad_pos + pads >= 4 {
                        return Ok(out);
                    }
                }
                continue;
            }
            let v = match c {
                b'A'..=b'Z' => c - b'A',
                b'a'..=b'z' => c - b'a' + 26,
                b'0'..=b'9' => c - b'0' + 52,
                b'+' => 62,
                b'/' => 63,
                _ => continue,
            } as u32;
            pads = 0;
            match quad_pos {
                0 => {
                    quad_pos = 1;
                    left_char = v;
                }
                1 => {
                    quad_pos = 2;
                    out.push(((left_char << 2) | (v >> 4)) as u8);
                    left_char = v & 0x0f;
                }
                2 => {
                    quad_pos = 3;
                    out.push(((left_char << 4) | (v >> 2)) as u8);
                    left_char = v & 0x03;
                }
                _ => {
                    quad_pos = 0;
                    out.push(((left_char << 6) | v) as u8);
                    left_char = 0;
                }
            }
        }
        if quad_pos != 0 {
            if quad_pos == 1 {
                let count = text.bytes().filter(|c| c.is_ascii_alphanumeric() || *c == b'+' || *c == b'/').count();
                return Err(error(&format!(
                    "Invalid base64-encoded string: number of data characters ({count}) cannot be 1 more than a multiple of 4"
                )));
            }
            return Err(error("Incorrect padding"));
        }
        Ok(out)
    }

    fn date_from_string(s: &str) -> PyResult<[i64; 7]> {
        let re = pycompat::pyre!(
            r"(?P<year>\d\d\d\d)(?:-(?P<month>\d\d)(?:-(?P<day>\d\d)(?:T(?P<hour>\d\d)(?::(?P<minute>\d\d)(?::(?P<second>\d\d))?)?)?)?)?Z",
            pycompat::re::A
        );
        let Some(m) = re.match_(s) else {
            return Err(PyExc::new("AttributeError", "'NoneType' object has no attribute 'groupdict'"));
        };
        let mut values: Vec<i64> = Vec::new();
        for name in ["year", "month", "day", "hour", "minute", "second"] {
            match m.name(name) {
                Some(v) => values.push(v.parse().unwrap_or(0)),
                None => break,
            }
        }
        let missing = |name: &str, pos: usize| PyExc::new("TypeError", format!("function missing required argument '{name}' (pos {pos})"));
        if values.len() < 2 {
            return Err(missing("month", 2));
        }
        if values.len() < 3 {
            return Err(missing("day", 3));
        }
        let (y, mo, d) = (values[0], values[1], values[2]);
        if !(1..=9999).contains(&y) {
            return Err(PyExc::new("ValueError", format!("year {y} is out of range")));
        }
        if !(1..=12).contains(&mo) {
            return Err(PyExc::new("ValueError", "month must be in 1..12"));
        }
        if d < 1 || d > days_in_month(y, mo) {
            return Err(PyExc::new("ValueError", "day is out of range for month"));
        }
        let get = |i: usize| values.get(i).copied().unwrap_or(0);
        let (h, mi, se) = (get(3), get(4), get(5));
        if !(0..=23).contains(&h) {
            return Err(PyExc::new("ValueError", "hour must be in 0..23"));
        }
        if !(0..=59).contains(&mi) {
            return Err(PyExc::new("ValueError", "minute must be in 0..59"));
        }
        if !(0..=59).contains(&se) {
            return Err(PyExc::new("ValueError", "second must be in 0..59"));
        }
        Ok([y, mo, d, h, mi, se, 0])
    }

    fn decode_entities(raw: &str, line: usize) -> PyResult<String> {
        let mut out = String::new();
        let mut rest = raw;
        while let Some(i) = rest.find('&') {
            out.push_str(&rest[..i]);
            let tail = &rest[i + 1..];
            let Some(end) = tail.find(';') else { return Err(expat("not well-formed (invalid token)", line, 0)) };
            let name = &tail[..end];
            let ch = match name {
                "lt" => '<',
                "gt" => '>',
                "amp" => '&',
                "quot" => '"',
                "apos" => '\'',
                _ if name.starts_with("#x") => u32::from_str_radix(&name[2..], 16).ok().and_then(char::from_u32).ok_or_else(|| expat("reference to invalid character number", line, 0))?,
                _ if name.starts_with('#') => name[1..].parse::<u32>().ok().and_then(char::from_u32).ok_or_else(|| expat("reference to invalid character number", line, 0))?,
                _ => return Err(expat("undefined entity", line, 0)),
            };
            out.push(ch);
            rest = &tail[end + 1..];
        }
        out.push_str(rest);
        Ok(out)
    }

    fn is_name_char(c: char) -> bool {
        c.is_alphanumeric() || matches!(c, '_' | ':' | '-' | '.') || (c as u32) >= 0x80
    }

    /// XML 1.0 `Char`: what expat accepts in a document.
    fn xml_char(c: char) -> bool {
        matches!(c, '\t' | '\n' | '\r') || ((c as u32) >= 0x20 && !matches!(c as u32, 0xfffe | 0xffff))
    }

    /// The document text up to the first byte or character expat refuses, and whether it was cut
    /// there (expat reports "not well-formed (invalid token)" when it reaches that point, after
    /// the handlers for everything before it ran).
    fn decode(data: &[u8]) -> (String, bool) {
        let (text, mut cut) = if let Some(rest) = data.strip_prefix(&[0xef, 0xbb, 0xbf]) {
            match std::str::from_utf8(rest) {
                Ok(t) => (t.to_string(), false),
                Err(e) => (String::from_utf8_lossy(&rest[..e.valid_up_to()]).into_owned(), true),
            }
        } else if data.starts_with(&[0xfe, 0xff]) || data.starts_with(&[0xff, 0xfe]) {
            let big = data[0] == 0xfe;
            let units: Vec<u16> = data[2..].chunks(2).filter(|c| c.len() == 2).map(|c| if big { u16::from_be_bytes([c[0], c[1]]) } else { u16::from_le_bytes([c[0], c[1]]) }).collect();
            let mut out = String::new();
            let mut cut = data.len() % 2 == 1;
            for r in char::decode_utf16(units) {
                match r {
                    Ok(c) => out.push(c),
                    Err(_) => {
                        cut = true;
                        break;
                    }
                }
            }
            (out, cut)
        } else {
            match std::str::from_utf8(data) {
                Ok(t) => (t.to_string(), false),
                Err(e) => (String::from_utf8_lossy(&data[..e.valid_up_to()]).into_owned(), true),
            }
        };
        let mut text = text;
        if let Some(i) = text.char_indices().find(|(_, c)| !xml_char(*c)).map(|(i, _)| i) {
            text.truncate(i);
            cut = true;
        }
        (text, cut)
    }

    fn is_name_start(c: char) -> bool {
        c.is_alphabetic() || c == '_' || c == ':' || (c as u32) >= 0x80
    }

    /// `<?xml …?>`: version (required), encoding, standalone, as expat checks them.
    fn xml_decl_ok(body: &str) -> bool {
        let s: Vec<char> = body.chars().collect();
        let mut i = 0;
        let ws = |i: &mut usize| {
            let start = *i;
            while *i < s.len() && matches!(s[*i], ' ' | '\t' | '\n' | '\r') {
                *i += 1;
            }
            *i > start
        };
        let mut seen: Vec<String> = Vec::new();
        loop {
            let had_space = ws(&mut i);
            if i >= s.len() {
                break;
            }
            if !had_space {
                return false;
            }
            let start = i;
            while i < s.len() && s[i].is_ascii_alphabetic() {
                i += 1;
            }
            let name: String = s[start..i].iter().collect();
            ws(&mut i);
            if s.get(i) != Some(&'=') {
                return false;
            }
            i += 1;
            ws(&mut i);
            let Some(&q) = s.get(i).filter(|c| **c == '"' || **c == '\'') else { return false };
            let Some(end) = (i + 1..s.len()).find(|&k| s[k] == q) else { return false };
            let value: String = s[i + 1..end].iter().collect();
            i = end + 1;
            let expected = match seen.len() {
                0 => "version",
                _ => "",
            };
            let ok = match name.as_str() {
                "version" => expected == "version" && !value.is_empty() && value.chars().all(|c| c.is_ascii_alphanumeric() || "_.:-".contains(c)),
                "encoding" => {
                    seen.iter().all(|n| n == "version")
                        && value.chars().next().is_some_and(|c| c.is_ascii_alphabetic())
                        && value.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))
                        && matches!(value.to_ascii_lowercase().as_str(), "utf-8" | "utf8" | "us-ascii" | "iso-8859-1" | "utf-16")
                }
                "standalone" => !seen.is_empty() && !seen.iter().any(|n| n == "standalone") && (value == "yes" || value == "no"),
                _ => false,
            };
            if !ok {
                return false;
            }
            seen.push(name);
        }
        seen.first().map(String::as_str) == Some("version")
    }

    /// `<!DOCTYPE` S Name (S ExternalID)? S? ('[' … ']' S?)? '>' (the part after `<!DOCTYPE`).
    fn doctype_ok(body: &[char]) -> bool {
        let mut i = 0;
        let ws = |i: &mut usize| {
            let start = *i;
            while *i < body.len() && matches!(body[*i], ' ' | '\t' | '\n' | '\r') {
                *i += 1;
            }
            *i > start
        };
        if !ws(&mut i) || !body.get(i).is_some_and(|c| is_name_start(*c)) {
            return false;
        }
        while i < body.len() && is_name_char(body[i]) {
            i += 1;
        }
        let literal = |i: &mut usize, pubid: bool| -> bool {
            let Some(&q) = body.get(*i).filter(|c| **c == '"' || **c == '\'') else { return false };
            let Some(end) = (*i + 1..body.len()).find(|&k| body[k] == q) else { return false };
            if pubid && !body[*i + 1..end].iter().all(|c| c.is_ascii_alphanumeric() || " \r\n-'()+,./:=?;!*#@$_%".contains(*c)) {
                return false;
            }
            *i = end + 1;
            true
        };
        let had = ws(&mut i);
        let rest: String = body[i..].iter().take(6).collect();
        if had && (rest == "PUBLIC" || rest == "SYSTEM") {
            i += 6;
            if !ws(&mut i) {
                return false;
            }
            if rest == "PUBLIC" && (!literal(&mut i, true) || !ws(&mut i)) {
                return false;
            }
            if !literal(&mut i, false) {
                return false;
            }
            ws(&mut i);
        }
        if body.get(i) == Some(&'[') {
            // Internal subset: entity declarations are refused before this check matters.
            let Some(end) = (i..body.len()).rfind(|&k| body[k] == ']') else { return false };
            i = end + 1;
            ws(&mut i);
        }
        i == body.len()
    }

    pub fn parse(data: &[u8]) -> PyResult<PValue> {
        let (text, cut) = decode(data);
        match parse_text(&text) {
            Err(e) if !cut || e.kind() != "ExpatError" => Err(e),
            Ok(v) if !cut => Ok(v),
            _ => Err(expat("not well-formed (invalid token)", 1, 0)),
        }
    }

    fn parse_text(text: &str) -> PyResult<PValue> {
        let s: Vec<char> = text.chars().collect();
        let mut h = Handlers { stack: vec![], current_key: None, root: None, data: vec![], line: 1 };
        let mut open: Vec<String> = Vec::new();
        let mut i = 0usize;
        let mut line = 1usize;
        let mut seen_root = false;
        let mut root_closed = false;
        let starts = |i: usize, lit: &str| lit.chars().enumerate().all(|(k, c)| s.get(i + k) == Some(&c));
        let advance = |from: usize, to: usize, line: &mut usize| {
            *line += s[from..to.min(s.len())].iter().filter(|c| **c == '\n').count();
        };
        let wf = |line: usize| expat("not well-formed (invalid token)", line, 0);
        while i < s.len() {
            if s[i] == '<' {
                if starts(i, "<?") {
                    let Some(end) = (i..s.len()).find(|&k| starts(k, "?>")) else { return Err(expat("unclosed token", line, 0)) };
                    let inner: String = s[i + 2..end].iter().collect();
                    let target: String = inner.chars().take_while(|c| is_name_char(*c)).collect();
                    if target.is_empty() || !target.chars().next().is_some_and(is_name_start) {
                        return Err(wf(line));
                    }
                    let after = &inner[target.len()..];
                    if !after.is_empty() && !after.starts_with([' ', '\t', '\n', '\r']) {
                        return Err(wf(line));
                    }
                    if target.eq_ignore_ascii_case("xml") {
                        if i != 0 || target != "xml" {
                            return Err(expat("XML or text declaration not at start of entity", line, 0));
                        }
                        if !xml_decl_ok(after) {
                            return Err(expat("XML declaration not well-formed", line, 0));
                        }
                    }
                    advance(i, end, &mut line);
                    i = end + 2;
                    continue;
                }
                if starts(i, "<!--") {
                    let Some(end) = (i + 4..s.len()).find(|&k| starts(k, "-->")) else { return Err(expat("unclosed token", line, 0)) };
                    advance(i, end, &mut line);
                    i = end + 3;
                    continue;
                }
                if starts(i, "<![CDATA[") {
                    if open.is_empty() {
                        return Err(wf(line));
                    }
                    let Some(end) = (i + 9..s.len()).find(|&k| starts(k, "]]>")) else { return Err(expat("unclosed CDATA section", line, 0)) };
                    h.data.push(s[i + 9..end].iter().collect());
                    advance(i, end, &mut line);
                    i = end + 3;
                    continue;
                }
                if starts(i, "<!DOCTYPE") {
                    if seen_root {
                        return Err(wf(line));
                    }
                    // Internal subset: entity declarations are refused by the handler.
                    let mut k = i + 9;
                    let mut depth = 0i32;
                    let mut quote: Option<char> = None;
                    while k < s.len() {
                        let c = s[k];
                        if let Some(q) = quote {
                            if c == q {
                                quote = None;
                            }
                        } else if c == '"' || c == '\'' {
                            quote = Some(c);
                        } else if c == '[' {
                            depth += 1;
                        } else if c == ']' {
                            depth -= 1;
                        } else if c == '>' && depth <= 0 {
                            break;
                        } else if depth > 0 && starts(k, "<!ENTITY") {
                            return Err(PyExc::new("InvalidFileException", "XML entity declarations are not supported in plist files"));
                        }
                        k += 1;
                    }
                    if k >= s.len() {
                        return Err(expat("unclosed token", line, 0));
                    }
                    if !doctype_ok(&s[i + 9..k]) {
                        return Err(expat("syntax error", line, 0));
                    }
                    advance(i, k, &mut line);
                    i = k + 1;
                    continue;
                }
                if starts(i, "</") {
                    let mut k = i + 2;
                    while k < s.len() && is_name_char(s[k]) {
                        k += 1;
                    }
                    let name: String = s[i + 2..k].iter().collect();
                    while k < s.len() && s[k].is_whitespace() {
                        k += 1;
                    }
                    if s.get(k) != Some(&'>') || name.is_empty() {
                        return Err(wf(line));
                    }
                    if open.pop().as_deref() != Some(name.as_str()) {
                        return Err(expat("mismatched tag", line, 0));
                    }
                    h.line = line;
                    h.end(&name)?;
                    advance(i, k, &mut line);
                    i = k + 1;
                    if open.is_empty() {
                        root_closed = true;
                    }
                    continue;
                }
                // start tag
                if root_closed {
                    return Err(expat("junk after document element", line, 0));
                }
                let mut k = i + 1;
                while k < s.len() && is_name_char(s[k]) {
                    k += 1;
                }
                let name: String = s[i + 1..k].iter().collect();
                if name.is_empty() || name.starts_with(|c: char| c.is_ascii_digit() || c == '-' || c == '.') {
                    return Err(wf(line));
                }
                // attributes
                let mut empty = false;
                loop {
                    while k < s.len() && s[k].is_whitespace() {
                        k += 1;
                    }
                    match s.get(k) {
                        Some('>') => break,
                        Some('/') if s.get(k + 1) == Some(&'>') => {
                            empty = true;
                            k += 1;
                            break;
                        }
                        Some(c) if is_name_char(*c) => {
                            while k < s.len() && is_name_char(s[k]) {
                                k += 1;
                            }
                            while k < s.len() && s[k].is_whitespace() {
                                k += 1;
                            }
                            if s.get(k) != Some(&'=') {
                                return Err(wf(line));
                            }
                            k += 1;
                            while k < s.len() && s[k].is_whitespace() {
                                k += 1;
                            }
                            let Some(&q) = s.get(k).filter(|c| **c == '"' || **c == '\'') else { return Err(wf(line)) };
                            let Some(end) = (k + 1..s.len()).find(|&j| s[j] == q) else { return Err(expat("unclosed token", line, 0)) };
                            if s[k + 1..end].contains(&'<') {
                                return Err(wf(line));
                            }
                            k = end + 1;
                        }
                        None => return Err(expat("unclosed token", line, 0)),
                        _ => return Err(wf(line)),
                    }
                }
                seen_root = true;
                h.line = line;
                h.begin(&name)?;
                if empty {
                    h.end(&name)?;
                    if open.is_empty() {
                        root_closed = true;
                    }
                } else {
                    open.push(name);
                }
                advance(i, k, &mut line);
                i = k + 1;
                continue;
            }
            // character data
            let end = (i..s.len()).find(|&k| s[k] == '<').unwrap_or(s.len());
            let raw: String = s[i..end].iter().collect();
            if open.is_empty() {
                if !raw.chars().all(char::is_whitespace) {
                    return Err(if root_closed { expat("junk after document element", line, 0) } else { wf(line) });
                }
            } else {
                let text = decode_entities(&raw.replace("\r\n", "\n").replace('\r', "\n"), line)?;
                h.data.push(text);
            }
            advance(i, end, &mut line);
            i = end;
        }
        if !seen_root {
            return Err(expat("no element found", line, 0));
        }
        if !open.is_empty() {
            return Err(expat("no element found", line, 0));
        }
        Ok(h.root.unwrap_or(PValue::None))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn xml_and_binary_mount_plists_parse() {
        let xml = b"<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n<plist version=\"1.0\">\n<dict>\n\t<key>system-entities</key>\n\t<array>\n\t\t<dict>\n\t\t\t<key>mount-point</key>\n\t\t\t<string>/Volumes/Test &amp; Co</string>\n\t\t</dict>\n\t</array>\n</dict>\n</plist>\n";
        let v = loads(xml).unwrap();
        let PValue::Array(items) = v.get("system-entities").unwrap() else { panic!() };
        assert_eq!(items.borrow()[0].get("mount-point").unwrap().py_str(), "/Volumes/Test & Co");
        assert!(matches!(loads(b"nonsense"), Err(e) if e.message == "Invalid file"));
    }

    #[test]
    fn binary_dates_count_from_2001() {
        assert_eq!(date_str(&binary_date(0.0).unwrap()), "2001-01-01 00:00:00");
        assert_eq!(date_str(&binary_date(86400.5).unwrap()), "2001-01-02 00:00:00.500000");
    }
}
