//! How much a model thinks: what each model's chat template understands, the levels a person can
//! choose for it, the defaults per model, and the level a request really ran at.
//!
//! One table for the engine (which maps a request onto what the template reads), the host (the
//! chat's menu, a job's setting) and the job (its journal). It lives here, not in the engine crate,
//! because the engine depends on the host: both read it from `earendel-core`.
//!
//! Levels are Earendel's words. Where a template has only an on/off switch (`enable_thinking`),
//! a level is a cap on the thinking tokens (`thinking_budget_tokens`, with a closing message so
//! the answer still comes); where a template reads a named effort (`reasoning_effort`), a level is
//! one of the values that template accepts. A model is never sent a variable its template does
//! not read.

use serde_json::{json, Map, Value};

/// A level a person can choose. `tokens` is the cap on thinking where the model has no named
/// effort; `effort` the value its template reads where it has one.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Level {
    pub id: &'static str,
    pub en: &'static str,
    pub it: &'static str,
    pub hint_en: &'static str,
    pub hint_it: &'static str,
    pub tokens: Option<u32>,
    pub effort: Option<&'static str>,
}

/// No thinking: the answer starts at once.
pub const OFF: &str = "spento";
/// The person has not chosen: the host picks a level from the message (chat) or keeps the job's
/// measured rules (jobs).
pub const AUTO: &str = "auto";
/// Thinking on with no cap of its own (a job's turn, bounded by the job's own byte budget).
pub const ON: &str = "acceso";

/// The engine's cap on thinking when the caller sets none, inside the default output of 16,384
/// tokens: 4,096 stay for the answer (engine translate.rs DEFAULT_THINKING_TOKENS).
pub const LONGEST_TOKENS: u32 = 12_288;

/// The chat's token caps (context_budget.THINKING_LEVELS, measured 2026-10-30/11-01: each one a time
/// to the first word at Heavy's slowest chat reasoning, ~16 tokens/s with a long document) and,
/// above them, the longest the engine allows while keeping room for the answer.
pub const BUDGET_LEVELS: [Level; 6] = [
    Level { id: OFF, en: "Off", it: "Spento", hint_en: "answers at once", hint_it: "risponde subito", tokens: None, effort: None },
    Level { id: "minimo", en: "Quick", it: "Rapido", hint_en: "answers almost at once · up to 128 tokens", hint_it: "risponde quasi subito · fino a 128 token", tokens: Some(128), effort: None },
    Level { id: "basso", en: "Balanced", it: "Equilibrato", hint_en: "thinks a little · up to 384 tokens", hint_it: "pensa un poco · fino a 384 token", tokens: Some(384), effort: None },
    Level { id: "medio", en: "Careful", it: "Accurato", hint_en: "thinks more · up to 768 tokens", hint_it: "pensa di più · fino a 768 token", tokens: Some(768), effort: None },
    Level { id: "alto", en: "Deep", it: "Profondo", hint_en: "thinks it through · up to 1,536 tokens", hint_it: "pensa a fondo · fino a 1536 token", tokens: Some(1536), effort: None },
    Level { id: "massimo", en: "Longest", it: "Massimo", hint_en: "thinks as long as it needs · up to 12,288 tokens, slow", hint_it: "pensa quanto gli serve · fino a 12.288 token, lento", tokens: Some(LONGEST_TOKENS), effort: None },
];

/// What a template reads to change how much the model thinks.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Control {
    /// `enable_thinking` true or false; `default_on` is what the template alone does when it is absent
    /// (Qwen: on unless false; Gemma 4: off unless true). llama-server passes true when the caller
    /// says nothing, so the engine treats an absent `think` as on for every family.
    Switch { default_on: bool },
    /// A named effort in `reasoning_effort`: `off` turns thinking off; `values` are the levels
    /// verified for this family, lowest first (empty: only on/off is verified, and on leaves the
    /// template's own default).
    Effort { off: &'static str, values: &'static [Level] },
    /// No switch in the template: it thinks the way it was trained; only the token cap applies.
    Fixed,
    /// A template not read (no metadata, a cloud model, a test): both variables as before
    /// 2026-11-29, on/off only.
    Unknown,
}

