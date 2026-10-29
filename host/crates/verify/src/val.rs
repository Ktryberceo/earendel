//! Python value helpers the runner needs on top of [`Val`]: `json.dumps(indent=2)`, exact numeric
//! comparison (`1 < 1.5`, ints of any size), `dict.get` with Python's errors, membership in a
//! `set` (unhashable values raise `TypeError`) and the report's `number()` filter.

use earendel_data::pyjson::{self, Val};
use earendel_host::resident_model::io::{PyExc, PyResult};
use num_bigint::BigInt;
use num_traits::{Signed, ToPrimitive, Zero};
use std::cmp::Ordering;

pub fn s(text: &str) -> Val {
    Val::Str(text.to_string())
}

pub fn int(v: i64) -> Val {
    Val::Int(BigInt::from(v))
}

pub fn dict(pairs: Vec<(&str, Val)>) -> Val {
    Val::dict(pairs)
}

pub fn type_name(v: &Val) -> &'static str {
    earendel_host::resident_model::io::val_type(v)
}

/// `value.get(key)` (`None` when missing); `AttributeError` when `value` is not a dict.
pub fn get(value: &Val, key: &str) -> PyResult<Val> {
    match value {
        Val::Dict(pairs) => Ok(pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone()).unwrap_or(Val::Null)),
        other => Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", type_name(other)))),
    }
}

/// `value.get(key, default)`.
pub fn get_or(value: &Val, key: &str, default: Val) -> PyResult<Val> {
    match value {
        Val::Dict(pairs) => Ok(pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone()).unwrap_or(default)),
        other => Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'get'", type_name(other)))),
    }
}

/// `value[key]` on a dict: `KeyError` when missing, `TypeError` for other types.
pub fn item(value: &Val, key: &str) -> PyResult<Val> {
    match value {
        Val::Dict(pairs) => {
            pairs.iter().find(|(k, _)| k == key).map(|(_, v)| v.clone()).ok_or_else(|| PyExc::new("KeyError", format!("'{key}'")))
        }
        Val::Null => Err(PyExc::new("TypeError", "'NoneType' object is not subscriptable")),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not subscriptable", type_name(other)))),
    }
}

/// `value.items()`.
pub fn items(value: &Val) -> PyResult<Vec<(String, Val)>> {
    match value {
        Val::Dict(pairs) => Ok(pairs.clone()),
        other => Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'items'", type_name(other)))),
    }
}

/// `for x in value` for the values JSON can hold: a list's items, a dict's keys, a str's chars.
pub fn iterate(value: &Val) -> PyResult<Vec<Val>> {
    match value {
        Val::List(items) => Ok(items.clone()),
        Val::Dict(pairs) => Ok(pairs.iter().map(|(k, _)| Val::Str(k.clone())).collect()),
        Val::Str(text) => Ok(text.chars().map(|c| Val::Str(c.to_string())).collect()),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not iterable", type_name(other)))),
    }
}

/// `value[:n]` for a list or str (other types raise as Python does).
pub fn head(value: &Val, n: usize) -> PyResult<Val> {
    match value {
        Val::List(items) => Ok(Val::List(items.iter().take(n).cloned().collect())),
        Val::Str(text) => Ok(Val::Str(text.chars().take(n).collect())),
        // 3.12: slices are hashable, so a dict lookup of one is a KeyError.
        Val::Dict(_) => Err(PyExc::new("KeyError", format!("slice(None, {n}, None)"))),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not subscriptable", type_name(other)))),
    }
}

/// `value in {str, ...}` (a set): an unhashable value raises `TypeError`.
pub fn in_set(value: &Val, members: &[&str]) -> PyResult<bool> {
    match value {
        Val::List(_) => Err(PyExc::new("TypeError", "unhashable type: 'list'")),
        Val::Dict(_) => Err(PyExc::new("TypeError", "unhashable type: 'dict'")),
        Val::Str(text) => Ok(members.contains(&text.as_str())),
        _ => Ok(false),
    }
}

/// `value in (str, ...)` (a tuple or list of str): equality only, never hashing.
pub fn in_tuple(value: &Val, members: &[&str]) -> bool {
    matches!(value, Val::Str(text) if members.contains(&text.as_str()))
}

