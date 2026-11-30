//! Port of `scripts/reasoning.py`: choose reasoning from the kind of request, not from the model
//! name.
//!
//! Extraction reads a fact that is already present. Analysis has to connect or explain.
//! Calculation is a verified expression. A tool action is the tool. The measured replies are not
//! special cases of this choice.
//!
//! `progress_of` stays with the task module (it reads a live job object and runtime diagnostics).

use earendel_i18n::{tr, trf};
use crate::calculator::{answer_matches, extract};
use crate::developer_intent::{developer_instruction, developer_request, route_of, Routes, DEVELOPER_LIMIT_S};
use crate::file_contract::{file_instruction, requested_file, restrict_text_export, FILE_FAILURE};
use crate::py::{self, get, truthy};
use crate::rea_intent::rea_request;
use pycompat::pyre;
use pycompat::re::Re;
use pycompat::text::{head, len, rstrip, strip};
use serde_json::{json, Map, Value};
use crate::file_contract::err_raise;

pub const EXTRACTION: &str = "extraction";
pub const ANALYSIS: &str = "analysis";
pub const CALCULATION: &str = "calculation";
pub const TOOL: &str = "tool";
pub const DEVELOPER: &str = "developer";
pub const DEVELOPER_FAILURE: &str = "Il progetto non è stato completato e verificato. Non dichiaro una build o un avvio riuscito.";

pub fn limit_s(kind: &str) -> u64 {
    match kind {
        EXTRACTION => 45,
        CALCULATION => 20,
        ANALYSIS => 120,
        TOOL => 90,
        _ => DEVELOPER_LIMIT_S,
    }
}

// A plain chat reply streams to the person, so its limit counts silence, not length: each
// time the visible answer, its reasoning or its tool calls grow it gets its limit again. Founder,
// 2026-11-29: a slow model is never cut, only a dead engine is. There is no ceiling (until then a
// full-length turn at 8 tokens/s, ≈ 9 h): a turn stops only when nothing arrives for its limit while
// the engine reports no work on it ([`engine_holds`]: not queued, not reading its prompt, not
// generating), or at the person's Stop.
pub const STREAMING: [&str; 2] = [EXTRACTION, ANALYSIS];
// Before its first word the model reads the whole prompt, attachments included. rc1 trial
// (2026-10-29): a 212 KB register (≈ 76K tokens, 2.8 bytes per token) needed ≈ 160 s of reading at
// ≈ 480 tokens/s and the 120 s analysis limit stopped it at 52K tokens. The reading time comes from
// the attachments' size at the slowest measured reading speed (Medium ≈ 85 tokens/s at 89K tokens).
pub const READ_TOKENS_PER_S: f64 = 80.0;
pub const BYTES_PER_TOKEN: f64 = 2.5;

pub fn think(kind: &str) -> bool {
    kind == ANALYSIS
}

// A turn stops only when nothing arrives for its limit while the engine reports no work on it
// ([`engine_holds`]): the texts say so, and what to do next.
pub const EXPIRED: &str = "Questa richiesta si è fermata: non arrivava più niente e il motore dei modelli non stava \
lavorando su di essa. Non uso una risposta parziale. Invia di nuovo il messaggio; se si ferma ancora, riavvia Earendel.";
pub const INCOMPLETE: &str = "Risposta incompleta: si è fermata dopo {seconds} s, quando per {silence} s non è arrivato \
niente e il motore dei modelli non stava lavorando su di essa. Il testo sopra non è completo: invia di nuovo il \
messaggio; se si ferma ancora, riavvia Earendel.";
pub const THOUGHT_EXPIRED: &str = "Questa richiesta si è fermata dopo {seconds} s: Arc stava ragionando e non aveva scritto \
una risposta, poi per {silence} s non è arrivato niente e il motore dei modelli non stava lavorando su di essa. Non uso \
un ragionamento interrotto come risposta. Invia di nuovo il messaggio; se si ferma ancora, riavvia Earendel.";
// After a tool call the turn waits while Open WebUI still runs the tool ([`tool_holds`]); it stops only
// when the tool was no longer running there and the engine was not working on the answer.
pub const TOOLS_EXPIRED: &str = "Questa richiesta si è fermata dopo {seconds} s: Arc aveva usato {tools} strumenti ma non \
aveva ancora scritto una risposta, poi per {silence} s non è arrivato niente: nessuno strumento era più in corso nella chat \
e il motore dei modelli non stava lavorando sulla risposta. Non uso una risposta parziale. Invia di nuovo il messaggio; se \
si ferma ancora, riavvia Earendel.";
pub const TOOL_EXPIRED: &str = "Questa richiesta si è fermata dopo {seconds} s: Arc aveva usato 1 strumento ma non aveva \
ancora scritto una risposta, poi per {silence} s non è arrivato niente: lo strumento non era più in corso nella chat e il \
motore dei modelli non stava lavorando sulla risposta. Non uso una risposta parziale. Invia di nuovo il messaggio; se si \
ferma ancora, riavvia Earendel.";
pub const ENDED_EMPTY: &str = "Arc ha terminato senza scrivere una risposta{after}. Non invento un risultato: \
riprova la domanda.";
pub const CANCELLED: &str = "Richiesta annullata.";
pub const UNVERIFIED: &str = "Non ho un calcolo verificato per questa richiesta. Non invento il numero.";
pub const FAILED: &str = "La richiesta non è riuscita.";
pub const MARKER: &str = "Calcolo verificato da Earendel:";
pub const UNVERIFIED_MARK: &str = "Calcolo non verificato da Earendel.";
pub const REA_SYSTEM: &str = "La richiesta REA è gestita dal job host: analisi statica, nessuna esecuzione o modifica del target.";
/// What the model is told in the English app (2026-11-29); a system message with either marker is
/// already marked.
pub const MARKER_EN: &str = "Calculation verified by Earendel:";
pub const UNVERIFIED_MARK_EN: &str = "Calculation not verified by Earendel.";
pub const REA_SYSTEM_EN: &str = "The REA request is handled by the host job: static analysis, no run or change of the target.";

fn tool_request() -> &'static Re {
    pyre!(concat!(
        r"(?i)(?:",
        r"\b(?:crea|creare|costruisc\w*|costruire|metti\w*|mettere|salva|salvare|esporta|esportare)\b.{0,48}\b(?:file|nota|pdf|documento|csv|foglio)\b|",
        r"\b(?:create|save|export)\b.{0,48}\b(?:file|note|pdf|document|csv|sheet)\b",
        r")"
    ))
}

/// The person asks to look something up on the web. The answer must come from the search, so the
/// turn thinks: without thinking, Heavy answered from memory and named a source it never opened
/// (live final27, 2026-11-02). A verb of looking, at most two words, then the place.
fn web_request() -> &'static Re {
    pyre!(concat!(
        r"(?i)\b(?:cerca\w*|guarda\w*|controlla\w*|verifica\w*|search\w*|look|check)\b(?:\s+\w+){0,2}?\s+",
        r"(?:(?:in|su|sulla)\s+rete|(?:sul|nel|on\s+the|the)\s+web|web|online|on-line|(?:su|in|on\s+the)\s+internet)\b"
    ))
}