/// One line per model family. `matches` are lower-case pieces of the GGUF's `general.architecture`
/// or `general.name` (never the caller's name: `qwen3.8:27b` is Gemma 4 since 2026-11-25).
/// `chat_default` and `job_default` are what a person who never opens the menu gets: [`AUTO`]
/// reproduces the behaviour before 2026-11-29 (chat: the host's adaptive level; jobs: the measured
/// byte budget). The coordinator sets them from the measurements.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Family {
    pub id: &'static str,
    pub title: &'static str,
    pub architectures: &'static [&'static str],
    pub names: &'static [&'static str],
    pub control: Control,
    pub chat_default: &'static str,
    pub job_default: &'static str,
    /// Where the control was read: a template on this Mac, or not verified.
    pub source: &'static str,
}

pub const FAMILIES: [Family; 6] = [
    Family { id: "qwen3.5", title: "Qwen3.5", architectures: &["qwen35"], names: &["qwen3.5"],
        control: Control::Switch { default_on: true }, chat_default: AUTO, job_default: AUTO,
        source: "tokenizer.chat_template of Qwen3.5-4B-Q8_0.gguf (ggml-org 8d43d974), read 2026-11-29" },
    Family { id: "qwen3.6", title: "Qwen3.6", architectures: &["qwen35moe"], names: &["qwen3.6"],
        control: Control::Switch { default_on: true }, chat_default: AUTO, job_default: AUTO,
        source: "tokenizer.chat_template of qwen3.6 35b-a3b-mtp-q8_0 (blob e143bcc4), read 2026-11-29" },
    Family { id: "gemma4", title: "Gemma 4", architectures: &["gemma4"], names: &["gemma-4", "gemma 4"],
        control: Control::Switch { default_on: false }, chat_default: AUTO, job_default: AUTO,
        source: "tokenizer.chat_template of gemma-4-26B-A4B-it-Q8_0.gguf (ggml-org 1ca99aae), read 2026-11-29" },
    // Reads `reasoning_effort` (card: none … max, default 0.9), not `enable_thinking`. The accepted
    // values are not verified (no weights on this Mac): on/off only until they are.
    Family { id: "inkling2", title: "Inkling 2", architectures: &["inkling2"], names: &["inkling"],
        control: Control::Effort { off: "none", values: &[] }, chat_default: AUTO, job_default: AUTO,
        source: "not verified here: docs/research/inkling-2-mini.md (model card); off = \"none\" measured 2026-11-24" },
    // Its template drops «Reasoning effort is set to xhigh» when `enable_thinking` is false
    // (LEARNINGS 2026-11-24); whether it reads a named effort is not verified: on/off only.
    Family { id: "qwen3.8", title: "Qwen3.8", architectures: &["qwen38"], names: &["qwen3.8"],
        control: Control::Switch { default_on: true }, chat_default: AUTO, job_default: AUTO,
        source: "not verified here (no weights on this Mac): LEARNINGS 2026-11-24" },
    Family { id: "qwen3-vl", title: "Qwen3-VL", architectures: &["qwen3vl"], names: &["qwen3-vl"],
        control: Control::Fixed, chat_default: AUTO, job_default: AUTO,
        source: "tokenizer.chat_template of qwen3-vl 8b (blob 9c3e4853): no switch, read 2026-11-29" },
];

/// The family of a GGUF from its metadata: a line of [`FAMILIES`] by architecture, then by name;
/// otherwise one made from what its template reads (on/off only).
pub fn family_of(metadata: Option<&Map<String, Value>>) -> Family {
    let Some(meta) = metadata else { return unknown() };
    let text = |k: &str| meta.get(k).and_then(Value::as_str).unwrap_or("").to_lowercase();
    let (arch, name) = (text("general.architecture"), text("general.name"));
    if let Some(f) = FAMILIES.iter().find(|f| f.architectures.contains(&arch.as_str())) {
        return *f;
    }
    if let Some(f) = FAMILIES.iter().find(|f| f.names.iter().any(|n| name.contains(n))) {
        return *f;
    }
    let template = meta.get("tokenizer.chat_template").and_then(Value::as_str);
    Family { control: control_from_template(template), ..unknown() }
}

