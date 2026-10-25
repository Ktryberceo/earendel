//! Python's `decimal.Decimal` in the default context (28 digits, ROUND_HALF_EVEN), for the
//! operations the host uses: construction from strings, `+ - * / // % **` with a small integer
//! exponent, unary signs, comparison, `to_integral_value`, `str()` and `format(x, 'f')`.
//!
//! The algorithms follow CPython's `_pydecimal` (which `_decimal` matches) so results keep
//! Python's coefficients and exponents, trailing zeros included (`10 / 0.1` is `1.0E+2`).

use num_bigint::BigUint;
use num_traits::{One, ToPrimitive, Zero};
use std::cmp::Ordering;

pub const PREC: usize = 28;
const EMAX: i64 = 999_999;
const EMIN: i64 = -999_999;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DecError {
    /// `InvalidOperation` (including DivisionImpossible and 0 ** 0).
    Invalid,
    DivisionByZero,
    Overflow,
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Kind {
    Finite,
    Inf,
    NaN,
    SNaN,
}

#[derive(Debug, Clone)]
pub struct Decimal {
    neg: bool,
    coef: BigUint,
    exp: i64,
    kind: Kind,
}

fn pow10(n: u64) -> BigUint {
    BigUint::from(10u32).pow(n as u32)
}

fn ndigits(c: &BigUint) -> usize {
    if c.is_zero() {
        1
    } else {
        c.to_str_radix(10).len()
    }
}

/// Decimal digit value of a Unicode `Nd` character (Python's `unicodedata.decimal`).
pub fn digit_value(c: char) -> Option<u32> {
    if c.is_ascii_digit() {
        return Some(c as u32 - '0' as u32);
    }
    let code = c as u32;
    for &zero in ND_ZEROS {
        if code >= zero && code < zero + 10 {
            return Some(code - zero);
        }
    }
    None
}

/// First code point (value 0) of every run of ten decimal digits in Unicode 15.1 (Python 3.12),
/// from `unicodedata.decimal`.
static ND_ZEROS: &[u32] = &[
    0x660, 0x6F0, 0x7C0, 0x966, 0x9E6, 0xA66, 0xAE6, 0xB66, 0xBE6, 0xC66, 0xCE6, 0xD66, 0xDE6, 0xE50, 0xED0,
    0xF20, 0x1040, 0x1090, 0x17E0, 0x1810, 0x1946, 0x19D0, 0x1A80, 0x1A90, 0x1B50, 0x1BB0, 0x1C40, 0x1C50,
    0xA620, 0xA8D0, 0xA900, 0xA9D0, 0xA9F0, 0xAA50, 0xABF0, 0xFF10, 0x104A0, 0x10D30, 0x11066, 0x110F0,
    0x11136, 0x111D0, 0x112F0, 0x11450, 0x114D0, 0x11650, 0x116C0, 0x11730, 0x118E0, 0x11950, 0x11C50,
    0x11D50, 0x11DA0, 0x11F50, 0x16A60, 0x16AC0, 0x16B50, 0x1D7CE, 0x1D7D8, 0x1D7E2, 0x1D7EC, 0x1D7F6,
    0x1E140, 0x1E2F0, 0x1E4F0, 0x1E950, 0x1FBF0,
];

impl Decimal {
    pub fn finite(neg: bool, coef: BigUint, exp: i64) -> Self {
        Decimal { neg, coef, exp, kind: Kind::Finite }
    }

    pub fn from_i64(v: i64) -> Self {
        Decimal::finite(v < 0, BigUint::from(v.unsigned_abs()), 0)
    }

    pub fn is_finite(&self) -> bool {
        self.kind == Kind::Finite
    }

    pub fn is_nan(&self) -> bool {
        matches!(self.kind, Kind::NaN | Kind::SNaN)
    }

    pub fn is_zero(&self) -> bool {
        self.is_finite() && self.coef.is_zero()
    }

    pub fn is_negative(&self) -> bool {
        self.neg
    }

    pub fn exponent(&self) -> i64 {
        self.exp
    }

    /// `Decimal(text)`: Python's syntax, surrounding whitespace, `_` between digits, Unicode digits.
    pub fn parse(text: &str) -> Option<Decimal> {
        let trimmed = crate::text::strip(text);
        let mut ascii = String::with_capacity(trimmed.len());
        for c in trimmed.chars() {
            if let Some(d) = digit_value(c) {
                ascii.push(char::from_digit(d, 10).unwrap());
            } else if c.is_ascii() {
                ascii.push(c);
            } else {
                return None;
            }
        }
        let s = ascii.as_str();
        let (neg, body) = match s.as_bytes().first() {
            Some(b'-') => (true, &s[1..]),
            Some(b'+') => (false, &s[1..]),
            _ => (false, s),
        };
        let lower = body.to_ascii_lowercase();
        if lower == "inf" || lower == "infinity" {
            return Some(Decimal { neg, coef: BigUint::zero(), exp: 0, kind: Kind::Inf });
        }
        for (prefix, kind) in [("snan", Kind::SNaN), ("nan", Kind::NaN)] {
            if let Some(payload) = lower.strip_prefix(prefix) {
                if payload.bytes().all(|b| b.is_ascii_digit()) {
                    return Some(Decimal { neg, coef: BigUint::zero(), exp: 0, kind });
                }
                return None;
            }
        }
        if body.contains("__") || body.starts_with('_') || body.ends_with('_') {
            return None;
        }
        let (mantissa, exponent) = match body.find(['e', 'E']) {
            Some(i) => (&body[..i], Some(&body[i + 1..])),
            None => (body, None),
        };
        let exp_value: i64 = match exponent {
            Some(e) => {
                let e = e.replace('_', "");
                let digits = e.strip_prefix(['+', '-']).unwrap_or(&e);
                if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                    return None;
                }
                e.parse().ok()?
            }
            None => 0,
        };
        let mantissa = mantissa.replace('_', "");
        let (int_part, frac_part) = match mantissa.find('.') {
            Some(i) => (&mantissa[..i], &mantissa[i + 1..]),
            None => (mantissa.as_str(), ""),
        };
        if int_part.is_empty() && frac_part.is_empty() {
            return None;
        }
        if !int_part.bytes().all(|b| b.is_ascii_digit()) || !frac_part.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let digits = format!("{int_part}{frac_part}");
        let coef = BigUint::parse_bytes(digits.as_bytes(), 10)?;
        Some(Decimal::finite(neg, coef, exp_value - frac_part.len() as i64))
    }

    fn digits(&self) -> String {
        self.coef.to_str_radix(10)
    }

    fn adjusted(&self) -> i64 {
        self.exp + ndigits(&self.coef) as i64 - 1
    }

    /// `_fix`: round to the context precision (ROUND_HALF_EVEN) and check the exponent range.
    fn fix(mut self) -> Result<Decimal, DecError> {
        if !self.is_finite() {
            return Ok(self);
        }
        let etiny = EMIN - PREC as i64 + 1;
        let etop = EMAX - PREC as i64 + 1;
        if self.coef.is_zero() {
            let exp_max = EMAX; // clamp = 0
            self.exp = self.exp.max(etiny).min(exp_max);
            return Ok(self);
        }
        let len = ndigits(&self.coef) as i64;
        let mut exp_min = len + self.exp - PREC as i64;
        if exp_min > etop {
            return Err(DecError::Overflow);
        }
        if exp_min < etiny {
            exp_min = etiny;
        }
        if self.exp < exp_min {
            let drop = (exp_min - self.exp) as u64;
            let divisor = pow10(drop);
            let mut q = &self.coef / &divisor;
            let r = &self.coef % &divisor;
            let half = &divisor / 2u32;
            let round_up = match r.cmp(&half) {
                Ordering::Greater => true,
                Ordering::Less => false,
                Ordering::Equal => !divisor.is_one() && (&q % 2u32).is_one(),
            };
            if round_up {
                q += 1u32;
            }
            let mut exp = exp_min;
            if ndigits(&q) > PREC {
                q /= 10u32;
                exp += 1;
            }
            if exp > etop {
                return Err(DecError::Overflow);
            }
            self.coef = q;
            self.exp = exp;
        }
        Ok(self)
    }

    fn copy_abs(&self) -> Decimal {
        let mut d = self.clone();
        d.neg = false;
        d
    }

    pub fn neg(&self) -> Result<Decimal, DecError> {
        if self.is_nan() {
            return Ok(self.clone());
        }
        let mut d = self.clone();
        if self.is_zero() {
            d.neg = false;
        } else {
            d.neg = !d.neg;
        }
        d.fix()
    }

    pub fn pos(&self) -> Result<Decimal, DecError> {
        if self.is_nan() {
            return Ok(self.clone());
        }
        let mut d = self.clone();
        if self.is_zero() {
            d.neg = false;
        }
        d.fix()
    }

    pub fn abs(&self) -> Result<Decimal, DecError> {
        if self.neg {
            self.neg()
        } else {
            self.pos()
        }
    }

    fn check_nans(&self, other: &Decimal) -> Result<(), DecError> {
        if matches!(self.kind, Kind::SNaN) || matches!(other.kind, Kind::SNaN) {
            return Err(DecError::Invalid);
        }
        if self.is_nan() || other.is_nan() || !self.is_finite() || !other.is_finite() {
            // Infinities and quiet NaNs never reach arithmetic in the host (literals are finite).
            return Err(DecError::Invalid);
        }
        Ok(())
    }

    pub fn add(&self, other: &Decimal) -> Result<Decimal, DecError> {
        self.check_nans(other)?;
        let exp = self.exp.min(other.exp);
        if self.coef.is_zero() && other.coef.is_zero() {
            let neg = self.neg && other.neg;
            return Decimal::finite(neg, BigUint::zero(), exp).fix();
        }
        if self.coef.is_zero() {
            let exp = exp.max(other.exp - PREC as i64 - 1);
            return other.rescale(exp).fix();
        }
        if other.coef.is_zero() {
            let exp = exp.max(self.exp - PREC as i64 - 1);
            return self.rescale(exp).fix();
        }
        let (a, b) = normalize(self, other);
        let (neg, coef) = if a.neg == b.neg {
            (a.neg, &a.coef + &b.coef)
        } else {
            match a.coef.cmp(&b.coef) {
                Ordering::Equal => return Decimal::finite(false, BigUint::zero(), a.exp).fix(),
                Ordering::Greater => (a.neg, &a.coef - &b.coef),
                Ordering::Less => (b.neg, &b.coef - &a.coef),
            }
        };
        Decimal::finite(neg, coef, a.exp).fix()
    }

    pub fn sub(&self, other: &Decimal) -> Result<Decimal, DecError> {
        let mut negated = other.clone();
        negated.neg = !negated.neg;
        self.add(&negated)
    }

    pub fn mul(&self, other: &Decimal) -> Result<Decimal, DecError> {
        self.check_nans(other)?;
        let neg = self.neg != other.neg;
        Decimal::finite(neg, &self.coef * &other.coef, self.exp + other.exp).fix()
    }

    pub fn div(&self, other: &Decimal) -> Result<Decimal, DecError> {
        self.check_nans(other)?;
        let neg = self.neg != other.neg;
        if other.coef.is_zero() {
            return Err(if self.coef.is_zero() { DecError::Invalid } else { DecError::DivisionByZero });
        }
        let (coef, exp) = if self.coef.is_zero() {
            (BigUint::zero(), self.exp - other.exp)
        } else {
            let shift = ndigits(&other.coef) as i64 - ndigits(&self.coef) as i64 + PREC as i64 + 1;
            let mut exp = self.exp - other.exp - shift;
            let (mut coef, remainder) = if shift >= 0 {
                let n = &self.coef * pow10(shift as u64);
                (&n / &other.coef, &n % &other.coef)
            } else {
                let d = &other.coef * pow10((-shift) as u64);
                (&self.coef / &d, &self.coef % &d)
            };
            if !remainder.is_zero() {
                if (&coef % 5u32).is_zero() {
                    coef += 1u32;
                }
            } else {
                let ideal = self.exp - other.exp;
                while exp < ideal && (&coef % 10u32).is_zero() {
                    coef /= 10u32;
                    exp += 1;
                }
            }
            (coef, exp)
        };
        Decimal::finite(neg, coef, exp).fix()
    }

    /// `_divide`: integer quotient (truncated) and remainder.
    fn divide(&self, other: &Decimal) -> Result<(Decimal, Decimal), DecError> {
        let neg = self.neg != other.neg;
        let ideal = self.exp.min(other.exp);
        let expdiff = self.adjusted() - other.adjusted();
        if self.coef.is_zero() || expdiff <= -2 {
            return Ok((Decimal::finite(neg, BigUint::zero(), 0), self.rescale(ideal)));
        }
        if expdiff <= PREC as i64 {
            let (mut a, mut b) = (self.coef.clone(), other.coef.clone());
            if self.exp >= other.exp {
                a *= pow10((self.exp - other.exp) as u64);
            } else {
                b *= pow10((other.exp - self.exp) as u64);
            }
            let q = &a / &b;
            let r = &a % &b;
            if q < pow10(PREC as u64) {
                return Ok((Decimal::finite(neg, q, 0), Decimal::finite(self.neg, r, ideal)));
            }
        }
        Err(DecError::Invalid)
    }

    pub fn floordiv(&self, other: &Decimal) -> Result<Decimal, DecError> {
        self.check_nans(other)?;
        if other.coef.is_zero() {
            return Err(if self.coef.is_zero() { DecError::Invalid } else { DecError::DivisionByZero });
        }
        Ok(self.divide(other)?.0)
    }

    pub fn rem(&self, other: &Decimal) -> Result<Decimal, DecError> {
        self.check_nans(other)?;
        if other.coef.is_zero() {
            return Err(DecError::Invalid);
        }
        self.divide(other)?.1.fix()
    }

    /// `self ** n` for a non-negative integer `n` (the only powers the host allows).
    pub fn pow_int(&self, n: u32) -> Result<Decimal, DecError> {
        if !self.is_finite() {
            return Err(DecError::Invalid);
        }
        if n == 0 {
            if self.coef.is_zero() {
                return Err(DecError::Invalid);
            }
            return Ok(Decimal::from_i64(1));
        }
        let neg = self.neg && n % 2 == 1;
        if self.coef.is_zero() {
            return Ok(Decimal::finite(neg, BigUint::zero(), 0));
        }
        if self.coef.is_one() && self.exp <= 0 {
            // `self == 1` (1, 1.0, 1.00 …): Python builds 1 followed by -exp zeros.
            let mut exp = self.exp * n as i64;
            if exp < 1 - PREC as i64 {
                exp = 1 - PREC as i64;
            }
            return Ok(Decimal::finite(neg, pow10((-exp) as u64), exp));
        }
        let exact = Decimal::finite(neg, self.coef.pow(n), self.exp * n as i64);
        if ndigits(&exact.coef) <= PREC + 1 {
            return exact.power_exact_shape().fix();
        }
        exact.fix()
    }

    /// `_power_exact` returns the exact power with trailing zeros stripped down to the ideal
    /// exponent; for integer exponents the ideal is `exp * n`, which `exact` already has.
    fn power_exact_shape(self) -> Decimal {
        self
    }

    /// `_rescale(exp, ROUND_HALF_EVEN)`.
    fn rescale(&self, exp: i64) -> Decimal {
        if self.coef.is_zero() {
            return Decimal::finite(self.neg, BigUint::zero(), exp);
        }
        if self.exp >= exp {
            return Decimal::finite(self.neg, &self.coef * pow10((self.exp - exp) as u64), exp);
        }
        let drop = (exp - self.exp) as u64;
        let divisor = pow10(drop);
        let mut q = &self.coef / &divisor;
        let r = &self.coef % &divisor;
        let half = &divisor / 2u32;
        let up = match r.cmp(&half) {
            Ordering::Greater => true,
            Ordering::Less => false,
            Ordering::Equal => (&q % 2u32).is_one(),
        };
        if up {
            q += 1u32;
        }
        Decimal::finite(self.neg, q, exp)
    }

    /// `to_integral_value()` (ROUND_HALF_EVEN).
    pub fn to_integral_value(&self) -> Decimal {
        if !self.is_finite() || self.exp >= 0 {
            return self.clone();
        }
        self.rescale(0)
    }

    pub fn is_integral(&self) -> bool {
        self.is_finite() && self.cmp_num(&self.to_integral_value()) == Some(Ordering::Equal)
    }

    /// `int(self)` for a finite value that fits.
    pub fn to_i64(&self) -> Option<i64> {
        if !self.is_finite() {
            return None;
        }
        let truncated = if self.exp >= 0 {
            &self.coef * pow10(self.exp as u64)
        } else {
            &self.coef / pow10((-self.exp) as u64)
        };
        let v = truncated.to_i64()?;
        Some(if self.neg { -v } else { v })
    }

    /// Numeric comparison; `None` when a NaN is involved.
    pub fn cmp_num(&self, other: &Decimal) -> Option<Ordering> {
        if self.is_nan() || other.is_nan() {
            return None;
        }
        match (&self.kind, &other.kind) {
            (Kind::Inf, Kind::Inf) => return Some(other.neg.cmp(&self.neg)),
            (Kind::Inf, _) => return Some(if self.neg { Ordering::Less } else { Ordering::Greater }),
            (_, Kind::Inf) => return Some(if other.neg { Ordering::Greater } else { Ordering::Less }),
            _ => {}
        }
        let a_zero = self.coef.is_zero();
        let b_zero = other.coef.is_zero();
        if a_zero && b_zero {
            return Some(Ordering::Equal);
        }
        let a_neg = self.neg && !a_zero;
        let b_neg = other.neg && !b_zero;
        if a_neg != b_neg || a_zero || b_zero {
            let sign = |zero: bool, neg: bool| if zero { 0 } else if neg { -1 } else { 1 };
            return Some(sign(a_zero, self.neg).cmp(&sign(b_zero, other.neg)));
        }
        let exp = self.exp.min(other.exp);
        let a = &self.coef * pow10((self.exp - exp) as u64);
        let b = &other.coef * pow10((other.exp - exp) as u64);
        let mag = a.cmp(&b);
        Some(if a_neg { mag.reverse() } else { mag })
    }

    pub fn eq_num(&self, other: &Decimal) -> bool {
        self.cmp_num(other) == Some(Ordering::Equal)
    }

    /// `str(Decimal)`: to-scientific-string.
    pub fn to_sci(&self) -> String {
        let sign = if self.neg { "-" } else { "" };
        match self.kind {
            Kind::Inf => return format!("{sign}Infinity"),
            Kind::NaN => return format!("{sign}NaN"),
            Kind::SNaN => return format!("{sign}sNaN"),
            Kind::Finite => {}
        }
        let digits = self.digits();
        let leftdigits = self.exp + digits.len() as i64;
        let dotplace = if self.exp <= 0 && leftdigits > -6 { leftdigits } else { 1 };
        let (intpart, fracpart) = if dotplace <= 0 {
            ("0".to_string(), format!(".{}{}", "0".repeat((-dotplace) as usize), digits))
        } else if dotplace >= digits.len() as i64 {
            (format!("{}{}", digits, "0".repeat((dotplace - digits.len() as i64) as usize)), String::new())
        } else {
            (digits[..dotplace as usize].to_string(), format!(".{}", &digits[dotplace as usize..]))
        };
        let exp = if leftdigits == dotplace {
            String::new()
        } else {
            let e = leftdigits - dotplace;
            format!("E{}{}", if e >= 0 { "+" } else { "-" }, e.abs())
        };
        format!("{sign}{intpart}{fracpart}{exp}")
    }

    /// `format(Decimal, 'f')`.
    pub fn to_fixed(&self) -> String {
        if !self.is_finite() {
            return self.to_sci();
        }
        let mut d = self.clone();
        if d.coef.is_zero() && d.exp > 0 {
            d = d.rescale(0);
        }
        let digits = d.digits();
        let dotplace = d.exp + digits.len() as i64;
        let (intpart, fracpart) = if dotplace < 0 {
            ("0".to_string(), format!("{}{}", "0".repeat((-dotplace) as usize), digits))
        } else if dotplace > digits.len() as i64 {
            (format!("{}{}", digits, "0".repeat((dotplace - digits.len() as i64) as usize)), String::new())
        } else {
            let i = &digits[..dotplace as usize];
            (if i.is_empty() { "0".to_string() } else { i.to_string() }, digits[dotplace as usize..].to_string())
        };
        let sign = if d.neg { "-" } else { "" };
        if fracpart.is_empty() {
            format!("{sign}{intpart}")
        } else {
            format!("{sign}{intpart}.{fracpart}")
        }
    }
}