/// `WEB_REQUEST`: the message asks to search the web.
pub fn asks_for_web(text: &str) -> bool {
    web_request().is_search(text)
}

fn analysis_request() -> &'static Re {
    pyre!(concat!(
        r"(?i)(?:",
        r"\b(?:spiega|spiegami|riassumi|riassumere|confronta|paragona|analizza|perch[eé]|motiva|valuta)\b|",
        r"\b(?:explain|summarize|summarise|compare|analyze|analyse|why|discuss)\b",
        r")"
    ))
}

fn copy_request() -> &'static Re {
    pyre!(concat!(
        r"(?i)(?:",
        r"rispondi\s+(?:soltanto|solo|esclusivamente)|",
        r"scrivi\s+(?:soltanto|solo|esattamente)|",
        r"copia\s+(?:soltanto|solo)|",
        r"reply\s+(?:with\s+)?only|",
        r"respond\s+(?:with\s+)?only|",
        r"answer\s+(?:with\s+)?only|",
        r"write\s+only",
        r")"
    ))
}

fn lookup() -> &'static Re {
    pyre!(r"(?i)\b(?:codice|code|nome|name|data|date|titolo|title|quantit[aà]|citt[aà]|city|parola|word|numero|number|cifra)\b")
}

fn in_source() -> &'static Re {
    pyre!(r"(?i)(?:nel documento|nel file|nel testo|nell['’]allegato|in the (?:file|document|attachment|text)|on the page)")
}

fn calc_intent() -> &'static Re {
    pyre!(r"(?i)\b(?:calcola|calculate|compute|quanto\s+fa|quanto\s+vale)\b")
}

/// Words that name code: a question about code that computes something («in quali righe si calcola la
/// media») asks where it is computed, not for the value (live final27s, 2026-11-03).
fn names_code() -> &'static Re {
    pyre!(concat!(
        r"(?i)\b(?:righ[ae]|line|lines|funzion\w*|function\w*|codice|code|script|progett\w*|project|modul\w*|module|",
        r"metod\w*|method\w*|class[ei]|class|variabil\w*|variable\w*|sorgent\w*)\b"
    ))
}

/// Asking for a calculation in more words ("…e fammi vedere i passaggi") still names one
/// expression; a date is not one (2026-12-25 would compute 1989).
fn calc_words() -> &'static Re {
    pyre!(r"(?i)\b(?:calcol\w*|calculat\w*|comput\w*|quanto\s+(?:fa|fanno|vale|viene))\b")
}

fn date() -> &'static Re {
    pyre!(r"\d{1,4}([-/.])\d{1,2}\1\d{1,4}")
}

fn question() -> &'static Re {
    pyre!(r"(?i)\?|\b(?:perch[eé]|come\s+mai|why|how|quale|qual\s+[eè]|what|which)\b")
}

#[derive(Debug, Clone, PartialEq)]
pub struct Decision {
    pub kind: &'static str,
    pub verified: String,
    pub expression: String,
    /// What the chat shows for a verified calculation (its steps); the value otherwise.
    pub shown: String,
}

impl Decision {
    pub fn new(kind: &'static str) -> Self {
        Decision { kind, verified: String::new(), expression: String::new(), shown: String::new() }
    }
    pub fn with(kind: &'static str, verified: &str, expression: &str) -> Self {
        Decision { kind, verified: verified.to_string(), expression: expression.to_string(), shown: verified.to_string() }
    }
    fn calculation(found: &crate::calculator::CalcResult) -> Self {
        Decision { kind: CALCULATION, verified: found.text.clone(), expression: found.expression.clone(), shown: found.shown.clone() }
    }
    pub fn think(&self) -> bool {
        think(self.kind)
    }
    pub fn limit_s(&self) -> u64 {
        limit_s(self.kind)
    }
    pub fn calculation_ok(&self) -> bool {
        self.kind == CALCULATION && !self.verified.is_empty()
    }
    pub fn to_value(&self) -> Value {
        json!({"kind": self.kind, "verified": self.verified, "expression": self.expression})
    }
}

/// One kind for this request. Thinking follows the kind.
///
/// routed: the request router already decided this is not a developer job, so
/// the keyword developer rules must not overrule it.
pub fn choose(text: &str, has_files: bool, routed: bool, routes: &Routes) -> Decision {
    let body = json!({"user_message": text});
    if rea_request(&body).map(|v| truthy(&v)).unwrap_or(false)
        || (!routed && developer_request(&body, true, routes).map(|v| truthy(&v)).unwrap_or(false))
    {
        return Decision::new(DEVELOPER);
    }
    let found = extract(text, false);
    let embedded = extract(text, true);
    if asks_for_web(text) {
        return Decision::new(ANALYSIS);
    }
    if tool_request().is_search(text) {
        let mut verified = "";
        let mut expression = "";
        if let Some(e) = embedded.as_ref() {
            if e.ok && len(text) <= 240 {
                verified = &e.text;
                expression = &e.expression;
            }
        }
        return Decision::with(TOOL, verified, expression);
    }
    // A calculation is a value the calculator produced. A request to compute that it cannot work out
    // (an area, a loan instalment, a price, a division by zero) is the model's to answer, with its
    // tools and thinking: as a calculation it lost them and its answer was replaced by «Non ho un
    // calcolo verificato» (audit 2026-11-29; LEARNINGS 2026-11-03, CHANGELOG H-008).
    if let Some(found) = found {
        return if found.ok { Decision::calculation(&found) } else { Decision::new(ANALYSIS) };
    }
    if let Some(e) = embedded.as_ref() {
        if e.ok && calc_words().is_search(text) && !date().is_search(text) {
            return Decision::calculation(e);
        }
    }
    if calc_intent().is_search(text) && !names_code().is_search(text) {
        return Decision::new(ANALYSIS);
    }
    if analysis_request().is_search(text) {
        return Decision::new(ANALYSIS);
    }
    if copy_request().is_search(text) {
        return Decision::new(EXTRACTION);
    }
    if has_files && (lookup().is_search(text) || in_source().is_search(text)) {
        return Decision::new(EXTRACTION);
    }
    if question().is_search(text) {
        return Decision::new(ANALYSIS);
    }
    Decision::new(EXTRACTION)
}

/// `_text_of`.
pub fn text_of(content: &Value) -> String {
    match content {
        Value::String(s) => s.clone(),
        Value::Array(parts) => {
            let mut out: Vec<String> = Vec::new();
            for part in parts {
                if let Value::String(s) = part {
                    out.push(s.clone());
                } else if part.is_object() && py::str_in(get(part, "type"), &["text", "input_text"]) {
                    let text = get(part, "text");
                    out.push(if truthy(text) { py::py_str(text) } else { String::new() });
                }
            }
            out.into_iter().filter(|p| !p.is_empty()).collect::<Vec<_>>().join("\n")
        }
        _ => String::new(),
    }
}

