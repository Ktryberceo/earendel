//! Port of `scripts/frontend_prototype.py`: EAR-102 bounded local frontend prototypes, model data,
//! trusted executable code.
//!
//! Also holds the small Python-compat helpers this port and `file_contract`/`rea_intent` share:
//! a `json.loads` with Python's grammar ([`py_json_loads`]), base64, `html.escape`, and the
//! bridge conventions for bytes, exceptions and lone surrogates (STATE.md D4).

use crate::py::{get, truthy};
use pycompat::json::Dumps;
use pycompat::pyre;
use pycompat::re::{Found, Re, I, S};
use pycompat::text::{len, sha256_hex, strip, strip_chars};
use serde_json::{json, Map, Number, Value};
use std::collections::BTreeMap;

pub const FRONTEND_ID: &str = "frontend.prototype.create";
pub const FRONTEND_VERSION: &str = "1.0.0";
pub const FRONTEND_SPEC_ERROR: &str = "prototype_spec_invalid";
pub const CONTRACT_ERROR: &str = "prototype_contract_invalid";
pub const FRONTEND_INPUT_ERROR: &str = "Per creare il prototipo usa: Crea un prototipo frontend chiamato nome.html con questo brief:, seguito da un solo blocco ```text di 1\u{2013}4096 byte UTF-8.";
pub const FRONTEND_UNAVAILABLE: &str = "Prototipo frontend non disponibile: verifica modello locale e strumenti Earendel aggiornati.";
pub const FRONTEND_INSTRUCTION: &str = "Crea un prototipo frontend locale per il brief validato di questa richiesta. Chiama write_file con content contenente SOLO un oggetto JSON valido, senza Markdown o HTML. Il server costruisce e verifica il file HTML con un renderer sicuro. Schema esatto (nessun campo aggiuntivo): {\"version\":1,\"title\":\"titolo\",\"description\":\"descrizione\",\"layout\":\"catalog\",\"accent\":\"indigo\",\"items\":[]}. layout deve essere catalog, form o faq; accent indigo, teal, amber o rose. Rispetta esattamente titolo, nomi, quantit\u{e0}, categorie, risposte e tipi dei campi richiesti nel brief. Non aggiungere altri elementi, non espandere i nomi, non cambiare numeri, accenti o punteggiatura. Le categorie devono essere copiate letteralmente: non abbreviare, tradurre o correggere i valori. Se una FAQ elenca Etichetta (risposta), question \u{e8} soltanto Etichetta e answer \u{e8} soltanto risposta, senza trasformare le etichette in domande o aggiungere spiegazioni, giorni, condizioni o altri fatti. Prima della chiamata controlla ciascun valore rispetto al brief. Le descrizioni devono essere generiche: non inventare potenze, dimensioni, materiali, prezzi, certificazioni o altre specifiche tecniche non fornite nel brief. Usa 1\u{2013}12 elementi: se il brief elenca elementi, inserisci soltanto quelli. Per catalog ogni elemento ha esattamente {\"title\":\"titolo\",\"description\":\"descrizione\",\"tag\":\"categoria\"}; per form {\"label\":\"etichetta\",\"type\":\"text\",\"required\":true}, con type text, email o textarea e required booleano; per faq {\"question\":\"domanda\",\"answer\":\"risposta\"}. Titolo, etichetta e domanda: massimo 120 caratteri; descrizione e risposta: 800; categoria: 40. Sono prototipi dimostrativi: catalogo filtrabile, modulo con validazione locale o FAQ espandibili. Nessuna API, invio, acquisto, pubblicazione, immagine esterna o JavaScript personalizzato. Il nome del file \u{e8} gi\u{e0} acquisito dal server. Non usare altri strumenti. Chiama write_file una sola volta. Dopo il risultato ok:true, il lavoro \u{e8} concluso: non richiamare alcuno strumento e non generare altro JSON. Termina subito con una breve frase che invita a usare Scarica. Se il risultato \u{e8} un errore, termina riportando l\u{2019}errore. Attendi il risultato dello strumento prima di dichiarare il file disponibile.";
/// [`FRONTEND_INSTRUCTION`] in the English app (2026-11-29): the same rules in the same order.
pub const FRONTEND_INSTRUCTION_EN: &str = "Create a local frontend prototype for this request's validated brief. Call write_file with content containing ONLY a valid JSON object, with no Markdown or HTML. The server builds and checks the HTML file with a safe renderer. Exact schema (no extra fields): {\"version\":1,\"title\":\"title\",\"description\":\"description\",\"layout\":\"catalog\",\"accent\":\"indigo\",\"items\":[]}. layout must be catalog, form or faq; accent indigo, teal, amber or rose. Keep exactly the title, names, quantities, categories, answers and field types requested in the brief. Do not add other items, do not expand the names, do not change numbers, accents or punctuation. Categories must be copied literally: do not shorten, translate or correct the values. If a FAQ lists Label (answer), question is only Label and answer is only answer, without turning the labels into questions or adding explanations, days, conditions or other facts. Before the call check each value against the brief. Descriptions must be generic: do not invent power, sizes, materials, prices, certifications or other technical specifications not given in the brief. Use 1\u{2013}12 items: if the brief lists items, put in only those. For catalog each item has exactly {\"title\":\"title\",\"description\":\"description\",\"tag\":\"category\"}; for form {\"label\":\"label\",\"type\":\"text\",\"required\":true}, with type text, email or textarea and required a boolean; for faq {\"question\":\"question\",\"answer\":\"answer\"}. Title, label and question: at most 120 characters; description and answer: 800; category: 40. These are demonstration prototypes: a filterable catalog, a form with local validation or expandable FAQs. No API, sending, purchase, publication, external image or custom JavaScript. The file's name is already acquired by the server. Do not use other tools. Call write_file only once. After the ok:true result, the work is done: do not call any tool again and do not generate more JSON. End at once with a short sentence inviting to use Download. If the result is an error, end by reporting the error. Wait for the tool's result before declaring the file available.";
pub const FP_CSS: &str = "*{box-sizing:border-box} :root{font-family:system-ui,-apple-system,BlinkMacSystemFont,\"Segoe UI\",sans-serif;color:#23282d;background:#f4f4f0;line-height:1.5}body{margin:0}button,input,textarea,select{font:inherit}button{cursor:pointer}a,button,input,textarea,select{outline-offset:4px} :focus-visible{outline:3px solid var(--accent)}header{background:#fff;border-bottom:1px solid #ddd;padding:18px max(24px,calc((100vw - 1120px)/2));display:flex;justify-content:space-between;align-items:center;gap:16px}.brand{font-size:16px;font-weight:750;display:flex;align-items:center;gap:10px}.mark{height:24px;width:24px;border-radius:7px;background:var(--accent);display:inline-block}.local{font-size:12px;color:#59625f}.local:before{content:\"\";display:inline-block;background:#358168;width:7px;height:7px;border-radius:50%;margin-right:7px}main{max-width:1120px;margin:auto;padding:60px 24px 44px}.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--accent);font-weight:750}h1{font-size:clamp(32px,5vw,56px);line-height:1.08;letter-spacing:-.045em;max-width:850px;margin:14px 0 18px}h2{font-size:20px;letter-spacing:-.02em}.description{color:#59625f;font-size:18px;max-width:760px;white-space:pre-wrap}.workspace{margin-top:36px}.toolbar{display:flex;gap:16px;align-items:end;margin-bottom:22px}.field{display:grid;gap:8px;font-size:14px;font-weight:600}.toolbar .field:first-child{flex:1}.field input,.field select,.field textarea{width:100%;border:1px solid #b8bfba;border-radius:8px;padding:12px;background:#fff;color:#23282d;min-width:0}.field textarea{min-height:120px;resize:vertical}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}.card,.form-panel,.faq{background:#fff;border:1px solid #d8ded7;border-radius:14px;padding:24px}.card{display:flex;flex-direction:column;gap:12px}.card h2,.card p{margin:0}.card p,.answer{color:#59625f;white-space:pre-wrap;overflow-wrap:anywhere}.tag{font-size:12px;color:var(--accent);font-weight:650}.card button{margin-top:auto;align-self:flex-start}.button{border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:8px;padding:11px 18px;font-weight:650}.secondary{background:#fff;color:var(--accent)}.form-panel{max-width:700px}.form-panel .field{margin-bottom:20px}.form-actions{display:flex;gap:12px;flex-wrap:wrap}.note{color:#59625f;font-size:13px}.status{min-height:28px;margin:18px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}.faq{padding:0;overflow:hidden;max-width:850px}.faq-item+.faq-item{border-top:1px solid #d8ded7}.question{width:100%;text-align:left;border:0;background:#fff;color:#23282d;padding:22px 24px;display:flex;justify-content:space-between;gap:16px;font-weight:650}.question:after{content:\"+\";color:var(--accent)}.question[aria-expanded=\"true\"]:after{content:\"\u{2212}\"}.answer{padding:0 24px 24px;margin:0}footer{max-width:1120px;padding:22px 24px 38px;margin:auto;border-top:1px solid #d8ded7;color:#59625f;font-size:12px}[hidden]{display:none!important}@media(max-width:850px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:560px){main{padding-top:36px}.grid{grid-template-columns:1fr}.toolbar{align-items:stretch;flex-direction:column}header{padding:16px 24px}.local{max-width:100px}.card,.form-panel{padding:20px}}";
pub const FP_JS: &str = "\"use strict\";\nconst status=document.getElementById(\"status\");\nconst search=document.getElementById(\"search\");\nif(search){const filter=document.getElementById(\"filter\");const cards=Array.from(document.querySelectorAll(\".card\"));const apply=()=>{let shown=0;const q=search.value.toLocaleLowerCase().trim();for(const card of cards){const visible=(!q||card.textContent.toLocaleLowerCase().includes(q))&&(!filter.value||card.dataset.tag===filter.value);card.hidden=!visible;if(visible)shown++;}status.textContent=shown===1?\"1 risultato\":shown?shown+\" risultati\":\"Nessun risultato. Modifica la ricerca o la categoria.\";};search.addEventListener(\"input\",apply);filter.addEventListener(\"change\",apply);document.querySelectorAll(\".detail\").forEach(button=>button.addEventListener(\"click\",()=>{status.textContent=\"Selezionato: \"+button.closest(\".card\").querySelector(\"h2\").textContent+\". Dimostrazione locale: nessun acquisto o invio effettuato.\";}));apply();}\nconst form=document.getElementById(\"demo-form\");\nif(form){form.addEventListener(\"submit\",event=>{event.preventDefault();status.textContent=\"Dati validi. Dimostrazione completata localmente: nessun dato inviato o salvato.\";});form.addEventListener(\"reset\",()=>{status.textContent=\"Modulo ripristinato.\";});}\ndocument.querySelectorAll(\".question\").forEach(button=>button.addEventListener(\"click\",()=>{const expanded=button.getAttribute(\"aria-expanded\")===\"true\";button.setAttribute(\"aria-expanded\",String(!expanded));document.getElementById(button.getAttribute(\"aria-controls\")).hidden=expanded;}));";
pub const FP_JS_EN: &str = "\"use strict\";\nconst status=document.getElementById(\"status\");\nconst search=document.getElementById(\"search\");\nif(search){const filter=document.getElementById(\"filter\");const cards=Array.from(document.querySelectorAll(\".card\"));const apply=()=>{let shown=0;const q=search.value.toLocaleLowerCase().trim();for(const card of cards){const visible=(!q||card.textContent.toLocaleLowerCase().includes(q))&&(!filter.value||card.dataset.tag===filter.value);card.hidden=!visible;if(visible)shown++;}status.textContent=shown===1?\"1 result\":shown?shown+\" results\":\"No results. Change the search or the category.\";};search.addEventListener(\"input\",apply);filter.addEventListener(\"change\",apply);document.querySelectorAll(\".detail\").forEach(button=>button.addEventListener(\"click\",()=>{status.textContent=\"Selected: \"+button.closest(\".card\").querySelector(\"h2\").textContent+\". Local demonstration: nothing bought or sent.\";}));apply();}\nconst form=document.getElementById(\"demo-form\");\nif(form){form.addEventListener(\"submit\",event=>{event.preventDefault();status.textContent=\"Valid data. Demonstration completed locally: no data sent or saved.\";});form.addEventListener(\"reset\",()=>{status.textContent=\"Form reset.\";});}\ndocument.querySelectorAll(\".question\").forEach(button=>button.addEventListener(\"click\",()=>{const expanded=button.getAttribute(\"aria-expanded\")===\"true\";button.setAttribute(\"aria-expanded\",String(!expanded));document.getElementById(button.getAttribute(\"aria-controls\")).hidden=expanded;}));";