/// A Python number as an exact dyadic rational `num / 2**shift` (bool counts as int).
pub fn exact(v: &Val) -> Option<(BigInt, u32)> {
    match v {
        Val::Bool(b) => Some((BigInt::from(*b as i64), 0)),
        Val::Int(i) => Some((i.clone(), 0)),
        Val::Float(f) if f.is_finite() => {
            if *f == 0.0 {
                return Some((BigInt::zero(), 0));
            }
            let bits = f.to_bits();
            let negative = bits >> 63 == 1;
            let exponent = ((bits >> 52) & 0x7ff) as i64;
            let fraction = bits & ((1u64 << 52) - 1);
            let (mut mantissa, mut exp) = if exponent == 0 { (fraction, -1074) } else { (fraction | (1u64 << 52), exponent - 1075) };
            while mantissa & 1 == 0 && exp < 0 {
                mantissa >>= 1;
                exp += 1;
            }
            let mut num = BigInt::from(mantissa);
            if exp >= 0 {
                num <<= exp as usize;
                exp = 0;
            }
            if negative {
                num = -num;
            }
            Some((num, (-exp) as u32))
        }
        _ => None,
    }
}

fn is_number(v: &Val) -> bool {
    matches!(v, Val::Bool(_) | Val::Int(_) | Val::Float(_))
}

/// `a < b` style comparison of two Python numbers (exact, as CPython compares int with float).
/// `TypeError` for anything that is not a number; NaN compares as unordered (`None`).
pub fn compare(a: &Val, b: &Val) -> PyResult<Option<Ordering>> {
    if !is_number(a) || !is_number(b) {
        return Err(PyExc::new(
            "TypeError",
            format!("'<' not supported between instances of '{}' and '{}'", type_name(a), type_name(b)),
        ));
    }
    let inf = |v: &Val| match v {
        Val::Float(f) if !f.is_finite() => Some(*f),
        _ => None,
    };
    match (inf(a), inf(b)) {
        (Some(x), Some(y)) => return Ok(x.partial_cmp(&y)),
        (Some(x), None) => return Ok(if x.is_nan() { None } else if x > 0.0 { Some(Ordering::Greater) } else { Some(Ordering::Less) }),
        (None, Some(y)) => return Ok(if y.is_nan() { None } else if y > 0.0 { Some(Ordering::Less) } else { Some(Ordering::Greater) }),
        _ => {}
    }
    let (an, ash) = exact(a).unwrap();
    let (bn, bsh) = exact(b).unwrap();
    Ok(Some((an << bsh as usize).cmp(&(bn << ash as usize))))
}

/// `int / 2**shift` correctly rounded to the nearest float (ties to even), as `int / int`.
pub fn ratio_to_f64(num: &BigInt, shift: u32) -> PyResult<f64> {
    let negative = num.is_negative();
    let magnitude = num.abs().to_biguint().unwrap();
    let bits = magnitude.bits();
    let value = if bits <= 53 {
        magnitude.to_u64().unwrap() as f64 * 2f64.powi(-(shift as i32))
    } else {
        let drop = bits - 54;
        let top = (&magnitude >> drop as usize).to_u64().unwrap(); // 54 bits
        let sticky = !(&magnitude & ((num_bigint::BigUint::from(1u8) << drop as usize) - 1u8)).is_zero();
        let mut mantissa = top >> 1;
        let half = top & 1 == 1;
        if half && (sticky || mantissa & 1 == 1) {
            mantissa += 1;
        }
        let exp = drop as i64 + 1 - shift as i64;
        if exp > 1023 {
            return Err(PyExc::new("OverflowError", "integer division result too large for a float"));
        }
        // Two steps keep every factor a normal power of two.
        mantissa as f64 * 2f64.powi((exp / 2) as i32) * 2f64.powi((exp - exp / 2) as i32)
    };
    Ok(if negative { -value } else { value })
}

/// `float(v)` for a Python number (`OverflowError` for ints beyond the float range).
pub fn to_float(v: &Val) -> PyResult<f64> {
    match v {
        Val::Float(f) => Ok(*f),
        Val::Bool(b) => Ok(*b as i64 as f64),
        Val::Int(i) => {
            let f = ratio_to_f64(i, 0).map_err(|_| PyExc::new("OverflowError", "int too large to convert to float"))?;
            if f.is_infinite() {
                return Err(PyExc::new("OverflowError", "int too large to convert to float"));
            }
            Ok(f)
        }
        other => Err(PyExc::new("TypeError", format!("must be real number, not {}", type_name(other)))),
    }
}

/// The report's `number(value)`: `type(value) in (int, float) and math.isfinite(value) and
/// 0 <= value < 1e18`, else None. `math.isfinite` of an int beyond the float range raises.
pub fn number(value: &Val) -> PyResult<Val> {
    match value {
        Val::Int(i) => {
            to_float(value)?;
            let keep = !i.is_negative() && *i < BigInt::from(1_000_000_000_000_000_000i64);
            Ok(if keep { value.clone() } else { Val::Null })
        }
        Val::Float(f) => Ok(if f.is_finite() && *f >= 0.0 && *f < 1e18 { value.clone() } else { Val::Null }),
        _ => Ok(Val::Null),
    }
}

