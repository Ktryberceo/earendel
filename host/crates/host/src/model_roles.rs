//! Port of `scripts/model_roles.py`: which model takes which role on this Mac, the
//! hardware-aware choice (Hermes Agent's P3, adapted).
//!
//! ```text
//! earendel-setup model-roles            # the role table for this Mac, as JSON
//! ```
//!
//! Hermes picks, among catalogue models that fit 80 % of RAM, the best one whose speed estimated
//! from a fixed 210 GB/s clears 20 tok/s (docs/research/hermes-agent/README.md §1.6). Earendel
//! keeps the rule's shape and changes its inputs:
//!   - memory: macOS's own GPU wired limit (`sysctl iogpu.wired_limit_mb`; 0 means the default,
//!     about 75 % of RAM on Macs with 64 GB or more, about two thirds below), read only, never
//!     changed; minus Light, which stays resident for the chat;
//!   - speed and quality: only what was measured on a Mac of that memory class (LEARNINGS, the
//!     bench), never a bandwidth constant; an unmeasured model is never chosen;
//!   - licence: a model whose licence does not let Earendel ship it is never chosen, whatever it
//!     scores.
//!
//! A candidate replaces a role holder only by a measured bench decision recorded in ROADMAP;
//! until then `rank` keeps today's holders first.
//!
//! Difference from Python, by design (founder request 2026-10-26): `this_mac` reads `hw.memsize`
//! and `iogpu.wired_limit_mb` with `sysctlbyname(3)` instead of spawning `sysctl -n` (read only;
//! nothing here ever writes a sysctl). A test that replaces `subprocess.check_output` still gets
//! called with the very `sysctl -n NAME` argv Python uses ([`Bridged`]).

use crate::resident_model::io::{self, Overrides, PyExc, PyResult, Val};
use crate::resident_model::{py_repr_val, py_str_val};
use serde_json::{json, Map, Value};
use std::cmp::Ordering;

/// `GIB`
pub const GIB: i128 = 1024 * 1024 * 1024;

/// One `CATALOG` entry. `tok_s` keeps its keys as Python values (ints in the shipped table).
#[derive(Debug, Clone)]
pub struct Model {
    pub tag: Val,
    pub roles: Vec<Val>,
    pub resident_gib: Val,
    pub shippable: Val,
    pub licence: Val,
    pub tok_s: Vec<(Val, Val)>,
    pub rank: Val,
    /// `m.get("holder")`: `None` when absent.
    pub holder: Val,
}

/// The module globals the functions read: `CATALOG`, `SPEED_FLOOR`, `GIB`.
#[derive(Debug, Clone)]
pub struct Globals {
    pub catalog: Vec<Model>,
    pub speed_floor: Vec<(String, Val)>,
    pub gib: i128,
}

fn f(v: f64) -> Val {
    Val::Float(v)
}

fn int(v: i64) -> Val {
    Val::int(v)
}

#[allow(clippy::too_many_arguments)]
fn model(tag: &str, role: &str, resident_gib: f64, shippable: bool, licence: &str, tok_s: Vec<(i64, Val)>, rank: Val, holder: Option<&str>) -> Model {
    Model {
        tag: Val::str(tag),
        roles: vec![Val::str(role)],
        resident_gib: f(resident_gib),
        shippable: Val::Bool(shippable),
        licence: Val::str(licence),
        tok_s: tok_s.into_iter().map(|(k, v)| (int(k), v)).collect(),
        rank,
        holder: holder.map(Val::str).unwrap_or(Val::Null),
    }
}