/// The prototype's own words, in the language it is rendered in.
pub struct Ui {
    pub lang: &'static str,
    pub select: &'static str,
    pub search: &'static str,
    pub search_placeholder: &'static str,
    pub category: &'static str,
    pub all: &'static str,
    pub required: &'static str,
    pub form_note: &'static str,
    pub form_try: &'static str,
    pub form_reset: &'static str,
    pub local: &'static str,
    pub eyebrow: &'static str,
    pub aria: &'static str,
    pub footer: &'static str,
    pub js: &'static str,
}

pub const FP_UI: Ui = Ui {
    lang: "it",
    select: "Seleziona",
    search: "Cerca",
    search_placeholder: "Cerca nel catalogo",
    category: "Categoria",
    all: "Tutte",
    required: " (obbligatorio)",
    form_note: "Prova il modulo: i dati restano nella pagina e non vengono inviati.",
    form_try: "Prova il modulo",
    form_reset: "Ripristina",
    local: "Prototipo locale",
    eyebrow: "Anteprima interattiva",
    aria: "Prototipo",
    footer: "Prototipo Earendel \u{b7} Funziona offline \u{b7} Interazioni dimostrative, senza servizi esterni.",
    js: FP_JS,
};

/// [`FP_UI`] in the English app (2026-11-29: the delivered prototype spoke Italian).
pub const FP_UI_EN: Ui = Ui {
    lang: "en",
    select: "Select",
    search: "Search",
    search_placeholder: "Search the catalog",
    category: "Category",
    all: "All",
    required: " (required)",
    form_note: "Try the form: the data stays in the page and is not sent.",
    form_try: "Try the form",
    form_reset: "Reset",
    local: "Local prototype",
    eyebrow: "Interactive preview",
    aria: "Prototype",
    footer: "Earendel prototype \u{b7} Works offline \u{b7} Demonstration interactions, with no external services.",
    js: FP_JS_EN,
};