/// A template's control when its family is not in the table: on/off by the variable it reads.
pub fn control_from_template(template: Option<&str>) -> Control {
    match template {
        None => Control::Unknown,
        Some(t) if t.contains("reasoning_effort") => Control::Effort { off: "none", values: &[] },
        Some(t) if t.contains("enable_thinking") => Control::Switch { default_on: !t.contains("enable_thinking | default(false)") },
        Some(_) => Control::Fixed,
    }
}

fn unknown() -> Family {
    Family { id: "", title: "", architectures: &[], names: &[], control: Control::Unknown, chat_default: AUTO, job_default: AUTO, source: "not verified: on/off only" }
}

/// Whether a model can think, from what its template reads (its family's line, else the variables
/// in the template), never from a literal marker: Gemma 4 writes `<|think|>`, not `<think>`, and was
/// reported as not thinking, so a job on Medium never reasoned (misura-ragionamento, 2026-11-29).
/// A template that is not read keeps the caller's old guess (`fallback`).
pub fn can_think(metadata: Option<&Map<String, Value>>, fallback: bool) -> bool {
    match family_of(metadata).control {
        Control::Switch { .. } | Control::Effort { .. } => true,
        Control::Fixed => metadata
            .and_then(|m| m.get("tokenizer.chat_template").and_then(Value::as_str))
            .is_some_and(|t| t.contains("<think>") || t.contains("reasoning_content")),
        Control::Unknown => fallback,
    }
}

/// The levels a person can choose for a family, from off to its highest.
pub fn levels(control: Control) -> Vec<Level> {
    match control {
        Control::Effort { off, values } if !values.is_empty() => {
            let mut all = vec![Level { effort: Some(off), ..BUDGET_LEVELS[0] }];
            all.extend_from_slice(values);
            all
        }
        // No switch: it cannot be turned off.
        Control::Fixed => BUDGET_LEVELS[1..].to_vec(),
        _ => BUDGET_LEVELS.to_vec(),
    }
}

/// A level by id among a family's.
pub fn level(control: Control, id: &str) -> Option<Level> {
    levels(control).into_iter().find(|l| l.id == id)
}

/// The nearest level a model has to a level of another model (a chat that changes model): the
/// same id when it has it, else the one at the same place from off to the highest.
pub fn nearest(control: Control, from: Control, id: &str) -> &'static str {
    if id == AUTO {
        return AUTO;
    }
    let to = levels(control);
    if let Some(l) = to.iter().find(|l| l.id == id) {
        return l.id;
    }
    let mine = levels(from);
    let Some(at) = mine.iter().position(|l| l.id == id) else { return AUTO };
    if at == 0 && mine[0].id == OFF {
        return to.iter().find(|l| l.id == OFF).map_or(to[0].id, |l| l.id);
    }
    // Same share of the way from the lowest thinking level to the highest.
    let share = |n: usize, i: usize| if n <= 1 { 1.0 } else { i as f64 / (n - 1) as f64 };
    let thinking_from: Vec<_> = mine.iter().filter(|l| l.id != OFF).collect();
    let thinking_to: Vec<_> = to.iter().filter(|l| l.id != OFF).collect();
    let i = thinking_from.iter().position(|l| l.id == id).unwrap_or(0);
    let s = share(thinking_from.len(), i);
    let j = (s * (thinking_to.len().saturating_sub(1)) as f64).round() as usize;
    thinking_to.get(j).map_or(AUTO, |l| l.id)
}

/// What the engine sends for a request, and the level it ran at.
#[derive(Debug, Clone, PartialEq)]
pub struct Applied {
    /// Template variables (`chat_template_kwargs`) to add.
    pub vars: Map<String, Value>,
    /// llama-server's top-level `reasoning_effort` (the named effort, when one is sent).
    pub effort: Option<String>,
    /// The cap on thinking tokens that holds (`thinking_budget_tokens`), if any.
    pub tokens: Option<u64>,
    /// The level as run: an id of [`levels`] or [`ON`] (on, with a cap that is no level's).
    pub level: String,
}

impl Applied {
    /// The record callers keep: `{"level", "tokens", "effort"}`, with the model's title.
    pub fn record(&self, model: &str) -> Value {
        json!({"model": model, "level": self.level, "tokens": self.tokens, "effort": self.effort})
    }
}