impl Default for Globals {
    /// The table as `scripts/model_roles.py` defines it.
    fn default() -> Globals {
        // resident_gib: weights + 64k context; Heavy measured with /api/ps (21,864,193,718 bytes
        // at num_ctx 65536, 2026-10-25), the others estimated as file size + 2 GiB. tok_s:
        // measured short-prompt generation by memory class (GiB of RAM).
        let catalog = vec![
            model("qwen3.5:9b", "light", 8.2, true, "Apache-2.0", vec![(64, Val::Null)], int(0), Some("light")),
            model("qwen3.8:27b", "medium", 18.5, true, "Apache-2.0", vec![(64, int(8))], int(0), Some("medium")),
            model("qwen3.6:35b-coding", "heavy", 20.4, true, "Apache-2.0", vec![(64, int(42))], int(0), Some("heavy")),
            // Candidates (docs/research/model-refresh-2026-10): chosen only once measured and ranked.
            model("flint:40b-a2b-q4_1", "heavy", 26.2, true, "Apache-2.0", vec![], Val::Null, None),
            model("glm-4.7-flash:q4_K_M", "heavy", 19.7, true, "MIT", vec![], Val::Null, None),
            model("gemma4:31b-it-q4_K_M", "medium", 20.6, true, "Apache-2.0", vec![], Val::Null, None),
            model("gpt-oss:120b", "heavy", 62.5, true, "Apache-2.0", vec![], Val::Null, None),
            model("qwen3.5:122b-a10b-q4_K_M", "heavy", 77.4, true, "Apache-2.0", vec![], Val::Null, None),
            model(
                "hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL",
                "heavy",
                85.8,
                false,
                "Qwen Community License 1.0 (separate licence needed for AI assistant products)",
                vec![],
                Val::Null,
                None,
            ),
        ];
        // tok/s, from measured job times (AGENTS.md §9)
        let speed_floor = vec![("light".into(), int(0)), ("medium".into(), int(8)), ("heavy".into(), int(20))];
        Globals { catalog, speed_floor, gib: GIB }
    }
}

fn key_error(key: &str) -> PyExc {
    PyExc::new("KeyError", py_repr_val(&Val::str(key)))
}

/// A number as Python compares it (bool is an int).
fn num(v: &Val) -> Option<f64> {
    match v {
        Val::Bool(b) => Some(f64::from(u8::from(*b))),
        Val::Int(i) => i.to_string().parse::<f64>().ok(),
        Val::Float(x) => Some(*x),
        _ => None,
    }
}

fn type_error(op: &str, a: &Val, b: &Val) -> PyExc {
    PyExc::new("TypeError", format!("'{op}' not supported between instances of '{}' and '{}'", io::val_type(a), io::val_type(b)))
}

/// `a OP b` for numbers, with Python's TypeError otherwise.
fn cmp(op: &str, a: &Val, b: &Val) -> PyResult<Ordering> {
    match (num(a), num(b)) {
        (Some(x), Some(y)) => x.partial_cmp(&y).ok_or_else(|| type_error(op, a, b)),
        _ => Err(type_error(op, a, b)),
    }
}

/// `f"{x:.1f}"`
fn fixed1(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    format!("{x:.1}")
}

/// `round(x, 1)`: correctly rounded to one decimal, as CPython's `double_round`.
fn round1(x: f64) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{x:.1}").parse().unwrap_or(x)
}

impl Globals {
    /// What Metal may wire: the explicit limit if set, else macOS's default share of RAM.
    pub fn gpu_budget_gib(&self, memsize: &Val, wired_limit_mb: &Val) -> PyResult<f64> {
        if wired_limit_mb.truthy() {
            return Ok(num(wired_limit_mb).ok_or_else(|| PyExc::new("TypeError", format!("unsupported operand type(s) for /: '{}' and 'int'", io::val_type(wired_limit_mb))))? / 1024.0);
        }
        let ram = self.ram(memsize)?;
        Ok(ram * if ram >= 64.0 { 0.75 } else { 2.0 / 3.0 })
    }

    /// `memsize / GIB`
    fn ram(&self, memsize: &Val) -> PyResult<f64> {
        let m = num(memsize).ok_or_else(|| PyExc::new("TypeError", format!("unsupported operand type(s) for /: '{}' and 'int'", io::val_type(memsize))))?;
        if self.gib == 0 {
            return Err(PyExc::new("ZeroDivisionError", "division by zero"));
        }
        Ok(m / self.gib as f64)
    }

    /// `memory_class(memsize)`: 128, 64 or `int(ram)`.
    pub fn memory_class(&self, memsize: &Val) -> PyResult<i128> {
        let ram = self.ram(memsize)?;
        Ok(if ram >= 128.0 {
            128
        } else if ram >= 64.0 {
            64
        } else {
            if !ram.is_finite() {
                return Err(PyExc::new("ValueError", "cannot convert float NaN to integer"));
            }
            ram.trunc() as i128
        })
    }

    /// Measured tok/s on this memory class or a smaller one (a bigger Mac is never slower).
    pub fn speed(model: &Model, klass: &Val) -> PyResult<Val> {
        let mut best: Option<&Val> = None;
        for (c, s) in &model.tok_s {
            if cmp("<=", c, klass)? != Ordering::Greater && !s.is_none() {
                // `max(known)`: the first of equal maxima.
                best = match best {
                    Some(b) if cmp(">", s, b)? != Ordering::Greater => Some(b),
                    _ => Some(s),
                };
            }
        }
        Ok(best.cloned().unwrap_or(Val::Null))
    }