/// The question this turn is answering.
///
/// The window often sends that question as user_message and puts only the
/// standing instructions in messages. Reading messages alone misses it.
pub fn latest_user_text(body: &Value) -> String {
    if !body.is_object() {
        return String::new();
    }
    let direct = get(body, "user_message");
    if let Some(s) = direct.as_str() {
        if !strip(s).is_empty() {
            return s.to_string();
        }
    }
    if direct.is_object() {
        let text = text_of(get(direct, "content"));
        if !strip(&text).is_empty() {
            return text;
        }
    }
    let messages = match get(body, "messages").as_array() {
        Some(m) => m,
        None => return String::new(),
    };
    for message in messages.iter().rev() {
        if !message.is_object() || get(message, "role").as_str() != Some("user") {
            continue;
        }
        return text_of(get(message, "content"));
    }
    String::new()
}

pub fn has_files(body: &Value) -> bool {
    if !body.is_object() {
        return false;
    }
    let mut groups: Vec<&Vec<Value>> = Vec::new();
    if let Some(files) = get(body, "files").as_array() {
        groups.push(files);
    }
    let metadata = get(body, "metadata");
    if let Some(files) = get(metadata, "files").as_array() {
        groups.push(files);
    }
    let direct = get(body, "user_message");
    if let Some(files) = get(direct, "files").as_array() {
        groups.push(files);
    }
    for message in py::list(get(body, "messages")) {
        if let Some(files) = get(message, "files").as_array() {
            groups.push(files);
        }
    }
    groups.iter().any(|g| g.iter().any(|item| item.is_object() && get(item, "type").as_str() == Some("file")))
}

/// Bytes of the documents attached to the chat (each file once; images are not read as text).
pub fn attachment_bytes(body: &Value) -> u64 {
    if !body.is_object() {
        return 0;
    }
    let mut groups: Vec<&Vec<Value>> = Vec::new();
    for files in [get(body, "files"), get(get(body, "metadata"), "files"), get(get(body, "user_message"), "files")] {
        if let Some(files) = files.as_array() {
            groups.push(files);
        }
    }
    for message in py::list(get(body, "messages")) {
        if let Some(files) = get(message, "files").as_array() {
            groups.push(files);
        }
    }
    let mut seen: Vec<String> = Vec::new();
    let mut total = 0u64;
    for item in groups.iter().flat_map(|g| g.iter()) {
        if !item.is_object() || get(item, "type").as_str() != Some("file") {
            continue;
        }
        let file = get(item, "file");
        let kind = [get(item, "content_type"), get(get(file, "meta"), "content_type")].iter().find_map(|v| v.as_str()).unwrap_or("");
        if kind.starts_with("image/") {
            continue;
        }
        let id = [get(item, "id"), get(file, "id")].iter().find_map(|v| v.as_str()).unwrap_or("").to_string();
        if !id.is_empty() {
            if seen.contains(&id) {
                continue;
            }
            seen.push(id);
        }
        let size = [get(item, "size"), get(get(file, "meta"), "size"), get(file, "size")].iter().find_map(|v| v.as_f64()).unwrap_or(0.0);
        total += size.max(0.0) as u64;
    }
    total
}

/// A prompt this short is read in a few seconds: its messages add no reading time.
pub const READ_FREE_TOKENS: u64 = 4096;

/// Bytes of the request's message text (strings and text parts): a text pasted into the message and
/// the earlier turns are read again before the first word, like an attachment.
pub fn message_bytes(body: &Value) -> u64 {
    let mut total = 0u64;
    for message in py::list(get(body, "messages")) {
        match get(message, "content") {
            Value::String(text) => total += text.len() as u64,
            Value::Array(parts) => {
                total += parts.iter().filter_map(|p| get(p, "text").as_str()).map(|t| t.len() as u64).sum::<u64>();
            }
            _ => {}
        }
    }
    total
}

/// Seconds the model may spend reading the attachments and a long prompt before its first word
/// (audit 2026-11-29: a long pasted text or conversation had none). Attached text the chat already
/// inlined may count twice: that only lengthens the allowance before the first word.
pub fn read_s(body: &Value) -> u64 {
    let free = READ_FREE_TOKENS as f64 * BYTES_PER_TOKEN;
    let prompt = (message_bytes(body) as f64 - free).max(0.0);
    ((attachment_bytes(body) as f64 + prompt) / BYTES_PER_TOKEN / READ_TOKENS_PER_S).ceil() as u64
}


/// `_ensure_system`.
/// `Err` is the `AttributeError` Python raises when a non-dict message is reached in the second loop.
pub fn ensure_system(body: &mut Value, text: &str) -> Result<(), String> {
    let probe = head(text, 28).to_string();
    let messages = match body.get_mut("messages").and_then(Value::as_array_mut) {
        Some(m) => m,
        None => return Ok(()),
    };
    for message in messages.iter() {
        if message.is_object() {
            let content = get(message, "content");
            let content = if truthy(content) { py::py_str(content) } else { String::new() };
            if content.contains(&probe) {
                return Ok(());
            }
        }
    }
    for message in messages.iter_mut() {
        if !message.is_object() {
            return Err(format!("AttributeError: '{}' object has no attribute 'get'", py_type(message)));
        }
        if get(message, "role").as_str() == Some("system") {
            if let Some(content) = get(message, "content").as_str().map(str::to_string) {
                if [MARKER, UNVERIFIED_MARK, MARKER_EN, UNVERIFIED_MARK_EN].iter().any(|m| content.contains(m)) {
                    return Ok(());
                }
                message["content"] = Value::String(format!("{}\n{}", rstrip(&content), text));
                return Ok(());
            }
        }
    }
    messages.insert(0, json!({"role": "system", "content": text}));
    Ok(())
}

/// Python's type name of a JSON value, for error messages.
fn py_type(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) if n.is_f64() || n.to_string().contains(['.', 'e', 'E']) => "float",
        Value::Number(_) => "int",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}

fn merge_features(body: &mut Value, base: Value) {
    let mut features = base.as_object().cloned().unwrap_or_default();
    features.insert("web_search".into(), Value::Bool(false));
    features.insert("memory".into(), Value::Bool(false));
    body["features"] = Value::Object(features);
}

fn decide(body: &Value, routes: &Routes) -> (Decision, Option<Value>, Option<Value>) {
    let rea = rea_request(body).filter(truthy);
    let developer = rea.clone().or_else(|| developer_request(body, true, routes).filter(truthy));
    let contract = if rea.is_some() { None } else { requested_file(body, routes).filter(truthy) };
    let decision = if developer.is_some() {
        Decision::new(DEVELOPER)
    } else if contract.is_some() {
        Decision::new(TOOL)
    } else {
        choose(&latest_user_text(body), has_files(body), route_of(body, None, routes).is_some(), routes)
    };
    (decision, developer, contract)
}