fn fp_header() -> &'static Re {
    pyre!(
        concat!(
            r"(?:crea un prototipo frontend(?: chiamato (?P<it>[^\n]+?))? con questo brief:|",
            r"create a frontend prototype(?: named (?P<en>[^\n]+?))? with this brief:)\s*\n"
        ),
        I
    )
}

fn fp_name() -> &'static Re {
    pyre!(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.html")
}

fn fp_accent(name: &str) -> Option<&'static str> {
    match name {
        "indigo" => Some("#484bd8"),
        "teal" => Some("#11776d"),
        "amber" => Some("#9d5c0d"),
        "rose" => Some("#b4315b"),
        _ => None,
    }
}

// ---------------------------------------------------------------------------------------------
// Bridge conventions and Python-compat helpers.

/// First code point of the private-use range the bridge uses for Python lone surrogates:
/// U+D800..U+DFFF arrive as U+10FC00..U+10FFFF (a Rust `str` cannot hold a surrogate, D4).
pub const SURROGATE_BASE: u32 = 0x10FC00;

/// A Python lone surrogate as the bridge transports it.
pub fn is_lone_surrogate(c: char) -> bool {
    (c as u32) >= SURROGATE_BASE
}

/// `s.encode('utf-8')` would raise `UnicodeEncodeError`.
pub fn has_lone_surrogate(s: &str) -> bool {
    s.chars().any(is_lone_surrogate)
}

/// A Python exception for the bridge: the spec's result converter raises it.
pub fn raise(kind: &str, message: &str) -> Value {
    json!({"__raise__": [kind, message]})
}

/// Python bytes for the bridge.
pub fn bytes_value(data: &[u8]) -> Value {
    json!({"__bytes__": b64encode(data)})
}

/// The bytes a bridge argument holds when the Python value was `bytes`.
pub fn bytes_arg(v: &Value) -> Option<Vec<u8>> {
    get(v, "__bytes__").as_str().and_then(b64decode)
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

/// `base64.b64encode(data).decode('ascii')`.
pub fn b64encode(data: &[u8]) -> String {
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let n = (chunk[0] as u32) << 16 | (*chunk.get(1).unwrap_or(&0) as u32) << 8 | *chunk.get(2).unwrap_or(&0) as u32;
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(B64[(n >> (18 - 6 * i) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

pub fn b64decode(text: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(text.len() / 4 * 3);
    let (mut acc, mut bits) = (0u32, 0u32);
    for b in text.bytes() {
        if b == b'=' {
            break;
        }
        let v = B64.iter().position(|&c| c == b)? as u32;
        acc = acc << 6 | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits & 0xff) as u8);
        }
    }
    Some(out)
}

/// `hashlib.sha256(data).digest()`.
pub fn sha256_digest(data: &[u8]) -> Vec<u8> {
    let hex = sha256_hex(data);
    (0..32).map(|i| u8::from_str_radix(&hex[2 * i..2 * i + 2], 16).unwrap()).collect()
}

/// `html.escape(value, quote=True)`.
pub fn html_escape(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for c in value.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&#x27;"),
            c => out.push(c),
        }
    }
    out
}

/// How [`py_json_loads`] treats what Python's hooks decide.
#[derive(Clone, Copy)]
pub struct Loads {
    /// `object_pairs_hook` that raises on a repeated key (otherwise the last value wins,
    /// at the key's first position, as in a Python dict).
    pub reject_duplicates: bool,
    /// `parse_constant` that raises on `NaN`/`Infinity`/`-Infinity` (otherwise they load; JSON
    /// values cannot hold them, so they become null).
    pub reject_constants: bool,
}

/// `json.loads(text)` with Python's grammar: lone surrogate escapes load (as bridge markers),
/// integers beyond i64/u64 and floats out of range load (as f64 / null), nesting deeper than
/// Python's recursion limit fails.
pub fn py_json_loads(text: &str, mode: Loads) -> Result<Value, String> {
    let mut parser = JsonParser { s: text.as_bytes(), i: 0, mode, depth: 0 };
    parser.ws();
    let value = parser.value()?;
    parser.ws();
    if parser.i != parser.s.len() {
        return Err("Extra data".into());
    }
    Ok(value)
}

struct JsonParser<'a> {
    s: &'a [u8],
    i: usize,
    mode: Loads,
    depth: usize,
}