/// `_normalize` of `_pydecimal`: align exponents, approximating a far smaller operand.
fn normalize(x: &Decimal, y: &Decimal) -> (Decimal, Decimal) {
    let (mut tmp, mut other, swapped) = if x.exp < y.exp { (y.clone(), x.clone(), true) } else { (x.clone(), y.clone(), false) };
    let tmp_len = ndigits(&tmp.coef) as i64;
    let other_len = ndigits(&other.coef) as i64;
    let exp = tmp.exp + (-1i64).min(tmp_len - PREC as i64 - 2);
    if other_len + other.exp - 1 < exp {
        other.coef = BigUint::one();
        other.exp = exp;
    }
    tmp.coef *= pow10((tmp.exp - other.exp) as u64);
    tmp.exp = other.exp;
    if swapped {
        (other, tmp)
    } else {
        (tmp, other)
    }
}

impl std::fmt::Display for Decimal {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.to_sci())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn d(s: &str) -> Decimal {
        Decimal::parse(s).unwrap()
    }

    #[test]
    fn python_examples() {
        assert_eq!(d("10").div(&d("0.1")).unwrap().to_sci(), "1.0E+2");
        assert_eq!(d("1").div(&d("3")).unwrap().to_sci(), "0.3333333333333333333333333333");
        assert_eq!(d("2").div(&d("3")).unwrap().to_sci(), "0.6666666666666666666666666667");
        assert_eq!(d("1.0").div(&d("4")).unwrap().to_sci(), "0.25");
        assert_eq!(d("-7").floordiv(&d("2")).unwrap().to_sci(), "-3");
        assert_eq!(d("-7").rem(&d("2")).unwrap().to_sci(), "-1");
        assert_eq!(d("2.0").pow_int(2).unwrap().to_sci(), "4.00");
        assert_eq!(d("0.0000001").to_sci(), "1E-7");
        assert_eq!(d("-1").mul(&d("0")).unwrap().to_sci(), "-0");
        assert_eq!(d("0").neg().unwrap().to_sci(), "0");
        assert_eq!(d("1.5").to_integral_value().to_sci(), "2");
        assert_eq!(d("2.5").to_integral_value().to_sci(), "2");
        assert_eq!(d("0.125").to_fixed(), "0.125");
        assert_eq!(d("1_000.5").to_sci(), "1000.5");
        assert!(Decimal::parse("1__0").is_none());
        assert_eq!(d("٣").to_sci(), "3");
    }
}
