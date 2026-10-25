//! `statistics.median` and `statistics.stdev` as CPython 3.12 computes them: the median of an
//! even count is `(a + b) / 2` with Python's int/float arithmetic, the deviation is the correctly
//! rounded square root of the exact sample variance (`_ss` with fractions, then
//! `_float_sqrt_of_frac`).

use crate::val::{compare, exact, ratio_to_f64, to_float};
use earendel_data::pyjson::Val;
use earendel_host::resident_model::io::{PyExc, PyResult};
use num_bigint::BigInt;
use std::cmp::Ordering;

/// `sorted(values)`: stable, ordered by `<` (TypeError for values that do not compare).
pub fn sorted(values: &[Val]) -> PyResult<Vec<Val>> {
    let mut error = None;
    let mut items = values.to_vec();
    items.sort_by(|a, b| match compare(b, a) {
        // sorted() asks only `b < a`: anything else keeps the order (stable).
        Ok(Some(Ordering::Less)) => Ordering::Greater,
        Ok(_) => match compare(a, b) {
            Ok(Some(Ordering::Less)) => Ordering::Less,
            _ => Ordering::Equal,
        },
        Err(e) => {
            error.get_or_insert(e);
            Ordering::Equal
        }
    });
    match error {
        Some(e) => Err(e),
        None => Ok(items),
    }
}

/// `a + b` then `/ 2` for two Python numbers.
fn half_sum(a: &Val, b: &Val) -> PyResult<Val> {
    let both_int = |v: &Val| matches!(v, Val::Int(_) | Val::Bool(_));
    if both_int(a) && both_int(b) {
        let (x, _) = exact(a).unwrap();
        let (y, _) = exact(b).unwrap();
        return Ok(Val::Float(ratio_to_f64(&(x + y), 1)?));
    }
    Ok(Val::Float((to_float(a)? + to_float(b)?) / 2.0))
}

/// `statistics.median(values)` (values non-empty).
pub fn median(values: &[Val]) -> PyResult<Val> {
    let data = sorted(values)?;
    let n = data.len();
    if n == 0 {
        return Err(PyExc::new("StatisticsError", "no median for empty data"));
    }
    if n % 2 == 1 {
        return Ok(data[n / 2].clone());
    }
    half_sum(&data[n / 2 - 1], &data[n / 2])
}

/// `min(values)` / `max(values)`: the first extreme value, unchanged.
pub fn extreme(values: &[Val], want: Ordering) -> PyResult<Val> {
    let mut best = values.first().cloned().ok_or_else(|| PyExc::new("ValueError", "min() arg is an empty sequence"))?;
    for v in &values[1..] {
        if compare(v, &best)? == Some(want) {
            best = v.clone();
        }
    }
    Ok(best)
}

/// `math.isqrt` with round-to-odd: `_integer_sqrt_of_frac_rto(n, m)`.
fn isqrt_frac_rto(n: &BigInt, m: &BigInt) -> BigInt {
    let a = (n / m).sqrt();
    if &a * &a * m != *n {
        a | BigInt::from(1)
    } else {
        a
    }
}

/// `_float_sqrt_of_frac(n, m)`: square root of n/m as a float, correctly rounded.
fn float_sqrt_of_frac(n: &BigInt, m: &BigInt) -> PyResult<f64> {
    const WIDTH: i64 = 2 * 53 + 3;
    let q = (n.bits() as i64 - m.bits() as i64 - WIDTH).div_euclid(2);
    if q >= 0 {
        let numerator = isqrt_frac_rto(n, &(m << (2 * q) as usize)) << q as usize;
        ratio_to_f64(&numerator, 0)
    } else {
        let numerator = isqrt_frac_rto(&(n << (-2 * q) as usize), m);
        ratio_to_f64(&numerator, (-q) as u32)
    }
}

/// `statistics.stdev(values)` for two or more finite numbers.
pub fn stdev(values: &[Val]) -> PyResult<Val> {
    let mut parts = Vec::with_capacity(values.len());
    for v in values {
        match exact(v) {
            Some(p) => parts.push(p),
            // A NaN or infinity makes the sum a float: 3.12 then fails on `.numerator`.
            None if matches!(v, Val::Float(_)) => {
                return Err(PyExc::new("AttributeError", "'float' object has no attribute 'numerator'"))
            }
            None => return Err(PyExc::new("TypeError", format!("can't convert type '{}' to numerator/denominator", crate::val::type_name(v)))),
        }
    }
    let n = parts.len();
    if n < 2 {
        return Err(PyExc::new("StatisticsError", "stdev requires at least two data points"));
    }
    let shift = parts.iter().map(|(_, s)| *s).max().unwrap_or(0);
    let scaled: Vec<BigInt> = parts.iter().map(|(num, s)| num << (shift - s) as usize).collect();
    let sx: BigInt = scaled.iter().sum();
    let sxx: BigInt = scaled.iter().map(|x| x * x).sum();
    let count = BigInt::from(n);
    // mss = (n*Σx² - (Σx)²) / (2**(2*shift) * n * (n-1)), exactly.
    let numerator = &count * sxx - &sx * &sx;
    let denominator = (BigInt::from(1) << (2 * shift) as usize) * &count * BigInt::from(n - 1);
    Ok(Val::Float(float_sqrt_of_frac(&numerator, &denominator)?))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::val::int;

    #[test]
    fn known_values() {
        assert!(matches!(stdev(&[int(10), int(20), int(30)]).unwrap(), Val::Float(f) if f == 10.0));
        let data: Vec<Val> = [1.5, 2.5, 2.5, 2.75, 3.25, 4.75].iter().map(|f| Val::Float(*f)).collect();
        assert!(matches!(stdev(&data).unwrap(), Val::Float(f) if f == 1.0810874155219827));
        assert!(matches!(median(&[int(10), int(30)]).unwrap(), Val::Float(f) if f == 20.0));
        assert!(matches!(&median(&[int(3), int(1), int(2)]).unwrap(), Val::Int(i) if *i == 2.into()));
    }
}