/// Set thinking on this request and name a verified value when there is one.
///
/// `Err` carries a Python exception from the file contract (`Type: message`), as in Python.
pub fn apply_request(body: &mut Value, routes: &Routes) -> Result<Decision, String> {
    if !body.is_object() {
        return Ok(choose("", false, false, routes));
    }
    let (decision, developer, contract) = decide(body, routes);
    if !get(body, "options").is_object() {
        body["options"] = json!({});
    }
    body["options"]["think"] = Value::Bool(decision.think());
    body["think"] = Value::Bool(decision.think());
    if let Some(developer) = developer.as_ref() {
        body["tool_ids"] = json!([]);
        let base = get(body, "features").clone();
        merge_features(body, if truthy(&base) { base } else { json!({}) });
        let map = body.as_object_mut().unwrap();
        for key in ["tools", "functions", "tool_choice", "function_call", "tool_servers"] {
            map.shift_remove(key);
        }
        let text = if get(developer, "skill_id").as_str() == Some("rea.static.feature") {
            earendel_i18n::pick(REA_SYSTEM, REA_SYSTEM_EN).to_string()
        } else {
            developer_instruction(developer)
        };
        ensure_system(body, &text)?;
    } else if let Some(contract) = contract.as_ref() {
        if truthy(get(contract, "skill_id")) {
            restrict_text_export(body, contract)?;
        }
        body["tool_ids"] = json!(["write_file"]);
        let base = get(body, "features").clone();
        merge_features(body, if truthy(&base) { base } else { json!({}) });
        let mut instruction = file_instruction(contract)?;
        // A file made from a web page: the file path keeps the web tools (Open WebUI offers fetch_url
        // and search_web with the web_search feature), and the model is told to read first.
        if !truthy(get(contract, "skill_id")) && crate::file_contract::names_web_source(&latest_user_text(body)) {
            body["features"]["web_search"] = json!(true);
            instruction = format!("{instruction} {}", earendel_i18n::pick(crate::file_contract::WEB_FILE_NOTE, crate::file_contract::WEB_FILE_NOTE_EN));
        }
        ensure_system(body, &instruction)?;
    }
    if decision.kind == CALCULATION {
        // Exact local arithmetic needs neither search-query generation nor tools.
        // Those pre-generation tasks delay the result and can swallow cancellation.
        let features = get(body, "features").clone();
        if features.is_object() {
            merge_features(body, features);
        }
        body["tool_ids"] = json!([]);
    }
    if !decision.verified.is_empty() {
        let marker = earendel_i18n::pick(MARKER, MARKER_EN);
        let only = earendel_i18n::pick("Scrivi soltanto quel valore, senza ricalcolarlo.", "Write only that value, without calculating it again.");
        ensure_system(body, &format!("{marker} {}. {only}", decision.verified))?;
    } else if decision.kind == CALCULATION {
        ensure_system(body, &format!("{} {}", earendel_i18n::pick(UNVERIFIED_MARK, UNVERIFIED_MARK_EN), tr(UNVERIFIED)))?;
    }
    Ok(decision)
}

/// A fast reply is not accepted unless the calculator verified that number.
pub fn model_answer_passes(user_text: &str, answer: &str, has_files: bool, routes: &Routes) -> bool {
    let decision = choose(user_text, has_files, false, routes);
    if decision.kind != CALCULATION || decision.verified.is_empty() {
        return false;
    }
    answer_matches(answer, &decision.verified)
}

fn num(v: &Value) -> Option<f64> {
    v.as_f64()
}

/// The turn's own silence limit (attach_decision's, its reading time aside), else its kind's.
fn plain_limit(turn: &Value, kind: &str) -> f64 {
    num(get(turn, "plain_limit_s")).unwrap_or(limit_s(kind) as f64)
}

fn kind_of(turn: &Value) -> Option<&str> {
    get(turn, "kind").as_str()
}

/// A growing visible answer, a new tool call or growing reasoning is progress: give the turn its
/// limit again, up to the ceiling. Reasoning counts for every kind (founder, 2026-11-29: no cap on
/// thinking, so a calculation or a tool turn that reasons is not silent either); a visible answer
/// and tool calls only for the streaming kinds, as before. A file-contract turn keeps its limit.
pub fn extend(turn: &mut Value, prose: &str, now: f64) {
    let Some(kind) = kind_of(turn).map(str::to_string) else { return };
    if truthy(get(turn, "file_contract")) {
        return;
    }
    if !STREAMING.contains(&kind.as_str()) {
        let streamed = num(get(turn, "streamed_chars")).unwrap_or(0.0);
        let seen = num(get(turn, "streamed_extended")).unwrap_or(0.0);
        if streamed <= seen {
            return;
        }
        turn["streamed_extended"] = json!(streamed as i64);
        renew(turn, &kind, now);
        return;
    }
    // Progress is the visible answer growing or a new tool call: a turn still calling tools is
    // working, not silent (live final28m: stopped at the 45 s extraction limit after one tool).
    let shown = num(get(turn, "shown_chars")).unwrap_or(0.0);
    let chars = len(prose);
    let tools = num(get(turn, "tools_seen")).unwrap_or(0.0);
    let counted = num(get(turn, "tools_extended")).unwrap_or(0.0);
    // The whole streamed message, reasoning included (recall.rs sets it).
    let streamed = num(get(turn, "streamed_chars")).unwrap_or(0.0);
    let streamed_seen = num(get(turn, "streamed_extended")).unwrap_or(0.0);
    if chars as f64 <= shown && tools <= counted && streamed <= streamed_seen {
        return;
    }
    turn["shown_chars"] = json!(chars.max(shown as usize));
    turn["tools_extended"] = json!(tools.max(counted) as i64);
    turn["streamed_extended"] = json!(streamed.max(streamed_seen) as i64);
    renew(turn, &kind, now);
}

/// The turn's whole silence limit again from `now`, never earlier than its deadline already is.
fn renew(turn: &mut Value, kind: &str, now: f64) {
    let started = num(get(turn, "started_at")).unwrap_or(now);
    let deadline = num(get(turn, "deadline")).unwrap_or(now);
    let new_deadline = deadline.max(now + plain_limit(turn, kind));
    turn["deadline"] = pycompat::json::float(new_deadline);
    turn["limit_s"] = pycompat::json::float(new_deadline - started);
}