impl JsonParser<'_> {
    fn ws(&mut self) {
        while self.i < self.s.len() && matches!(self.s[self.i], b' ' | b'\t' | b'\n' | b'\r') {
            self.i += 1;
        }
    }

    fn eat(&mut self, lit: &str) -> bool {
        if self.s[self.i..].starts_with(lit.as_bytes()) {
            self.i += lit.len();
            true
        } else {
            false
        }
    }

    fn value(&mut self) -> Result<Value, String> {
        let Some(&c) = self.s.get(self.i) else { return Err("Expecting value".into()) };
        match c {
            b'{' | b'[' => {
                self.depth += 1;
                // Python's C scanner recurses per level; the default limit is 1000 frames.
                if self.depth > 900 {
                    return Err("RecursionError".into());
                }
                let v = if c == b'{' { self.object() } else { self.array() };
                self.depth -= 1;
                v
            }
            b'"' => Ok(Value::String(self.string()?)),
            b'n' if self.eat("null") => Ok(Value::Null),
            b't' if self.eat("true") => Ok(Value::Bool(true)),
            b'f' if self.eat("false") => Ok(Value::Bool(false)),
            b'N' if self.eat("NaN") => self.constant(),
            b'I' if self.eat("Infinity") => self.constant(),
            b'-' if self.eat("-Infinity") => self.constant(),
            b'-' | b'0'..=b'9' => self.number(),
            _ => Err("Expecting value".into()),
        }
    }

    fn constant(&self) -> Result<Value, String> {
        if self.mode.reject_constants {
            Err("constant".into())
        } else {
            Ok(Value::Null)
        }
    }

    fn number(&mut self) -> Result<Value, String> {
        let start = self.i;
        let digits = |p: &mut Self| {
            let s = p.i;
            while p.i < p.s.len() && p.s[p.i].is_ascii_digit() {
                p.i += 1;
            }
            p.i - s
        };
        if self.s[self.i] == b'-' {
            self.i += 1;
        }
        match self.s.get(self.i) {
            Some(b'0') => self.i += 1,
            Some(b'1'..=b'9') => {
                digits(self);
            }
            _ => return Err("Expecting value".into()),
        }
        let mut float = false;
        if self.s.get(self.i) == Some(&b'.') && self.s.get(self.i + 1).is_some_and(u8::is_ascii_digit) {
            self.i += 1;
            digits(self);
            float = true;
        }
        if matches!(self.s.get(self.i), Some(b'e' | b'E')) {
            let save = self.i;
            self.i += 1;
            if matches!(self.s.get(self.i), Some(b'+' | b'-')) {
                self.i += 1;
            }
            if digits(self) == 0 {
                self.i = save;
            } else {
                float = true;
            }
        }
        let text = std::str::from_utf8(&self.s[start..self.i]).unwrap();
        if !float {
            if let Ok(n) = text.parse::<i64>() {
                return Ok(Value::Number(n.into()));
            }
            if let Ok(n) = text.parse::<u64>() {
                return Ok(Value::Number(n.into()));
            }
        }
        let x: f64 = text.parse().map_err(|_| "number")?;
        Ok(Number::from_f64(x).map(Value::Number).unwrap_or(Value::Null))
    }

    fn hex4(&mut self) -> Result<u32, String> {
        let h = self.s.get(self.i..self.i + 4).ok_or("Invalid \\uXXXX escape")?;
        if !h.iter().all(u8::is_ascii_hexdigit) {
            return Err("Invalid \\uXXXX escape".into());
        }
        self.i += 4;
        Ok(u32::from_str_radix(std::str::from_utf8(h).unwrap(), 16).unwrap())
    }

    fn string(&mut self) -> Result<String, String> {
        self.i += 1;
        let mut out = String::new();
        loop {
            let start = self.i;
            while self.i < self.s.len() && self.s[self.i] != b'"' && self.s[self.i] != b'\\' && self.s[self.i] >= 0x20 {
                self.i += 1;
            }
            out.push_str(std::str::from_utf8(&self.s[start..self.i]).unwrap());
            match self.s.get(self.i) {
                Some(b'"') => {
                    self.i += 1;
                    return Ok(out);
                }
                Some(b'\\') => {
                    self.i += 1;
                    let e = *self.s.get(self.i).ok_or("Unterminated string")?;
                    self.i += 1;
                    match e {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\x08'),
                        b'f' => out.push('\x0c'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let mut u = self.hex4()?;
                            if (0xD800..0xDC00).contains(&u) && self.s[self.i..].starts_with(b"\\u") {
                                let save = self.i;
                                self.i += 2;
                                let low = self.hex4()?;
                                if (0xDC00..0xE000).contains(&low) {
                                    u = 0x10000 + ((u - 0xD800) << 10) + (low - 0xDC00);
                                } else {
                                    self.i = save;
                                }
                            }
                            if (0xD800..0xE000).contains(&u) {
                                u = SURROGATE_BASE + (u - 0xD800);
                            }
                            out.push(char::from_u32(u).unwrap());
                        }
                        _ => return Err("Invalid \\escape".into()),
                    }
                }
                _ => return Err("Invalid control character or unterminated string".into()),
            }
        }
    }

    fn array(&mut self) -> Result<Value, String> {
        self.i += 1;
        let mut out = Vec::new();
        self.ws();
        if self.eat("]") {
            return Ok(Value::Array(out));
        }
        loop {
            self.ws();
            out.push(self.value()?);
            self.ws();
            if self.eat("]") {
                return Ok(Value::Array(out));
            }
            if !self.eat(",") {
                return Err("Expecting ',' delimiter".into());
            }
        }
    }

    fn object(&mut self) -> Result<Value, String> {
        self.i += 1;
        let mut out = Map::new();
        self.ws();
        if self.eat("}") {
            return Ok(Value::Object(out));
        }
        loop {
            self.ws();
            if self.s.get(self.i) != Some(&b'"') {
                return Err("Expecting property name enclosed in double quotes".into());
            }
            let key = self.string()?;
            self.ws();
            if !self.eat(":") {
                return Err("Expecting ':' delimiter".into());
            }
            self.ws();
            let value = self.value()?;
            if out.contains_key(&key) && self.mode.reject_duplicates {
                return Err("duplicate key".into());
            }
            out.insert(key, value);
            self.ws();
            if self.eat("}") {
                return Ok(Value::Object(out));
            }
            if !self.eat(",") {
                return Err("Expecting ',' delimiter".into());
            }
            self.ws();
        }
    }
}

// ---------------------------------------------------------------------------------------------
// The module.

/// `_fp_text`: list parts keep `text` (missing text counts as '').
pub fn fp_text(value: &Value) -> String {
    match value {
        Value::String(s) => s.clone(),
        Value::Array(parts) => parts
            .iter()
            .filter_map(|p| {
                let o = p.as_object()?;
                match o.get("text") {
                    None => Some(""),
                    Some(t) => t.as_str(),
                }
            })
            .collect::<Vec<_>>()
            .join("\n"),
        _ => String::new(),
    }
}