/// Map a request's `think` (bool, a level id, or an effort the template reads; absent: the
/// template's default) and its thinking cap onto what the family's template reads.
/// `cap`: the caller's cap on thinking tokens (options or the job's envelope); `bounded`: the caller
/// bounded the output itself (then the engine adds no cap of its own, as before).
pub fn apply(control: Control, think: &Value, cap: Option<u64>, bounded: bool) -> Applied {
    let mut vars = Map::new();
    let asked = match think {
        Value::Bool(b) => Some(if *b { ON.to_string() } else { OFF.to_string() }),
        Value::String(s) => Some(s.trim().to_lowercase()),
        _ => None,
    };
    let none = |vars| Applied { vars, effort: None, tokens: None, level: OFF.into() };
    let off_asked = asked.as_deref().is_some_and(|a| a == OFF || a == "none" || a == "off" || a == "false");
    if off_asked {
        match control {
            Control::Switch { .. } => {
                vars.insert("enable_thinking".into(), json!(false));
            }
            Control::Effort { off, .. } => {
                vars.insert("reasoning_effort".into(), json!(off));
            }
            Control::Unknown => {
                vars.insert("enable_thinking".into(), json!(false));
                vars.insert("reasoning_effort".into(), json!("none"));
            }
            // Cannot be turned off: it thinks, capped as an «on» request.
            Control::Fixed => return on(control, Map::new(), None, cap, bounded),
        }
        return none(vars);
    }
    let Some(asked) = asked else {
        // No `think`: nothing sent (as before). llama-server then renders with `enable_thinking`
        // true, so even Gemma 4 (whose template defaults to off) thinks (misura-ragionamento,
        // 2026-11-29): reported as on, with the engine's cap.
        return on(control, vars, None, cap, bounded);
    };
    let budget = BUDGET_LEVELS.iter().find(|l| l.id == asked && l.tokens.is_some());
    match control {
        Control::Switch { .. } => {
            vars.insert("enable_thinking".into(), json!(true));
        }
        Control::Unknown => {
            vars.insert("enable_thinking".into(), json!(true));
            // A template not read: a word that is no level of ours goes on as the effort, as before.
            if budget.is_none() && asked != ON {
                vars.insert("reasoning_effort".into(), json!(asked));
                let mut a = on(control, vars, None, cap, bounded);
                a.effort = Some(asked.clone());
                a.level = asked;
                return a;
            }
        }
        Control::Effort { values, .. } => {
            if let Some(v) = values.iter().find(|l| l.id == asked || l.effort == Some(asked.as_str())) {
                let effort = v.effort.unwrap_or(v.id).to_string();
                vars.insert("reasoning_effort".into(), json!(effort));
                let mut a = on(control, vars, None, cap, bounded);
                a.effort = Some(effort);
                a.level = v.id.into();
                return a;
            }
            // A level of ours on a model with named efforts: its own default effort, capped.
        }
        Control::Fixed => {}
    }
    on(control, vars, budget.and_then(|l| l.tokens).map(u64::from), cap, bounded)
}

fn on(_control: Control, vars: Map<String, Value>, level_cap: Option<u64>, cap: Option<u64>, bounded: bool) -> Applied {
    // The tighter of the level's cap and the caller's; the engine's own when neither and the
    // caller did not bound the output (as before).
    let tokens = match (level_cap, cap) {
        (Some(a), Some(b)) => Some(a.min(b)),
        (a, b) => a.or(b).or((!bounded).then_some(u64::from(LONGEST_TOKENS))),
    };
    let level = tokens
        .and_then(|t| BUDGET_LEVELS.iter().find(|l| l.tokens.map(u64::from) == Some(t)))
        .map_or(ON, |l| l.id)
        .to_string();
    Applied { vars, effort: None, tokens, level }
}