/// The engine still holds this turn, so it is not silent (founder, 2026-11-29: a slow model is never
/// cut, only a dead engine is): the engine reports it in progress under the turn's own message id
/// (`working`: waiting for a slot or a model load, reading its prompt or generating, until its request
/// ends, ends with the engine's process or loses its caller); or, before the first streamed text, the
/// engine queues it behind other work on a busy model (`queued`) or reads its prompt (`reading`,
/// already attributed to this turn, processed < total). Each time the turn gets its whole limit again,
/// with no ceiling. A turn the engine reports nothing for (a dead engine, or a request that is gone)
/// moves nothing and expires once its limit passes with nothing new.
pub fn engine_holds(turn: &mut Value, reading: &Value, queued: bool, working: bool, now: f64) {
    let Some(kind) = kind_of(turn).map(str::to_string) else { return };
    let started_streaming = num(get(turn, "shown_chars")).unwrap_or(0.0) > 0.0 || num(get(turn, "streamed_chars")).unwrap_or(0.0) > 0.0;
    let reads = matches!((get(reading, "total").as_i64(), get(reading, "processed").as_i64()), (Some(total), Some(done)) if done < total);
    // The queue and the reading name no turn: they are this turn's only before its first text.
    if !working && (started_streaming || !(queued || reads)) {
        return;
    }
    renew(turn, &kind, now);
}

/// A tool call of this turn has not returned and Open WebUI still runs the turn's reply (its task for the
/// chat is listed): the silence is the tool's work (a slow fetch_url or search), not a dead engine, so the
/// turn gets its whole limit again (review of 2026-11-29: a slow tool cut the answer at its silence limit
/// while the engine held no request). Once Open WebUI runs it no more, nothing moves and the turn expires.
pub fn tool_holds(turn: &mut Value, now: f64) {
    let Some(kind) = kind_of(turn).map(str::to_string) else { return };
    renew(turn, &kind, now);
}

fn outcome(outcome: &str, text: &str, accept: bool, wait: bool, replaced: bool) -> Value {
    json!({"outcome": outcome, "text": text, "accept": accept, "wait": wait, "replaced": replaced})
}

/// What streamed stays, declared incomplete; reasoning alone is never shown as an answer.
pub fn expired(turn: &Value, prose: &str, now: f64) -> Value {
    let started = num(get(turn, "started_at")).unwrap_or(now);
    let seconds = (now - started).trunc() as i64;
    let silence = kind_of(turn).map(|k| plain_limit(turn, k).trunc() as i64).unwrap_or(0).to_string();
    let streaming = kind_of(turn).map(|k| STREAMING.contains(&k)).unwrap_or(false);
    let shown_value = get(turn, "shown");
    let source = if truthy(shown_value) { py::py_str(shown_value) } else { prose.to_string() };
    let mut shown = if streaming { strip(&source).to_string() } else { String::new() };
    if !shown.is_empty() {
        if shown.matches("```").count() % 2 == 1 {
            shown.push_str("\n```");
        }
        let notice = tr(INCOMPLETE).replace("{seconds}", &seconds.to_string()).replace("{silence}", &silence);
        let mut out = outcome("scaduta", &format!("{shown}\n\n---\n\n{notice}"), false, false, true);
        // Python's dict order: outcome, text, notice, accept, wait, replaced.
        let map = out.as_object_mut().unwrap();
        let mut ordered = Map::new();
        for key in ["outcome", "text"] {
            ordered.insert(key.into(), map[key].clone());
        }
        ordered.insert("notice".into(), Value::String(notice));
        for key in ["accept", "wait", "replaced"] {
            ordered.insert(key.into(), map[key].clone());
        }
        return Value::Object(ordered);
    }
    let tools = num(get(turn, "tools_seen")).unwrap_or(0.0) as i64;
    if tools > 0 {
        let template = if tools == 1 { tr(TOOL_EXPIRED) } else { tr(TOOLS_EXPIRED) };
        let text = template.replace("{seconds}", &seconds.to_string()).replace("{tools}", &tools.to_string()).replace("{silence}", &silence);
        return outcome("scaduta", &text, false, false, true);
    }
    if streaming && truthy(get(turn, "thought_seen")) {
        let text = tr(THOUGHT_EXPIRED).replace("{seconds}", &seconds.to_string()).replace("{silence}", &silence);
        return outcome("scaduta", &text, false, false, true);
    }
    outcome("scaduta", tr(EXPIRED), false, false, true)
}

/// Open WebUI closed the reply with no visible text and no tool still running: nothing more will
/// stream, so the turn ends now instead of at its limit (live final27c, 2026-11-02: 100 s of empty
/// wait after the model's last call). A calculation still publishes its verified number.
pub fn ended_empty(turn: &Value, now: f64) -> Value {
    if kind_of(turn) == Some(CALCULATION) {
        return resolution(turn, "", true, now);
    }
    let tools = num(get(turn, "tools_seen")).unwrap_or(0.0) as i64;
    let after = match tools {
        1 => tr(", dopo aver usato 1 strumento").to_string(),
        n if n > 1 => trf!(", dopo aver usato {} strumenti", n),
        _ => String::new(),
    };
    outcome("fallita", &tr(ENDED_EMPTY).replace("{after}", &after), false, false, true)
}

/// What may be shown. A wrong number, a timeout, and a failure stay declared.
pub fn resolution(turn: &Value, prose: &str, finished: bool, now: f64) -> Value {
    if get(turn, "outcome").as_str() == Some("annullata")
        || (truthy(get(turn, "cancelled")) && get(turn, "phase").as_str() == Some("annullata"))
    {
        return outcome("annullata", tr(CANCELLED), false, false, false);
    }
    let kind = kind_of(turn);
    let deadline = get(turn, "deadline");
    let late = !deadline.is_null() && num(deadline).map(|d| now >= d).unwrap_or(false);
    let verified_value = get(turn, "verified");
    let verified = if truthy(verified_value) { py::py_str(verified_value) } else { String::new() };
    let shown_value = get(turn, "verified_text");
    let shown = if truthy(shown_value) { py::py_str(shown_value) } else { verified.clone() };

    if kind == Some(DEVELOPER) {
        if late || truthy(get(turn, "error")) {
            return outcome("fallita", tr(DEVELOPER_FAILURE), false, false, true);
        }
        // Only the host developer job can publish a verified project receipt.
        return outcome("", "", false, true, false);
    }
    if kind == Some(CALCULATION) {
        if !finished && !late {
            return outcome("", "", false, true, false);
        }
        if verified.is_empty() {
            return outcome("fallita", tr(UNVERIFIED), false, false, true);
        }
        if answer_matches(prose, &verified) {
            return outcome("risposta", &shown, true, false, false);
        }
        // Never cancel the provider during first-chat initialization. Once it
        // finishes (or the deadline expires), publish the authoritative result.
        return outcome("risposta", &shown, false, false, true);
    }
    if truthy(get(turn, "file_contract")) {
        if late || truthy(get(turn, "error")) {
            return outcome("fallita", tr(FILE_FAILURE), false, false, true);
        }
        return outcome("", "", false, true, false);
    }
    if late {
        return expired(turn, prose, now);
    }
    if finished && !prose.is_empty() {
        return outcome("risposta", prose, true, false, false);
    }
    if truthy(get(turn, "error")) {
        return outcome("fallita", tr(FAILED), false, false, true);
    }
    outcome("", "", false, true, false)
}