/// `_fp_current_text`.
pub fn fp_current_text(body: &Value) -> String {
    let direct = get(body, "user_message");
    let text = if direct.is_object() { fp_text(get(direct, "content")) } else { fp_text(direct) };
    if !text.is_empty() {
        return text;
    }
    crate::py::list(get(body, "messages"))
        .iter()
        .rev()
        .find(|m| m.is_object() && get(m, "role").as_str() == Some("user"))
        .map(|m| fp_text(get(m, "content")))
        .unwrap_or_default()
}

/// `_fp_valid_text` for a str value.
pub fn fp_valid_str(value: &str, maximum: usize, allow_empty: bool) -> bool {
    (allow_empty || !strip(value).is_empty())
        && len(value) <= maximum
        && !value.contains('\u{feff}')
        && !value.chars().any(|c| (c as u32) < 32 && c != '\n' && c != '\t')
        && !has_lone_surrogate(value)
}

/// `_fp_valid_text`.
pub fn fp_valid_text(value: &Value, maximum: usize, allow_empty: bool) -> bool {
    value.as_str().is_some_and(|s| fp_valid_str(s, maximum, allow_empty))
}

fn has_files(body: &Value) -> bool {
    let direct = get(body, "user_message");
    truthy(get(body, "files")) || (direct.is_object() && truthy(get(direct, "files")))
}

fn base_contract(suffix: &str, id: &str, version: &str) -> Map<String, Value> {
    let mut contract = Map::new();
    contract.insert("operation".into(), json!("write_file"));
    contract.insert("suffix".into(), json!(suffix));
    contract.insert("skill_id".into(), json!(id));
    contract.insert("skill_version".into(), json!(version));
    contract
}

/// `{**contract, 'skill_error': 'input_invalid'}`.
pub fn bad_contract(contract: &Map<String, Value>) -> Value {
    let mut bad = contract.clone();
    bad.insert("skill_error".into(), json!("input_invalid"));
    Value::Object(bad)
}

/// Only the current explicit documented imperative selects this skill.
pub fn frontend_prototype(body: &Value) -> Option<Value> {
    let text = fp_current_text(body).replace("\r\n", "\n");
    let text = pycompat::text::lstrip(&text);
    if !pyre!(r"(?:crea un prototipo frontend|create a frontend prototype)\b", I).is_match(text) {
        return None;
    }
    let contract = base_contract(".html", FRONTEND_ID, FRONTEND_VERSION);
    let Some(m) = fp_header().match_(text) else {
        return Some(bad_contract(&contract));
    };
    let name = m.name("it").filter(|s| !s.is_empty()).or(m.name("en").filter(|s| !s.is_empty())).unwrap_or("prototipo.html");
    let fenced = pyre!(r"```text\n(.*?)\n```[ \t\n]*", S | I).fullmatch(&text[m.end()..]);
    let (Some(fenced), true) = (fenced, fp_name().is_fullmatch(name)) else {
        return Some(bad_contract(&contract));
    };
    let brief = fenced.group(1).unwrap_or("");
    if !fp_valid_str(brief, 4096, false) || pyre!(r"(?m)^```").is_search(brief) || brief.len() > 4096 {
        return Some(bad_contract(&contract));
    }
    if has_files(body) {
        return Some(bad_contract(&contract));
    }
    let mut out = contract;
    out.insert("name".into(), json!(name));
    out.insert("brief".into(), json!(brief));
    Some(Value::Object(out))
}

/// `_fp_keys`: a dict with exactly these keys.
pub fn fp_keys(value: &Value, expected: &[&str]) -> Result<(), String> {
    match value.as_object() {
        Some(o) if o.len() == expected.len() && expected.iter().all(|k| o.contains_key(*k)) => Ok(()),
        _ => Err(FRONTEND_SPEC_ERROR.into()),
    }
}

/// `_fp_json`: strict JSON (no repeated keys, no NaN/Infinity), at most 196608 bytes.
pub fn fp_json(content: &Value) -> Result<Value, String> {
    let Some(text) = content.as_str() else { return Err(FRONTEND_SPEC_ERROR.into()) };
    if has_lone_surrogate(text) || text.len() > 196608 {
        return Err(FRONTEND_SPEC_ERROR.into());
    }
    py_json_loads(text, Loads { reject_duplicates: true, reject_constants: true }).map_err(|_| FRONTEND_SPEC_ERROR.into())
}

fn is_int_one(v: &Value) -> bool {
    v.as_i64() == Some(1) || v.as_u64() == Some(1)
}

/// Validate data only; unknown fields, HTML source and executable code are rejected.
pub fn validate_spec(content: &Value) -> Result<Value, String> {
    let spec = if content.is_string() { fp_json(content)? } else { content.clone() };
    let err = || Err(FRONTEND_SPEC_ERROR.to_string());
    fp_keys(&spec, &["version", "title", "description", "layout", "accent", "items"])?;
    if !is_int_one(&spec["version"]) {
        return err();
    }
    if !fp_valid_text(&spec["title"], 120, false) || !fp_valid_text(&spec["description"], 800, false) {
        return err();
    }
    let layout = spec["layout"].as_str().unwrap_or("");
    if !matches!(layout, "catalog" | "form" | "faq") || spec["accent"].as_str().and_then(fp_accent).is_none() {
        return err();
    }
    let Some(items) = spec["items"].as_array().filter(|a| (1..=12).contains(&a.len())) else {
        return err();
    };
    for item in items {
        let valid = match layout {
            "catalog" => {
                fp_keys(item, &["title", "description", "tag"])?;
                fp_valid_text(&item["title"], 120, false)
                    && fp_valid_text(&item["description"], 800, false)
                    && fp_valid_text(&item["tag"], 40, false)
            }
            "form" => {
                fp_keys(item, &["label", "type", "required"])?;
                fp_valid_text(&item["label"], 120, false)
                    && matches!(item["type"].as_str(), Some("text" | "email" | "textarea"))
                    && item["required"].is_boolean()
            }
            _ => {
                fp_keys(item, &["question", "answer"])?;
                fp_valid_text(&item["question"], 120, false) && fp_valid_text(&item["answer"], 800, false)
            }
        };
        if !valid {
            return err();
        }
    }
    // A fresh JSON copy prevents callers mutating the validated input under rendering.
    Ok(spec)
}