/// A level's plain name for a person, in English or Italian (`ON`: «On»/«Acceso»).
pub fn name(id: &str, english: bool) -> String {
    let found = BUDGET_LEVELS.iter().chain(FAMILIES.iter().flat_map(|f| match f.control {
        Control::Effort { values, .. } => values.iter(),
        _ => [].iter(),
    })).find(|l| l.id == id);
    match (found, id) {
        (Some(l), _) => (if english { l.en } else { l.it }).to_string(),
        (None, ON) => (if english { "On" } else { "Acceso" }).to_string(),
        (None, AUTO) => (if english { "Automatic" } else { "Automatico" }).to_string(),
        (None, other) => other.to_string(),
    }
}

/// The table for the page and Settings: per family its levels and defaults.
pub fn describe(family: &Family) -> Value {
    let levels: Vec<Value> = levels(family.control).iter().map(|l| json!({
        "id": l.id, "en": l.en, "it": l.it, "hint_en": l.hint_en, "hint_it": l.hint_it, "tokens": l.tokens,
    })).collect();
    let control = match family.control {
        Control::Switch { .. } => "switch",
        Control::Effort { values, .. } if !values.is_empty() => "effort",
        Control::Effort { .. } => "effort_on_off",
        Control::Fixed => "fixed",
        Control::Unknown => "unknown",
    };
    json!({"family": family.id, "control": control, "levels": levels, "chat_default": family.chat_default,
           "job_default": family.job_default, "source": family.source})
}

#[cfg(test)]
mod tests {
    use super::*;

    fn meta(arch: &str, name: &str, template: &str) -> Map<String, Value> {
        let mut m = Map::new();
        m.insert("general.architecture".into(), json!(arch));
        m.insert("general.name".into(), json!(name));
        m.insert("tokenizer.chat_template".into(), json!(template));
        m
    }

    #[test]
    fn the_family_comes_from_the_file_not_the_callers_name() {
        // Arc's Medium is called qwen3.8:27b but its file is Gemma 4.
        assert_eq!(family_of(Some(&meta("gemma4", "gemma-4-26B-A4B-it", ""))).id, "gemma4");
        assert_eq!(family_of(Some(&meta("qwen35moe", "", ""))).id, "qwen3.6");
        assert_eq!(family_of(Some(&meta("qwen35", "Qwen3.5-4B", ""))).id, "qwen3.5");
        assert_eq!(family_of(Some(&meta("inkling2", "Inkling-2-Mini", ""))).id, "inkling2");
        // A file the table does not know: on/off by what its template reads.
        let other = family_of(Some(&meta("llama", "x", "{% if reasoning_effort %}")));
        assert_eq!(other.control, Control::Effort { off: "none", values: &[] });
        let other = family_of(Some(&meta("llama", "x", "{%- set enable_thinking = enable_thinking | default(false) -%}")));
        assert_eq!(other.control, Control::Switch { default_on: false });
        assert_eq!(family_of(Some(&meta("llama", "x", "plain"))).control, Control::Fixed);
        assert_eq!(family_of(None).control, Control::Unknown);
    }

    /// Gemma 4's template marks reasoning with `<|think|>` and reads `enable_thinking`: it thinks.
    #[test]
    fn thinking_support_comes_from_what_the_template_reads_not_a_marker() {
        let gemma = meta("gemma4", "gemma-4-26B-A4B-it", "{%- set enable_thinking = enable_thinking | default(false) -%}{{- '<|think|>' -}}");
        assert!(can_think(Some(&gemma), false));
        let new_family = meta("newarch", "New Model", "{%- if enable_thinking %}<|channel|>{% endif %}");
        assert!(can_think(Some(&new_family), false), "a family not in the table, read from its template");
        assert!(!can_think(Some(&meta("newarch", "x", "plain")), true));
        assert!(can_think(Some(&meta("newarch", "x", "<think></think>")), false));
        assert!(can_think(None, true) && !can_think(None, false), "not read: the caller's guess");
    }