    fn floor(&self, role: &str) -> PyResult<&Val> {
        self.speed_floor.iter().find(|(k, _)| k == role).map(|(_, v)| v).ok_or_else(|| key_error(role))
    }

    pub fn recommend(&self, memsize: &Val, wired_limit_mb: &Val) -> PyResult<Value> {
        let budget = self.gpu_budget_gib(memsize, wired_limit_mb)?;
        let klass = Val::Int(self.memory_class(memsize)?.into());
        let light = self
            .catalog
            .iter()
            .find(|m| io::val_to_value(&m.holder) == json!("light"))
            .ok_or_else(|| PyExc::new("StopIteration", ""))?;
        let fits = cmp("<=", &light.resident_gib, &Val::Float(budget))? != Ordering::Greater;
        let mut roles = Map::new();
        roles.insert("light".into(), if fits { io::val_to_value(&light.tag) } else { Value::Null });
        let mut rejected = Vec::new();
        // Light stays resident for the chat
        let room = budget - num(&light.resident_gib).ok_or_else(|| type_error("-", &Val::Float(budget), &light.resident_gib))?;
        for role in ["medium", "heavy"] {
            let role_val = Val::str(role);
            let mut candidates: Vec<&Model> = self.catalog.iter().filter(|m| m.roles.iter().any(|r| io::val_to_value(r) == json!(role))).collect();
            // key=(rank is None, rank or 0, holder != role); a stable sort, as `sorted`.
            let key = |m: &Model| -> (bool, Val, bool) {
                let rank = if m.rank.truthy() { m.rank.clone() } else { int(0) };
                (m.rank.is_none(), rank, io::val_to_value(&m.holder) != json!(role))
            };
            let mut error = None;
            candidates.sort_by(|a, b| {
                let (ka, kb) = (key(a), key(b));
                ka.0.cmp(&kb.0).then_with(|| match cmp("<", &ka.1, &kb.1) {
                    Ok(o) => o,
                    Err(e) => {
                        error.get_or_insert(e);
                        Ordering::Equal
                    }
                }).then(ka.2.cmp(&kb.2))
            });
            if let Some(e) = error {
                return Err(e);
            }
            let mut chosen: Option<Value> = None;
            for model in candidates {
                let is_holder = io::val_to_value(&model.holder) == io::val_to_value(&role_val);
                let why = if !model.shippable.truthy() {
                    Some(format!("licence: {}", py_str_val(&model.licence)))
                } else if model.rank.is_none() {
                    Some("not measured on the bench yet".to_string())
                } else if cmp(">", &model.resident_gib, &Val::Float(room))? == Ordering::Greater {
                    Some(format!("needs {} GiB, {} GiB free beside Light", py_str_val(&model.resident_gib), fixed1(room)))
                } else if !is_holder && {
                    let s = Globals::speed(model, &klass)?;
                    let s = if s.truthy() { s } else { int(0) };
                    cmp("<", &s, self.floor(role)?)? == Ordering::Less
                } {
                    Some(format!("slower than {} tok/s or unmeasured here", py_str_val(self.floor(role)?)))
                } else {
                    None
                };
                match why {
                    Some(why) => rejected.push(json!({"role": role, "tag": io::val_to_value(&model.tag), "why": why})),
                    None if chosen.is_none() => chosen = Some(io::val_to_value(&model.tag)),
                    None => {}
                }
            }
            roles.insert(role.into(), chosen.unwrap_or(Value::Null));
        }
        let ram = self.ram(memsize)?;
        Ok(json!({
            "ram_gib": ram.round_ties_even() as i128,
            "gpu_budget_gib": pycompat::json::float(round1(budget)),
            "roles": Value::Object(roles),
            "rejected": rejected,
        }))
    }
}

/// How `this_mac` reads a sysctl: `int(sysctl -n NAME)`, 0 when it cannot.
pub trait Sysctl {
    fn sysctl(&self, name: &str) -> PyResult<Val>;
}

/// Production: `sysctlbyname(3)`, read only.
pub struct Native;

impl Sysctl for Native {
    fn sysctl(&self, name: &str) -> PyResult<Val> {
        Ok(Val::Int(read_sysctl(name).unwrap_or(0).into()))
    }
}