/// `round(x, n)` for a float (correctly rounded decimal, ties to even on the exact value).
pub fn round_to(x: f64, digits: usize) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{x:.digits$}").parse().unwrap_or(x)
}

/// `json.dumps(value, indent=n)` with Python's defaults (`ensure_ascii`, float repr, NaN).
pub fn dumps_indent(value: &Val, indent: usize) -> String {
    let mut out = String::new();
    write(&mut out, value, indent, 0);
    out
}

/// `json.dumps(value)` (separators `', '` and `': '`).
pub fn dumps(value: &Val) -> String {
    let mut out = String::new();
    write_flat(&mut out, value);
    out
}

fn scalar(out: &mut String, value: &Val) -> bool {
    match value {
        Val::Null => out.push_str("null"),
        Val::Bool(true) => out.push_str("true"),
        Val::Bool(false) => out.push_str("false"),
        Val::Int(i) => out.push_str(&i.to_string()),
        Val::Float(f) => out.push_str(&pycompat::json::float_repr(*f, true)),
        Val::Str(text) => pycompat::json::write_str(out, text, true),
        _ => return false,
    }
    true
}

fn newline(out: &mut String, indent: usize, level: usize) {
    out.push('\n');
    for _ in 0..indent * level {
        out.push(' ');
    }
}

fn write(out: &mut String, value: &Val, indent: usize, level: usize) {
    if scalar(out, value) {
        return;
    }
    match value {
        Val::List(items) if items.is_empty() => out.push_str("[]"),
        Val::Dict(pairs) if pairs.is_empty() => out.push_str("{}"),
        Val::List(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                newline(out, indent, level + 1);
                write(out, item, indent, level + 1);
            }
            newline(out, indent, level);
            out.push(']');
        }
        Val::Dict(pairs) => {
            out.push('{');
            for (i, (key, item)) in pairs.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                newline(out, indent, level + 1);
                pycompat::json::write_str(out, key, true);
                out.push_str(": ");
                write(out, item, indent, level + 1);
            }
            newline(out, indent, level);
            out.push('}');
        }
        _ => unreachable!(),
    }
}

fn write_flat(out: &mut String, value: &Val) {
    if scalar(out, value) {
        return;
    }
    match value {
        Val::List(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                write_flat(out, item);
            }
            out.push(']');
        }
        Val::Dict(pairs) => {
            out.push('{');
            for (i, (key, item)) in pairs.iter().enumerate() {
                if i > 0 {
                    out.push_str(", ");
                }
                pycompat::json::write_str(out, key, true);
                out.push_str(": ");
                write_flat(out, item);
            }
            out.push('}');
        }
        _ => unreachable!(),
    }
}

/// `json.dumps(value, sort_keys=True)` (the suite digest).
pub fn dumps_sorted(value: &Val) -> String {
    fn sorted(v: &Val) -> Val {
        match v {
            Val::List(items) => Val::List(items.iter().map(sorted).collect()),
            Val::Dict(pairs) => {
                let mut pairs: Vec<(String, Val)> = pairs.iter().map(|(k, v)| (k.clone(), sorted(v))).collect();
                pairs.sort_by(|a, b| a.0.cmp(&b.0));
                Val::Dict(pairs)
            }
            other => other.clone(),
        }
    }
    dumps(&sorted(value))
}

/// Python `==`.
pub fn eq(a: &Val, b: &Val) -> bool {
    pyjson::py_eq(a, b)
}

/// Python truthiness.
pub fn truthy_of(v: &Val) -> bool {
    v.truthy()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dumps_matches_python_layout() {
        let v = dict(vec![("a", Val::List(vec![int(1), Val::Float(2.0)])), ("b", dict(vec![])), ("c", s("è"))]);
        assert_eq!(dumps_indent(&v, 2), "{\n  \"a\": [\n    1,\n    2.0\n  ],\n  \"b\": {},\n  \"c\": \"\\u00e8\"\n}");
        assert_eq!(dumps(&v), "{\"a\": [1, 2.0], \"b\": {}, \"c\": \"\\u00e8\"}");
    }

    #[test]
    fn exact_comparison_and_rounding() {
        assert_eq!(compare(&int(1), &Val::Float(1.5)).unwrap(), Some(Ordering::Less));
        assert_eq!(compare(&Val::Float(0.1), &Val::Float(0.1)).unwrap(), Some(Ordering::Equal));
        assert_eq!(ratio_to_f64(&BigInt::from(1), 1).unwrap(), 0.5);
        assert_eq!(ratio_to_f64(&BigInt::from((1u64 << 54) + 3), 0).unwrap(), ((1u64 << 54) + 4) as f64);
        assert!(number(&Val::Int(BigInt::from(10).pow(400))).is_err());
        assert_eq!(round_to(1.0005, 3), 1.0);
    }
}