/// `_fp_binding`: the request this artifact belongs to.
pub fn fp_binding(contract: &Value) -> Result<Value, String> {
    let ok = contract.is_object()
        && get(contract, "operation").as_str() == Some("write_file")
        && get(contract, "suffix").as_str() == Some(".html")
        && get(contract, "skill_id").as_str() == Some(FRONTEND_ID)
        && get(contract, "skill_version").as_str() == Some(FRONTEND_VERSION)
        && !truthy(get(contract, "skill_error"))
        && get(contract, "name").as_str().is_some_and(|n| fp_name().is_fullmatch(n))
        && fp_valid_text(get(contract, "brief"), 4096, false);
    if !ok {
        return Err(CONTRACT_ERROR.into());
    }
    let brief = contract["brief"].as_str().unwrap();
    if brief.len() > 4096 {
        return Err(CONTRACT_ERROR.into());
    }
    let mut out = Map::new();
    out.insert("skill_id".into(), json!(FRONTEND_ID));
    out.insert("skill_version".into(), json!(FRONTEND_VERSION));
    out.insert("name".into(), contract["name"].clone());
    out.insert("brief_sha256".into(), json!(sha256_hex(brief.as_bytes())));
    Ok(Value::Object(out))
}

/// `_fp_canonical`: sorted compact JSON safe inside a `<script>` element.
pub fn fp_canonical(value: &Value) -> String {
    Dumps::new()
        .ascii(false)
        .sorted(true)
        .compact()
        .dumps(value)
        .replace('&', "\\u0026")
        .replace('<', "\\u003c")
        .replace('>', "\\u003e")
}

fn s<'a>(item: &'a Value, key: &str) -> &'a str {
    item[key].as_str().unwrap_or("")
}

/// `_fp_workspace`: the interactive part for each layout.
pub fn fp_workspace(spec: &Value) -> String {
    fp_workspace_in(spec, &FP_UI)
}

/// [`fp_workspace`] with the words of `ui`.
pub fn fp_workspace_in(spec: &Value, ui: &Ui) -> String {
    let items = crate::py::list(&spec["items"]);
    let e = html_escape;
    match s(spec, "layout") {
        "catalog" => {
            let mut tags: Vec<&str> = items.iter().map(|i| s(i, "tag")).collect();
            tags.sort();
            tags.dedup();
            let options: String = tags.iter().map(|t| format!("<option value=\"{}\">{}</option>", e(t), e(t))).collect();
            let cards: String = items
                .iter()
                .map(|i| {
                    format!(
                        "<article class=\"card\" data-tag=\"{}\"><span class=\"tag\">{}</span><h2>{}</h2><p>{}</p><button class=\"button secondary detail\" type=\"button\">{}</button></article>",
                        e(s(i, "tag")),
                        e(s(i, "tag")),
                        e(s(i, "title")),
                        e(s(i, "description")),
                        ui.select
                    )
                })
                .collect();
            format!(
                "<div class=\"toolbar\"><label class=\"field\" for=\"search\">{}<input id=\"search\" type=\"search\" placeholder=\"{}\" autocomplete=\"off\"></label><label class=\"field\" for=\"filter\">{}<select id=\"filter\"><option value=\"\">{}</option>{options}</select></label></div><div class=\"grid\">{cards}</div>",
                ui.search, ui.search_placeholder, ui.category, ui.all
            )
        }
        "form" => {
            let mut fields = String::new();
            for (index, item) in items.iter().enumerate() {
                let ident = format!("field-{index}");
                let req = item["required"].as_bool() == Some(true);
                let required = if req { " required" } else { "" };
                let control = if s(item, "type") == "textarea" {
                    format!("<textarea id=\"{ident}\" maxlength=\"2000\"{required}></textarea>")
                } else {
                    format!("<input id=\"{ident}\" type=\"{}\" maxlength=\"200\"{required}>", s(item, "type"))
                };
                fields.push_str(&format!(
                    "<label class=\"field\" for=\"{ident}\">{}{}{control}</label>",
                    e(s(item, "label")),
                    if req { ui.required } else { "" }
                ));
            }
            format!(
                "<form id=\"demo-form\" class=\"form-panel\"><p class=\"note\">{}</p>{fields}<div class=\"form-actions\"><button class=\"button\" type=\"submit\">{}</button><button class=\"button secondary\" type=\"reset\">{}</button></div></form>",
                ui.form_note, ui.form_try, ui.form_reset
            )
        }
        _ => {
            let sections: String = items
                .iter()
                .enumerate()
                .map(|(index, i)| {
                    format!(
                        "<section class=\"faq-item\"><h2><button type=\"button\" class=\"question\" aria-expanded=\"false\" aria-controls=\"answer-{index}\">{}</button></h2><p class=\"answer\" id=\"answer-{index}\" hidden>{}</p></section>",
                        e(s(i, "question")),
                        e(s(i, "answer"))
                    )
                })
                .collect();
            format!("<div class=\"faq\">{sections}</div>")
        }
    }
}

fn found_strings(found: Vec<Found>) -> Vec<String> {
    found.iter().map(|f| f.one().to_string()).collect()
}