/// An integer sysctl through `sysctlbyname(3)` (4- or 8-byte values; `None` otherwise or when
/// the name does not exist). Never writes: `newp` is always null.
pub fn read_sysctl(name: &str) -> Option<i128> {
    let cname = std::ffi::CString::new(name).ok()?;
    let mut buf = [0u8; 8];
    let mut len: libc::size_t = buf.len();
    // SAFETY: `cname` is NUL-terminated, `buf` holds `len` bytes, newp is null with newlen 0.
    let rc = unsafe { libc::sysctlbyname(cname.as_ptr(), buf.as_mut_ptr().cast(), &mut len, std::ptr::null_mut(), 0) };
    if rc != 0 {
        return None;
    }
    match len {
        4 => Some(i128::from(i32::from_ne_bytes(buf[..4].try_into().ok()?))),
        8 => Some(i128::from(u64::from_ne_bytes(buf))),
        _ => None,
    }
}

/// The test bridge: a Python replacement of `subprocess.check_output` gets Python's call;
/// otherwise the native read.
pub struct Bridged<'a>(pub &'a Overrides);

impl Sysctl for Bridged<'_> {
    fn sysctl(&self, name: &str) -> PyResult<Val> {
        let argv = json!(["sysctl", "-n", name]);
        let Some(outcome) = self.0.call("check_output", vec![argv, json!(true), json!(5)]) else {
            return Native.sysctl(name);
        };
        let caught = |e: &PyExc| e.is("OSError") || e.is("ValueError") || e.is("SubprocessError");
        let text = match outcome.and_then(|v| {
            let raw = io::unhex(v.as_str().unwrap_or("")).ok_or_else(|| PyExc::new("TypeError", "check_output replacement"))?;
            io::decode_utf8(&raw)
        }) {
            Ok(t) => t,
            Err(e) if caught(&e) => return Ok(int(0)),
            Err(e) => return Err(e),
        };
        let text = pycompat::text::strip(&text);
        if text.is_empty() {
            return Ok(int(0));
        }
        Ok(match io::py_int(text) {
            Some(i) => Val::Int(i.into()),
            None => int(0),
        })
    }
}

pub fn this_mac(g: &Globals, sys: &dyn Sysctl) -> PyResult<Value> {
    let memsize = sys.sysctl("hw.memsize")?;
    let wired = sys.sysctl("iogpu.wired_limit_mb")?;
    g.recommend(&memsize, &wired)
}

/// `python3 scripts/model_roles.py`: the role table for this Mac, `json.dumps(…, indent=1)`.
pub fn main() -> PyResult<String> {
    Ok(pycompat::json::Dumps::new().indent(1).dumps(&this_mac(&Globals::default(), &Native)?))
}

// ----------------------------------------------------------------------------- bridge

/// A `tok_s` key as the bridge spells it: str keys stay str, others (ints) come NUL-prefixed.
fn key_val(k: &str) -> Val {
    match k.strip_prefix('\u{0}') {
        Some(raw) => io::value_to_val(&serde_json::from_str::<Value>(raw).unwrap_or(Value::Null)),
        None => Val::str(k),
    }
}

fn need<'a>(v: &'a Val, key: &str) -> PyResult<&'a Val> {
    match v {
        Val::Dict(_) => v.get(key).ok_or_else(|| key_error(key)),
        other => Err(PyExc::new("TypeError", format!("'{}' object is not subscriptable", io::val_type(other)))),
    }
}

/// A catalogue entry from its codec-encoded dict.
pub fn model_from(v: &Value) -> PyResult<Model> {
    let v = io::value_to_val(v);
    let roles = match need(&v, "roles")? {
        Val::List(items) => items.clone(),
        Val::Str(s) => s.chars().map(|c| Val::str(c.to_string())).collect(),
        other => return Err(PyExc::new("TypeError", format!("argument of type '{}' is not iterable", io::val_type(other)))),
    };
    let tok_s = match need(&v, "tok_s")? {
        Val::Dict(pairs) => pairs.iter().map(|(k, s)| (key_val(k), s.clone())).collect(),
        other => return Err(PyExc::new("AttributeError", format!("'{}' object has no attribute 'items'", io::val_type(other)))),
    };
    Ok(Model {
        tag: need(&v, "tag")?.clone(),
        roles,
        resident_gib: need(&v, "resident_gib")?.clone(),
        shippable: need(&v, "shippable")?.clone(),
        licence: need(&v, "licence")?.clone(),
        tok_s,
        rank: need(&v, "rank")?.clone(),
        holder: v.get("holder").cloned().unwrap_or(Val::Null),
    })
}