pub fn attach_decision(turn: &mut Value, body: &Value, now: f64, routes: &Routes) -> Decision {
    let (decision, developer, contract) = decide(body, routes);
    let route = route_of(body, None, routes).map(|r| r.value);
    let field = |name: &str| {
        route
            .as_ref()
            .map(|r| get(r, name))
            .filter(|v| truthy(v))
            .cloned()
            .unwrap_or_else(|| Value::String(String::new()))
    };
    let read = if STREAMING.contains(&decision.kind) { read_s(body) } else { 0 };
    let limit = decision.limit_s() + read;
    turn["read_s"] = json!(read);
    turn["plain_limit_s"] = json!(decision.limit_s());
    turn["developer_contract"] = developer.unwrap_or(Value::Null);
    turn["file_contract"] = contract.unwrap_or(Value::Null);
    turn["route"] = field("route");
    turn["route_source"] = field("source");
    turn["kind"] = json!(decision.kind);
    turn["think"] = json!(decision.think());
    turn["limit_s"] = json!(limit);
    turn["deadline"] = pycompat::json::float(now + limit as f64);
    turn["started_at"] = pycompat::json::float(now);
    turn["phase"] = json!(if decision.kind == CALCULATION { "calcolo" } else { "inoltro" });
    turn["verified"] = json!(decision.verified);
    turn["verified_text"] = json!(decision.shown);
    turn["outcome"] = json!("");
    turn["notice"] = json!("");
    turn["settled"] = json!(false);
    decision
}

fn routes_of(p: &Value) -> Routes {
    Routes::from_value(&p["_routes"])
}

fn f(p: &Value, name: &str) -> f64 {
    p[name].as_f64().unwrap_or(0.0)
}