/// Copy an unambiguous explicit title from the user's brief, never the model.
pub fn fp_requested_title(brief: &str) -> Option<String> {
    let mut candidates = found_strings(pyre!(r"(?im)^titolo:\s*([^\n]+)$").findall(brief));
    candidates.extend(found_strings(pyre!(r#"\bintitolat[oa]\s+["“]([^"”]+)["”]"#, I).findall(brief)));
    candidates.extend(found_strings(
        pyre!(r#"\bintitolat[oa]\s+(?=[^\s"“])(.+?)(?=\s+con\s|\.\s|\.$|\n|$)"#, I).findall(brief),
    ));
    if candidates.len() == 1 && fp_valid_str(strip(&candidates[0]), 120, false) {
        return Some(strip(&candidates[0]).to_string());
    }
    None
}

/// Name → its declared categories (a Python set: insertion order kept, no repeats).
pub type Declarations = BTreeMap<String, Vec<String>>;

/// Read bounded literal category clauses; uncertainty never guesses names.
pub fn fp_declared_categories(brief: &str) -> (Declarations, bool) {
    let groups = pyre!(r"([^,.;\n]+?)\s+(?:nella categoria|in the category)\s+([^,.;\n]+)", I).findall(brief);
    let mut declarations = Declarations::new();
    let mut complete = !groups.is_empty();
    for group in &groups {
        let Found::Many(parts) = group else { continue };
        let (names, category) = (&parts[0], &parts[1]);
        if pyre!(r"\b(?:non|not)\b", I).is_search(names) {
            complete = false;
            continue;
        }
        let subjects = pyre!(r"\s+(?:con|with)\s+", I).split_str(names, 0).pop().unwrap_or_default();
        let mut declared: Vec<String> = Vec::new();
        for name in pyre!(r"\s+(?:e|and)\s+", I).split_str(&subjects, 0) {
            let name = strip_chars(strip(&name), "\"“”").to_string();
            if !declared.contains(&name) {
                declared.push(name);
            }
        }
        let category = strip_chars(strip(category), "\"“”").to_string();
        if !fp_valid_str(&category, 40, false) || !declared.iter().all(|n| fp_valid_str(n, 120, false)) {
            complete = false;
            continue;
        }
        for name in declared {
            let entry = declarations.entry(name).or_default();
            if !entry.contains(&category) {
                entry.push(category.clone());
            }
        }
    }
    if declarations.values().any(|c| c.len() != 1) {
        complete = false;
    }
    let complete = complete && !declarations.is_empty();
    (declarations, complete)
}

/// Return canonical portable HTML bytes, never execute model-supplied source; in Earendel's language.
pub fn render_prototype(content: &Value, contract: &Value) -> Result<String, String> {
    render_prototype_in(content, contract, if earendel_i18n::english() { &FP_UI_EN } else { &FP_UI })
}

/// [`render_prototype`] with the words of `ui`.
pub fn render_prototype_in(content: &Value, contract: &Value, ui: &Ui) -> Result<String, String> {
    render_with_script(content, contract, ui, ui.js)
}

fn render_with_script(content: &Value, contract: &Value, ui: &Ui, script: &str) -> Result<String, String> {
    let mut spec = validate_spec(content)?;
    let binding = fp_binding(contract)?;
    let brief = contract["brief"].as_str().unwrap();
    // Like the owned filename, an explicit title is input data, not generated prose.
    if let Some(title) = fp_requested_title(brief) {
        spec["title"] = json!(title);
    }
    if spec["layout"] == "catalog" {
        let (declarations, complete) = fp_declared_categories(brief);
        if complete {
            // Explicit complete names are user data, not prose to repair. Fail
            // before storage when a model adds, omits, duplicates or expands one.
            let actual: Vec<&str> = crate::py::list(&spec["items"]).iter().map(|i| s(i, "title")).collect();
            let mut unique = actual.clone();
            unique.sort();
            unique.dedup();
            let declared: Vec<&str> = declarations.keys().map(String::as_str).collect();
            if unique.len() != actual.len() || unique != declared {
                return Err(FRONTEND_SPEC_ERROR.into());
            }
        }
        for item in spec["items"].as_array_mut().unwrap() {
            if let Some(categories) = declarations.get(s(item, "title")) {
                if categories.len() == 1 {
                    item["tag"] = json!(categories[0]);
                }
            }
        }
    }
    let css = format!(":root{{--accent:{}}}{FP_CSS}", fp_accent(s(&spec, "accent")).unwrap());
    let digest = |v: &str| b64encode(&sha256_digest(v.as_bytes()));
    let policy = format!(
        "default-src 'none'; style-src 'sha256-{}'; script-src 'sha256-{}'; connect-src 'none'; img-src 'none'; font-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'",
        digest(&css),
        digest(script)
    );
    let data = fp_canonical(&json!({"binding": binding, "spec": spec}));
    let title = html_escape(s(&spec, "title"));
    Ok(format!(
        "<!doctype html>\n<html lang=\"{}\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><meta http-equiv=\"Content-Security-Policy\" content=\"{}\"><title>{title}</title><style>{css}</style></head><body><header><div class=\"brand\"><span class=\"mark\" aria-hidden=\"true\"></span>{title}</div><span class=\"local\">{}</span></header><main><p class=\"eyebrow\">{}</p><h1>{title}</h1><p class=\"description\">{}</p><section class=\"workspace\" aria-label=\"{}\">{}<p id=\"status\" class=\"status\" role=\"status\" aria-live=\"polite\"></p></section></main><footer>{}</footer><script id=\"earendel-prototype\" type=\"application/json\">{data}</script><script>{}</script></body></html>\n",
        ui.lang,
        html_escape(&policy),
        ui.local,
        ui.eyebrow,
        html_escape(s(&spec, "description")),
        ui.aria,
        fp_workspace_in(&spec, ui),
        ui.footer,
        script
    ))
}

/// Trust only exact canonical renderer bytes bound to this request's brief/name.
pub fn verify_prototype(payload: Option<&[u8]>, contract: &Value) -> bool {
    let Some(payload) = payload else { return false };
    if !(1..=262144).contains(&payload.len()) {
        return false;
    }
    let Ok(text) = std::str::from_utf8(payload) else { return false };
    let matches = pyre!(r#"<script id="earendel-prototype" type="application/json">(.*?)</script>"#, S).findall(text);
    if matches.len() != 1 {
        return false;
    }
    let Ok(data) = fp_json(&json!(matches[0].one())) else { return false };
    if fp_keys(&data, &["binding", "spec"]).is_err() {
        return false;
    }
    let Ok(binding) = fp_binding(contract) else { return false };
    // Rendered in either language: the app's language may have changed since the file was written.
    data["binding"] == binding
        && [&FP_UI, &FP_UI_EN].iter().any(|ui| {
            let matches = |js: &str| render_with_script(&data["spec"], contract, ui, js).is_ok_and(|html| html.as_bytes() == payload);
            // Previously exported pages use the plural for a single match and have its matching CSP hash.
            matches(ui.js) || matches(&ui.js.replace(r#"shown===1?"1 risultato":"#, "").replace(r#"shown===1?"1 result":"#, ""))
        })
}

// ---------------------------------------------------------------------------------------------
// Bridge.

fn spec_result(r: Result<Value, String>) -> Value {
    r.unwrap_or_else(|e| raise("ValueError", &e))
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    Ok(match function {
        "_fp_text" => json!(fp_text(&p["value"])),
        "_fp_current_text" => json!(fp_current_text(&p["body"])),
        "_fp_valid_text" => {
            json!(fp_valid_text(&p["value"], p["maximum"].as_u64().ok_or("maximum")? as usize, truthy(&p["allow_empty"])))
        }
        "frontend_prototype" => frontend_prototype(&p["body"]).unwrap_or(Value::Null),
        "_fp_keys" => {
            let expected: Vec<&str> = crate::py::list(&p["expected"]).iter().filter_map(Value::as_str).collect();
            match fp_keys(&p["value"], &expected) {
                Ok(()) => Value::Null,
                Err(e) => raise("ValueError", &e),
            }
        }
        "_fp_json" => spec_result(fp_json(&p["content"])),
        "validate_spec" => spec_result(validate_spec(&p["content"])),
        "_fp_binding" => spec_result(fp_binding(&p["contract"])),
        "_fp_escape" => json!(html_escape(p["value"].as_str().ok_or("value must be a str")?)),
        "_fp_canonical" => json!(fp_canonical(&p["value"])),
        "_fp_workspace" => json!(fp_workspace(&p["spec"])),
        "_fp_requested_title" => json!(fp_requested_title(p["brief"].as_str().ok_or("brief must be a str")?)),
        "_fp_declared_categories" => {
            let (declarations, complete) = fp_declared_categories(p["brief"].as_str().ok_or("brief must be a str")?);
            json!([declarations, complete])
        }
        "render_prototype" => match render_prototype(&p["content"], &p["contract"]) {
            Ok(html) => bytes_value(html.as_bytes()),
            Err(e) => raise("ValueError", &e),
        },
        "verify_prototype" => json!(verify_prototype(bytes_arg(&p["payload"]).as_deref(), &p["contract"])),
        _ => return Err(format!("unknown function frontend_prototype.{function}")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn contract() -> Value {
        frontend_prototype(&json!({"messages": [{"role": "user", "content":
            "Crea un prototipo frontend chiamato demo.html con questo brief:\n```text\nUn catalogo intitolato \"Officina\". Martello nella categoria Attrezzi.\n```"}]}))
        .unwrap()
    }

    fn spec() -> Value {
        json!({"version": 1, "title": "T", "description": "D", "layout": "catalog", "accent": "teal",
               "items": [{"title": "Martello", "description": "x", "tag": "y"}]})
    }

    #[test]
    fn base64_matches_python() {
        assert_eq!(b64encode(b""), "");
        assert_eq!(b64encode(b"f"), "Zg==");
        assert_eq!(b64encode(b"fo"), "Zm8=");
        assert_eq!(b64encode(b"foo"), "Zm9v");
        assert_eq!(b64decode("Zm8=").unwrap(), b"fo");
    }

    #[test]
    fn strict_json() {
        let strict = Loads { reject_duplicates: true, reject_constants: true };
        assert!(py_json_loads(r#"{"a":1,"a":2}"#, strict).is_err());
        assert!(py_json_loads("NaN", strict).is_err());
        assert!(py_json_loads(&"[".repeat(1100), strict).is_err());
        assert_eq!(py_json_loads(r#" {"a":"😀"} "#, strict).unwrap()["a"], "\u{1f600}");
        assert!(has_lone_surrogate(py_json_loads(r#""\ud800""#, strict).unwrap().as_str().unwrap()));
        assert!(py_json_loads("01", strict).is_err());
        assert_eq!(py_json_loads("1.0", strict).unwrap().as_i64(), None);
    }

    #[test]
    fn render_and_verify_round_trip() {
        let c = contract();
        assert_eq!(c["name"], "demo.html");
        let html = render_prototype(&spec(), &c).unwrap();
        assert!(html.contains("<title>Officina</title>"));
        assert!(html.contains("data-tag=\"Attrezzi\""));
        assert!(verify_prototype(Some(html.as_bytes()), &c));
        assert!(!verify_prototype(Some(format!("{html} ").as_bytes()), &c));
        let mut extra = spec();
        extra["items"].as_array_mut().unwrap().push(json!({"title": "Pinza", "description": "x", "tag": "y"}));
        assert_eq!(render_prototype(&extra, &c), Err(FRONTEND_SPEC_ERROR.to_string()));
    }

    /// The English app delivers the prototype in English (2026-11-29: «Cerca», «Prototipo locale» in the
    /// English app), with the same structure; a file written in either language still verifies.
    #[test]
    fn the_english_app_renders_the_prototype_in_english_and_both_verify() {
        let c = contract();
        earendel_i18n::FORCED.with(|f| f.set(Some(true)));
        let english = render_prototype(&spec(), &c).unwrap();
        earendel_i18n::FORCED.with(|f| f.set(None));
        let italian = render_prototype(&spec(), &c).unwrap();
        assert!(english.starts_with("<!doctype html>\n<html lang=\"en\">"));
        for word in ["Search the catalog", "Local prototype", "Interactive preview", "Earendel prototype", "No results."] {
            assert!(english.contains(word), "{word}");
        }
        for word in ["Cerca", "Prototipo", "Anteprima", "Seleziona", "risultati", "Tutte"] {
            assert!(!english.contains(word), "{word}");
            assert!(italian.contains(word), "{word}");
        }
        assert!(verify_prototype(Some(english.as_bytes()), &c) && verify_prototype(Some(italian.as_bytes()), &c));
        for (ui, singular, legacy_hash) in [
            (&FP_UI, "1 risultato", "276532da8f000a794aa947ad440d83b7c7bf2e65fc3c9e5740529531e4bb028c"),
            (&FP_UI_EN, "1 result", "2ff5659780f046e2e1da55ff0ed8c11be31e71717f8faa9881fc0dfc70063b3c"),
        ] {
            let script = ui.js.replace(&format!(r#"shown===1?"{singular}":"#), "");
            assert_eq!(sha256_hex(script.as_bytes()), legacy_hash, "exact pre-localisation script");
            let legacy = render_with_script(&spec(), &c, ui, &script).unwrap();
            assert!(verify_prototype(Some(legacy.as_bytes()), &c));
            assert!(!verify_prototype(Some(legacy.replace("shown++", "shown--").as_bytes()), &c));
        }
        assert!(FRONTEND_INSTRUCTION_EN.starts_with("Create a local frontend prototype"));
        // The same words as the chat's plug-in (scripts/frontend_prototype.py `_fp_UI_EN`, `_fp_JS_EN`).
        let plugin = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../../../scripts/frontend_prototype.py")).unwrap();
        for word in [FP_UI_EN.search_placeholder, FP_UI_EN.form_note, FP_UI_EN.footer, FP_UI_EN.required] {
            assert!(plugin.contains(&format!("'{word}'")), "{word}");
        }
    }
}