/// The globals a bridge call carries in `_globals` (codec-encoded), else the module's table.
pub fn globals_from(p: &Value) -> PyResult<Globals> {
    let mut g = Globals::default();
    let state = &p["_globals"];
    if let Some(items) = state["CATALOG"].as_array() {
        g.catalog = items.iter().map(model_from).collect::<PyResult<_>>()?;
    }
    if let Val::Dict(pairs) = &io::value_to_val(&state["SPEED_FLOOR"]) {
        g.speed_floor = pairs.clone();
    }
    if let Some(gib) = state["GIB"].as_i64() {
        g.gib = i128::from(gib);
    }
    Ok(g)
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    io::set_bridge_mode();
    let over = Overrides::from_params(p);
    let g = globals_from(p);
    let arg = |name: &str| io::value_to_val(&p[name]);
    let outcome = g.and_then(|g| match function {
        "gpu_budget_gib" => g.gpu_budget_gib(&arg("memsize"), &arg("wired_limit_mb")).map(pycompat::json::float),
        "memory_class" => g.memory_class(&arg("memsize")).map(|c| json!(c)),
        "speed" => Globals::speed(&model_from(&p["model"])?, &arg("klass")).map(|v| io::val_to_value(&v)),
        "recommend" => g.recommend(&arg("memsize"), &arg("wired_limit_mb")),
        "this_mac" => this_mac(&g, &Bridged(&over)),
        // Not a Python function: the native read, for the sysctl differential.
        "read_sysctl" => Ok(read_sysctl(p["name"].as_str().unwrap_or("")).map(|v| json!(v)).unwrap_or(Value::Null)),
        _ => Err(PyExc::new("NotImplementedError", format!("model_roles.{function} is not ported"))),
    });
    Ok(io::reply(outcome))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gib(n: i64) -> Val {
        Val::Int((i128::from(n) * GIB).into())
    }

    fn roles(v: &Value) -> Value {
        v["roles"].clone()
    }

    /// test_model_roles.Roles.test_64_gb_keeps_todays_measured_models
    #[test]
    fn test_64_gb_keeps_todays_measured_models() {
        let got = Globals::default().recommend(&gib(64), &int(0)).unwrap();
        assert_eq!(got["gpu_budget_gib"], json!(48.0));
        assert_eq!(roles(&got), json!({"light": "qwen3.5:9b", "medium": "qwen3.8:27b", "heavy": "qwen3.6:35b-coding"}));
    }

    /// test_model_roles.Roles.test_128_gb_never_picks_a_model_earendel_cannot_ship
    #[test]
    fn test_128_gb_never_picks_a_model_earendel_cannot_ship() {
        let got = Globals::default().recommend(&gib(128), &int(0)).unwrap();
        assert_eq!(got["gpu_budget_gib"], json!(96.0));
        assert_eq!(got["roles"]["heavy"], json!("qwen3.6:35b-coding"));
        let flash: Vec<_> = got["rejected"].as_array().unwrap().iter().filter(|r| r["tag"].as_str().unwrap().contains("Flash-Next")).collect();
        assert_eq!(flash.len(), 1);
        assert!(flash[0]["why"].as_str().unwrap().contains("licence"));
    }

    /// test_model_roles.Roles.test_a_small_mac_keeps_light_only
    #[test]
    fn test_a_small_mac_keeps_light_only() {
        let got = Globals::default().recommend(&gib(36), &int(0)).unwrap();
        assert_eq!(roles(&got), json!({"light": "qwen3.5:9b", "medium": null, "heavy": null}));
        assert_eq!(got["ram_gib"], json!(36));
    }

    /// test_model_roles.Roles.test_explicit_wired_limit_wins_over_the_default_share
    #[test]
    fn test_explicit_wired_limit_wins_over_the_default_share() {
        let got = Globals::default().recommend(&gib(64), &int(56 * 1024)).unwrap();
        assert_eq!(got["gpu_budget_gib"], json!(56.0));
    }

    /// The native read is the value `sysctl -n` prints (the differential compares them on the Mac).
    #[test]
    fn native_sysctl_reads_memsize_and_refuses_unknown_names() {
        assert!(read_sysctl("hw.memsize").unwrap_or(0) > 0);
        assert_eq!(read_sysctl("earendel.no.such.name"), None);
        assert_eq!(read_sysctl("bad\u{0}name"), None);
    }
}