    #[test]
    fn a_model_is_never_sent_a_variable_its_template_does_not_read() {
        let qwen = Control::Switch { default_on: true };
        let inkling = FAMILIES[3].control;
        let off = apply(qwen, &json!(false), None, true);
        assert_eq!(Value::Object(off.vars), json!({"enable_thinking": false}));
        let off = apply(inkling, &json!(false), None, true);
        assert_eq!(Value::Object(off.vars), json!({"reasoning_effort": "none"}));
        let on = apply(inkling, &json!(true), None, true);
        assert!(on.vars.is_empty(), "Inkling on keeps its own default effort: {:?}", on.vars);
        let on = apply(qwen, &json!("massimo"), None, false);
        assert_eq!(Value::Object(on.vars.clone()), json!({"enable_thinking": true}));
        assert_eq!((on.tokens, on.level.as_str()), (Some(12_288), "massimo"));
        // An unknown template keeps both, as before.
        let off = apply(Control::Unknown, &json!(false), None, true);
        assert_eq!(Value::Object(off.vars), json!({"enable_thinking": false, "reasoning_effort": "none"}));
    }

    #[test]
    fn the_applied_level_is_what_ran_not_what_was_asked() {
        let qwen = Control::Switch { default_on: true };
        // The chat filter's cap (Profondo) and a follow-up on a read document (128).
        assert_eq!(apply(qwen, &json!(true), Some(1536), false).level, "alto");
        assert_eq!(apply(qwen, &json!("massimo"), Some(128), false).level, "minimo");
        // A job's turn: the caller bounds the output and caps nothing: on, no level's cap.
        let job = apply(qwen, &json!(true), None, true);
        assert_eq!((job.level.as_str(), job.tokens), (ON, None));
        // No `think`: llama-server turns thinking on even for Gemma 4, whose template defaults to off;
        // the engine's cap stays (as before).
        let absent = apply(Control::Switch { default_on: false }, &Value::Null, None, false);
        assert_eq!((absent.level.as_str(), absent.tokens), ("massimo", Some(12_288)));
        assert!(absent.vars.is_empty());
        // A model that cannot be turned off reports that it thought.
        assert_ne!(apply(Control::Fixed, &json!(false), None, false).level, OFF);
    }

    #[test]
    fn named_efforts_are_sent_only_when_verified() {
        const VALUES: [Level; 2] = [
            Level { id: "low", en: "Low", it: "Basso", hint_en: "", hint_it: "", tokens: None, effort: Some("low") },
            Level { id: "high", en: "High", it: "Alto", hint_en: "", hint_it: "", tokens: None, effort: Some("high") },
        ];
        let effort = Control::Effort { off: "none", values: &VALUES };
        let a = apply(effort, &json!("high"), None, false);
        assert_eq!((Value::Object(a.vars), a.effort.as_deref(), a.level.as_str()), (json!({"reasoning_effort": "high"}), Some("high"), "high"));
        assert_eq!(levels(effort).iter().map(|l| l.id).collect::<Vec<_>>(), [OFF, "low", "high"]);
        // An effort not verified for the family: the template's default, never the raw value.
        let a = apply(effort, &json!("xhigh"), None, false);
        assert!(a.vars.is_empty() && a.effort.is_none(), "{a:?}");
    }

    #[test]
    fn changing_model_keeps_the_nearest_level() {
        const VALUES: [Level; 2] = [
            Level { id: "low", en: "Low", it: "Basso", hint_en: "", hint_it: "", tokens: None, effort: Some("low") },
            Level { id: "high", en: "High", it: "Alto", hint_en: "", hint_it: "", tokens: None, effort: Some("high") },
        ];
        let qwen = Control::Switch { default_on: true };
        let effort = Control::Effort { off: "none", values: &VALUES };
        assert_eq!(nearest(qwen, qwen, "medio"), "medio");
        assert_eq!(nearest(effort, qwen, "massimo"), "high");
        assert_eq!(nearest(effort, qwen, "minimo"), "low");
        assert_eq!(nearest(effort, qwen, OFF), OFF);
        assert_eq!(nearest(qwen, effort, "high"), "massimo");
        assert_eq!(nearest(qwen, effort, "low"), "minimo");
        assert_eq!(nearest(qwen, effort, AUTO), AUTO);
        // A model that cannot be turned off: its lowest.
        assert_eq!(nearest(Control::Fixed, qwen, OFF), "minimo");
    }

    #[test]
    fn the_defaults_reproduce_the_behaviour_before_the_choice() {
        for f in FAMILIES {
            assert_eq!((f.chat_default, f.job_default), (AUTO, AUTO), "{}", f.id);
        }
    }
}