fn s<'a>(p: &'a Value, name: &str) -> &'a str {
    p[name].as_str().unwrap_or("")
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    Ok(match function {
        "choose" => choose(s(p, "text"), truthy(&p["has_files"]), truthy(&p["routed"]), &routes_of(p)).to_value(),
        "_text_of" => json!(text_of(&p["content"])),
        "latest_user_text" => json!(latest_user_text(&p["body"])),
        "has_files" => json!(has_files(&p["body"])),
        "_ensure_system" => {
            let mut body = p["body"].clone();
            match ensure_system(&mut body, s(p, "text")) {
                Ok(()) => json!({"result": null, "body": body}),
                Err(e) => err_raise(&e),
            }
        }
        "apply_request" => {
            let mut body = p["body"].clone();
            match apply_request(&mut body, &routes_of(p)) {
                Ok(decision) => json!({"result": decision.to_value(), "body": body}),
                Err(e) => err_raise(&e),
            }
        }
        "model_answer_passes" => json!(model_answer_passes(s(p, "user_text"), s(p, "answer"), truthy(&p["has_files"]), &routes_of(p))),
        "extend" => {
            let mut turn = p["turn"].clone();
            extend(&mut turn, s(p, "prose"), f(p, "now"));
            json!({"result": null, "turn": turn})
        }
        "expired" => expired(&p["turn"], s(p, "prose"), f(p, "now")),
        "resolution" => resolution(&p["turn"], s(p, "prose"), truthy(&p["finished"]), f(p, "now")),
        "attach_decision" => {
            let mut turn = p["turn"].clone();
            let decision = attach_decision(&mut turn, &p["body"], f(p, "now"), &routes_of(p));
            json!({"result": decision.to_value(), "turn": turn})
        }
        _ => return Err(format!("reasoning.{function} is not ported")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Live final27 (2026-11-02): a request to look something up on the web was an extraction, so
    /// thinking was off and Heavy answered from memory, naming a source it never opened.
    #[test]
    fn an_explicit_web_search_thinks() {
        let routes = Routes::default();
        for text in ["Controlla online l'orario del prossimo treno per Bologna.", "Cerca su internet la ricetta del pesto e dimmela in breve.",
                     "Guarda sul web quanto costa un abbonamento annuale al museo.", "Look it up online: when does the library open on Sunday.",
                     "Search the web for the latest stable Rust release, in one line.", "Cerca sul web il prezzo del biglietto e dimmi solo la cifra che trovi."] {
            let decision = choose(text, false, true, &routes);
            assert_eq!(decision.kind, ANALYSIS, "{text}");
            assert!(decision.think(), "{text}");
        }
        for text in ["Il mio negozio vende online.", "Correggi questa frase: lavoro online da casa.", "Ho controllato la rete wifi di casa."] {
            assert!(!choose(text, false, true, &routes).think(), "{text}");
        }
    }

    /// Live final27s, 2026-11-03: «…in quali righe si calcola la media dei voti…» became a calculation
    /// and ended «Non ho un calcolo verificato». A question about code that computes something is not a
    /// request to compute it.
    #[test]
    fn a_question_about_code_that_computes_is_not_a_calculation() {
        let routes = Routes::default();
        for text in ["Nel progetto trova in quali file e in quali righe si calcola la media dei voti, e mostrami quelle righe senza cambiare nulla.",
                     "In quale funzione si calcola il totale?", "Which function computes the average in the script?"] {
            assert_ne!(choose(text, false, true, &routes).kind, CALCULATION, "{text}");
        }
        assert_eq!(choose("calcola 17 * 23", false, true, &routes).kind, CALCULATION);
    }

    /// Live 2026-11-29 (chat 37c30017): «earendel.io dovresti consultare e scrivermi ora il pdf» is one
    /// request, read the page and make the file. A file turn whose request names a page, a site or the web
    /// keeps the web tools (Open WebUI's fetch_url and search_web come with web_search) and is told to read
    /// first; any other file turn keeps them off as before.
    #[test]
    fn a_file_made_from_a_web_page_keeps_the_web_tools() {
        let routes = Routes::default();
        let routed = |text: &str| json!({"messages": [{"role": "user", "content": text}], "features": {"web_search": false, "memory": true},
            "earendel_route": {"route": "file", "file_format": "pdf", "text_sha256": pycompat::text::sha256_hex(text.as_bytes())}});
        for text in ["earendel.io dovresti consultare e scrivermi ora il pdf",
                     "mi scrivi un pdf con una presentazione carina di questo progetto earendel? cercalo sul web se non riesci a sapere in che contesto sei",
                     "Make a PDF presentation from https://example.org/guide",
                     "Read the website and turn it into a Word document"] {
            let mut body = routed(text);
            apply_request(&mut body, &routes).unwrap();
            assert_eq!(body["tool_ids"], json!(["write_file"]), "{text}");
            assert_eq!(body["features"], json!({"web_search": true, "memory": false}), "{text}");
            assert!(body["messages"][0]["content"].as_str().unwrap().contains("fetch_url"), "{text}: {body}");
        }
        for text in ["Make a PDF of the procedure we discussed", "fammi un pdf con il procedimento", "Save it as report.pdf"] {
            let mut body = routed(text);
            apply_request(&mut body, &routes).unwrap();
            assert_eq!(body["features"], json!({"web_search": false, "memory": false}), "{text}");
            assert!(!body["messages"][0]["content"].as_str().unwrap().contains("fetch_url"), "{text}");
        }
    }

    /// Audit 2026-11-29: «calcola / calculate / compute / quanto fa / quanto vale» with nothing the
    /// calculator can work out was still a calculation: tools and web search went off, the limit was
    /// 20 s and the model's answer was replaced by «Non ho un calcolo verificato». Only a value the
    /// calculator produced is a calculation; any other such request is the model's to answer, thinking.
    #[test]
    fn a_request_to_compute_with_no_arithmetic_is_the_models_to_answer() {
        let routes = Routes::default();
        for text in ["Calcola l'area di un cerchio di raggio 5", "Quanto vale un Bitcoin oggi?",
                     "Calculate the monthly payment on a 200,000 loan at 3% over 20 years",
                     "Compute how many litres a tank of 3 by 2 by 1.5 metres holds", "Quanto fa 10 diviso 0?",
                     "Calcola la media di 4, 6 e 8", "Calcola quanto spendo in un anno a 40 euro al mese"] {
            let decision = choose(text, false, true, &routes);
            assert_eq!((decision.kind, decision.think(), decision.verified.as_str()), (ANALYSIS, true, ""), "{text}");
            let mut body = json!({"messages": [{"role": "user", "content": text}], "tool_ids": ["web_search"],
                                  "features": {"web_search": true, "memory": true}});
            apply_request(&mut body, &routes).unwrap();
            assert_eq!(body["tool_ids"], json!(["web_search"]), "{text}");
            assert_eq!(body["features"], json!({"web_search": true, "memory": true}), "{text}");
            assert!(!body["messages"].to_string().contains(UNVERIFIED_MARK), "{text}: {body}");
            let mut turn = json!({});
            attach_decision(&mut turn, &json!({"messages": [{"role": "user", "content": text}]}), 0.0, &routes);
            let answer = "The model's own answer, with its steps.";
            let decided = resolution(&turn, answer, true, 5.0);
            assert_eq!((decided["outcome"].clone(), decided["text"].clone(), decided["accept"].clone()), (json!("risposta"), json!(answer), json!(true)), "{text}");
        }
        // What the calculator works out stays verified.
        for (text, value) in [("Quanto fa 6 × 7?", "42"), ("calcola 17 * 23", "391")] {
            let decision = choose(text, false, true, &routes);
            assert_eq!((decision.kind, decision.verified.as_str()), (CALCULATION, value), "{text}");
        }
    }

    /// Live final28m: «Arc aveva usato 1 strumenti»; one tool is «1 strumento», in English «1 tool».
    #[test]
    fn one_tool_reads_singular_in_both_languages() {
        let turn = json!({"kind": EXTRACTION, "started_at": 0.0, "tools_seen": 1});
        let text = |english: bool| {
            earendel_i18n::FORCED.with(|f| f.set(Some(english)));
            let out = expired(&turn, "", 45.5);
            earendel_i18n::FORCED.with(|f| f.set(None));
            out["text"].as_str().unwrap().to_string()
        };
        assert!(text(false).contains("aveva usato 1 strumento ma"), "{}", text(false));
        assert!(text(true).contains("had used 1 tool but"), "{}", text(true));
        for (english, singular, plural) in [(false, "1 strumento.", "2 strumenti."), (true, "1 tool.", "2 tools.")] {
            for (count, expected) in [(1, singular), (2, plural)] {
                let state = json!({"kind": EXTRACTION, "tools_seen": count});
                let message = earendel_i18n::in_language(english, || ended_empty(&state, 45.5));
                assert!(message["text"].as_str().unwrap().contains(expected), "{message}");
            }
        }
        let two = json!({"kind": EXTRACTION, "started_at": 0.0, "tools_seen": 2});
        assert!(expired(&two, "", 45.5)["text"].as_str().unwrap().contains("2 strumenti ma"));
    }

    /// Live final28m: a project-session turn was stopped at the 45 s extraction limit while it was
    /// still calling tools. A new tool call is progress, as a growing answer is: the limit starts
    /// again. Founder, 2026-11-29: with no ceiling (the old «never past the ceiling» expectation was
    /// the defect: a turn still making progress was cut ≈ 9 h after it started).
    #[test]
    fn a_new_tool_call_gives_the_turn_its_limit_again() {
        let mut turn = json!({"kind": EXTRACTION, "started_at": 0.0, "deadline": 45.0});
        turn["tools_seen"] = json!(1);
        extend(&mut turn, "", 40.0);
        assert_eq!(turn["deadline"].as_f64(), Some(85.0), "{turn}");
        extend(&mut turn, "", 80.0);
        assert_eq!(turn["deadline"].as_f64(), Some(85.0), "the same tool count is no new progress");
        turn["tools_seen"] = json!(2);
        extend(&mut turn, "", 100_000.0);
        assert_eq!(turn["deadline"].as_f64(), Some(100_045.0), "no ceiling: {turn}");
    }

    /// Founder, 2026-11-29: no cap on thinking, so reasoning that streams is progress (before, a
    /// reasoning with nothing visible was cut at the plain limit).
    #[test]
    fn streaming_reasoning_gives_the_turn_its_limit_again() {
        let mut turn = json!({"kind": ANALYSIS, "started_at": 0.0, "deadline": 120.0});
        turn["streamed_chars"] = json!(5000);
        extend(&mut turn, "", 110.0);
        assert_eq!(turn["deadline"].as_f64(), Some(230.0), "{turn}");
        extend(&mut turn, "", 200.0);
        assert_eq!(turn["deadline"].as_f64(), Some(230.0), "no new tokens, no new limit");
        // Every kind: a calculation that reasons is not silent either; a visible answer alone does
        // not extend it (as before).
        let mut calc = json!({"kind": CALCULATION, "started_at": 0.0, "deadline": 20.0});
        extend(&mut calc, "12", 15.0);
        assert_eq!(calc["deadline"].as_f64(), Some(20.0));
        calc["streamed_chars"] = json!(300);
        extend(&mut calc, "", 15.0);
        assert_eq!(calc["deadline"].as_f64(), Some(35.0), "{calc}");
        let mut file = json!({"kind": ANALYSIS, "started_at": 0.0, "deadline": 120.0, "file_contract": {"x": 1}, "streamed_chars": 900});
        extend(&mut file, "", 110.0);
        assert_eq!(file["deadline"].as_f64(), Some(120.0), "a file-contract turn keeps its limit");
    }

    /// rc1 trial 2026-10-29 (Q19): a 212 KB register was cut on the 120 s analysis limit while
    /// the model was still reading it; the limit now adds the attachments' reading time.
    #[test]
    fn a_long_attachment_gets_its_reading_time() {
        let file = json!({"type": "file", "id": "f1", "size": 212_806, "file": {"id": "f1", "meta": {"size": 212_806}}});
        let body = json!({"model": "qwen3.6:35b-coding", "files": [file.clone()],
                          "user_message": {"files": [file]},
                          "messages": [{"role": "user", "content": "chi è oggi l'amministratore?"}]});
        assert_eq!(attachment_bytes(&body), 212_806);
        assert_eq!(read_s(&body), 1065);
        let mut turn = json!({});
        let decision = attach_decision(&mut turn, &body, 100.0, &Routes::new());
        assert_eq!(decision.kind, ANALYSIS);
        assert_eq!(turn["read_s"], json!(1065));
        assert_eq!(turn["limit_s"], json!(120 + 1065));
        let image = json!({"type": "file", "id": "i1", "size": 9_000_000, "content_type": "image/png"});
        assert_eq!(attachment_bytes(&json!({"files": [image]})), 0);
        let mut plain = json!({});
        let kind = attach_decision(&mut plain, &json!({"messages": [{"role": "user", "content": "ciao"}]}), 100.0, &Routes::new()).kind;
        assert_eq!((plain["read_s"].clone(), plain["limit_s"].clone()), (json!(0), json!(limit_s(kind))));
    }

    /// Audit 2026-11-29: a long text pasted into the message, or a long conversation read again, had
    /// no reading time: only attachments counted, and the watcher expired the turn before its first word.
    #[test]
    fn a_long_pasted_text_gets_its_reading_time() {
        let pasted = "riga di un registro lungo, ".repeat(20_000);
        let body = json!({"messages": [{"role": "user", "content": "Riassumi questo testo"},
                                       {"role": "assistant", "content": "Va bene."},
                                       {"role": "user", "content": [{"type": "text", "text": pasted}]}]});
        let free = READ_FREE_TOKENS as f64 * BYTES_PER_TOKEN;
        let expected = ((pasted.len() as f64 + 29.0 - free) / BYTES_PER_TOKEN / READ_TOKENS_PER_S).ceil() as u64;
        assert_eq!(read_s(&body), expected);
        assert!(expected > 2000, "{expected}");
        // A short conversation is read in a few seconds: nothing added.
        assert_eq!(read_s(&json!({"messages": [{"role": "user", "content": "ciao, come va?"}]})), 0);
    }

    /// Audit 2026-11-29: an answer queued behind a job's turn on the one model, or a prompt still being
    /// read, was silence to the watcher and expired at 45 / 120 s («Questa richiesta è scaduta») though
    /// nothing was wrong. While the engine holds the turn the deadline moves; an empty reading (a dead
    /// engine, or nothing for this turn) moves nothing, so a really silent turn still expires.
    /// Founder, 2026-11-29: a turn the engine reports in progress by its id (`working`) is never cut,
    /// after its first text too and with no ceiling (the old «never past the ceiling» was the defect).
    #[test]
    fn a_turn_the_engine_still_holds_is_not_silent() {
        let routes = Routes::new();
        let fresh = || {
            let mut turn = json!({});
            attach_decision(&mut turn, &json!({"messages": [{"role": "user", "content": "Riassumi in una riga la trama di Amleto"}]}), 100.0, &routes);
            turn
        };
        let first = fresh();
        let limit = first["plain_limit_s"].as_f64().unwrap();
        assert_eq!(first["deadline"].as_f64(), Some(100.0 + limit));
        // Queued for 200 s: still alive at its limit, with its whole limit from now.
        let mut queued = fresh();
        let now = 100.0 + limit + 150.0;
        engine_holds(&mut queued, &json!({}), true, false, now);
        assert_eq!(queued["deadline"].as_f64(), Some(now + limit));
        assert_eq!(queued["limit_s"].as_f64(), Some(now + limit - 100.0));
        assert!(expired_at(&queued, 100.0 + limit + 1.0) == false);
        // Reading the prompt (processed < total) is the same.
        let mut reading = fresh();
        engine_holds(&mut reading, &json!({"total": 90_000, "processed": 40_000}), false, false, 140.0);
        assert_eq!(reading["deadline"].as_f64(), Some(140.0 + limit));
        // A finished read, an empty reading or text already streaming: nothing moves.
        for (reading, streamed) in [(json!({"total": 90_000, "processed": 90_000}), 0), (json!({}), 0), (json!({"total": 9, "processed": 1}), 12)] {
            let mut turn = fresh();
            turn["streamed_chars"] = json!(streamed);
            engine_holds(&mut turn, &reading, false, false, 140.0);
            assert_eq!(turn["deadline"].as_f64(), Some(100.0 + limit), "{reading}");
        }
        // Generating, after text came (a long tool call shows nothing until it is whole): alive, with
        // no ceiling however long it has run.
        let mut generating = fresh();
        generating["streamed_chars"] = json!(500);
        let late = 100.0 + 1_000_000.0;
        engine_holds(&mut generating, &json!({}), false, true, late);
        assert_eq!(generating["deadline"].as_f64(), Some(late + limit));
        // A dead engine (nothing reported) leaves it to expire at its deadline.
        engine_holds(&mut generating, &json!({}), false, false, late + limit - 1.0);
        assert!(expired_at(&generating, late + limit));
        let said = expired(&generating, "", late + limit);
        let text = said["text"].as_str().unwrap();
        assert!(text.contains("il motore dei modelli non stava lavorando") && text.contains("riavvia Earendel"), "{text}");
    }

    fn expired_at(turn: &Value, now: f64) -> bool {
        now >= turn["deadline"].as_f64().unwrap()
    }

    // S4 row 7 (2026-10-29): a calculation asked with words and "show me the steps" was refused
    // as unverified because the extra words were not wrapper words.
    #[test]
    fn worded_calculation_with_other_words_is_verified_with_its_steps() {
        let routes = Routes::default();
        let text = "Calcola 12 per 4 meno 30 diviso 5 e spiegami ogni passaggio, grazie";
        let decided = choose(text, false, false, &routes);
        assert_eq!((decided.kind, decided.verified.as_str()), (CALCULATION, "42"));
        let mut turn = json!({});
        attach_decision(&mut turn, &json!({"messages": [{"role": "user", "content": text}]}), 0.0, &routes);
        let shown = resolution(&turn, "", true, 1.0)["text"].as_str().unwrap().to_string();
        for line in ["12 × 4 = 48", "30 ÷ 5 = 6", "48 − 6 = 42"] {
            assert!(shown.contains(line), "{shown}");
        }
        assert!(shown.ends_with("42"));
        assert_eq!(choose("Quanto fa 6 × 7?", false, false, &routes).shown, "42");
    }

    #[test]
    fn words_around_a_number_that_is_not_arithmetic_stay_unverified() {
        let routes = Routes::default();
        for text in ["Calcola quanti giorni mancano al 2026-12-25", "Come si calcola l'IVA su 100 euro?", "Calcola 3 per 4 e poi 5 per 6"] {
            let decision = choose(text, false, false, &routes);
            assert_eq!(decision.verified, "", "{text}");
            assert_ne!(decision.kind, CALCULATION, "{text}: nothing verified, so not a calculation");
        }
    }
}
