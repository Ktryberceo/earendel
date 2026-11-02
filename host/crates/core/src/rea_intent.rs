//! Port of `scripts/rea_intent.py`: pure, current-user-only selection of Earendel's static REA
//! capability.
//!
//! A selected import id identifies a requested input, never ownership or authority.
//! The host must validate its receipt and owner before reading any project bytes.
//! No assistant text, metadata, previous turn, branch or target instruction grants
//! permission. This module has no filesystem, process, network or model access.

use earendel_i18n::tr;
use crate::frontend_prototype::{has_lone_surrogate, raise};
use crate::py::get;
use pycompat::pyre;
use pycompat::re::{A, I, S};
use pycompat::text::{sha256_hex, strip};
use serde_json::{json, Map, Value};

pub const REA_ID: &str = "rea.static.feature";
pub const REA_VERSION: &str = "1.0.0";
pub const REA_LIMIT_S: u64 = 900;
pub const REA_INPUT_HELP: &str = "Seleziona una copia in Progetti locali e usa Analizza staticamente…; \
incolla e invia in chat la richiesta con la caratteristica da spiegare.";

fn rea_prefix() -> &'static pycompat::re::Re {
    pyre!(
        concat!(
            r"^(?:(?:per\s+favore|please)[, ]+)?",
            r"(?:(?:puoi|potresti)\s+)?",
            r"(?:analizz(?:a|are)\s+staticamente|",
            r"spiega(?:mi)?\s+(?:staticamente|(?:con|tramite)\s+(?:un['’]?)?analisi\s+statica)|",
            r"(?:analyze|analyse|explain)\s+statically)\b"
        ),
        I
    )
}

fn rea_project() -> &'static pycompat::re::Re {
    pyre!(
        concat!(
            r"^\s*(?:(?:il|del|the)\s+)?(?:progetto|project)\s+",
            r"(?:(?:chiamato|named)\s+)?(?P<id>[^\s:]+)\s*(?::\s*|$)"
        ),
        I
    )
}

fn rea_project_id() -> &'static pycompat::re::Re {
    pyre!(r"progetto-[a-f0-9]{12}\Z", A)
}

fn rea_cancel() -> &'static pycompat::re::Re {
    pyre!(
        concat!(
            r"(?:^|[.;!?\n]|\b(?:ma|but|e\s+poi|and\s+then)\s+)\s*",
            r"(?:stop|annulla|cancel|ferma(?:\s+(?:tutto|l['’]analisi))?)\b|",
            r"\b(?:non\s+analizz(?:are|a)|non\s+procedere|non\s+avviare\s+l['’]analisi|",
            r"do\s+not\s+(?:analyze|analyse)|don't\s+(?:analyze|analyse))\b"
        ),
        I
    )
}

fn rea_unsafe() -> &'static pycompat::re::Re {
    pyre!(
        concat!(
            r"\b(?:avvia|avviare|esegui|eseguire|lancia|lanciare|compila|compilare|",
            r"modifica|modificare|installa|installare|ricostruisci|ricostruire|",
            r"run|execute|launch|build|modify|install|reconstruct)\b"
        ),
        I
    )
}

/// `_rea_text`: a message content as text; list parts keep only `text` parts with a str text.
pub fn rea_text(value: &Value) -> String {
    match value {
        Value::String(s) => s.clone(),
        Value::Array(items) => items
            .iter()
            .filter(|item| {
                item.is_object()
                    && match item.get("type") {
                        None => true,
                        Some(t) => t.as_str() == Some("text"),
                    }
            })
            .filter_map(|item| item.get("text").and_then(Value::as_str))
            .collect::<Vec<_>>()
            .join("\n"),
        _ => String::new(),
    }
}

/// `_rea_current`: the current user message.
pub fn rea_current(body: &Value) -> String {
    if let Some(direct) = body.as_object().and_then(|o| o.get("user_message")) {
        // An explicitly supplied message cannot claim another speaker's role.
        if let Some(d) = direct.as_object() {
            match d.get("role") {
                None => {}
                Some(r) if r.as_str() == Some("user") => {}
                Some(_) => return String::new(),
            }
            return rea_text(get(direct, "content"));
        }
        return rea_text(direct);
    }
    let Some(messages) = get(body, "messages").as_array() else {
        return String::new();
    };
    // The caller has already resolved messages to the active branch. Never walk
    // parent metadata or resurrect an earlier request for a bare continuation.
    messages
        .iter()
        .rev()
        .find(|item| item.is_object() && get(item, "role").as_str() == Some("user"))
        .map(|item| rea_text(get(item, "content")))
        .unwrap_or_default()
}

/// `_rea_unquoted`: remove code and quoted data.
pub fn rea_unquoted(text: &str) -> String {
    let text = pyre!(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`]*`", S).sub(" ", text, 0);
    let text = pyre!(r"(?m)^\s*>.*$").sub(" ", &text, 0);
    pyre!(r#""[^"\n]*"|“[^”\n]*”|«[^»\n]*»|(?<!\w)\x27[^\x27\n]*\x27(?!\w)"#).sub(" ", &text, 0)
}

/// Return a bounded static request, an actionable input error, or None.
///
/// Only an explicit current imperative selects this capability. Quoted target
/// data is never inspected for authority. Input errors stay on this route so
/// the ordinary chat cannot invent an analysis of an absent import.
pub fn rea_request(body: &Value) -> Option<Value> {
    if !body.is_object() {
        return None;
    }
    let request = rea_current(body);
    let prepared = request.replace("\r\n", "\n").replace('\r', "\n");
    let prepared = strip(&prepared);
    let prepared = pyre!(r"^(?:[-*+]\s+|\d+[.)]\s+)").sub("", prepared, 0);
    let prefix = rea_prefix().match_(&prepared)?;
    let active = rea_unquoted(&prepared);
    if rea_cancel().is_search(&active) {
        return None;
    }
    // Explicit preservation constraints are compatible with a static analysis.
    // Mixed requests to execute/build/change the target are outside this lane.
    let boundaries = pyre!(
        concat!(
            r"\b(?:non|senza|without|do\s+not|don't)\s+",
            r"(?:avviare|eseguire|lanciare|compilare|modificare|installare|",
            r"avvia|esegui|lancia|compila|modifica|installa|",
            r"run(?:ning)?|execut(?:e|ing)|launch(?:ing)?|build(?:ing)?|modify(?:ing)?|install(?:ing)?)\b"
        ),
        I
    )
    .sub(" ", &active, 0);
    let mixed_execution = rea_unsafe().is_search(&boundaries);
    let rest = &prepared[prefix.end()..];
    let project = rea_project().match_(rest);
    let project_id = project.as_ref().and_then(|m| m.name("id"));
    let valid_project = project_id.map(|id| !id.is_empty() && rea_project_id().is_fullmatch(id)).unwrap_or(false);
    let question = match &project {
        Some(m) => strip(&rest[m.end()..]).to_string(),
        None => String::new(),
    };
    let id = if valid_project { json!(project_id) } else { Value::Null };
    let mut result = Map::new();
    result.insert("skill_id".into(), json!(REA_ID));
    result.insert("skill_version".into(), json!(REA_VERSION));
    result.insert("runtime".into(), json!("node"));
    result.insert("limit_s".into(), json!(REA_LIMIT_S));
    result.insert("job_timeout_seconds".into(), json!(REA_LIMIT_S));
    result.insert("project_slug".into(), id.clone());
    result.insert("project_id".into(), id);
    result.insert("question".into(), json!(question));
    result.insert("request".into(), json!(request));
    result.insert("request_sha256".into(), json!(sha256_hex(request.as_bytes())));
    let error = |result: &mut Map<String, Value>, code: &str, help: &str| {
        result.insert("skill_error".into(), json!(code));
        result.insert("help".into(), json!(help));
    };
    if mixed_execution {
        // Keep an explicitly static request on the REA error route: returning
        // None here could re-admit its build/edit verbs to a developer workflow.
        error(
            &mut result,
            "unsupported_target",
            tr("Chiedi solo l’analisi statica di una caratteristica; \
avvio, compilazione e modifica del progetto richiedono una richiesta separata."),
        );
    } else if !valid_project {
        error(&mut result, "project_not_selected", tr(REA_INPUT_HELP));
    } else if strip(&rea_unquoted(&question)).is_empty() {
        error(&mut result, "feature_not_found", tr("Indica la caratteristica da analizzare dopo i due punti."));
    } else if question.len() > 4096 {
        error(&mut result, "context_too_large", tr("Riduci la domanda di analisi statica a un massimo di 4096 byte."));
    }
    Some(Value::Object(result))
}

pub fn bridge(function: &str, p: &Value, _state: &Value) -> Result<Value, String> {
    Ok(match function {
        "_rea_text" => json!(rea_text(&p["value"])),
        "_rea_current" => {
            if !p["body"].is_object() {
                return Ok(raise("AttributeError", "body is not a dict"));
            }
            json!(rea_current(&p["body"]))
        }
        "_rea_unquoted" => json!(rea_unquoted(p["text"].as_str().ok_or("text must be a str")?)),
        "rea_request" => {
            // hashlib on a str holding a lone surrogate raises in Python (bridge marker, D4).
            let result = rea_request(&p["body"]);
            if result.is_some() && has_lone_surrogate(&rea_current(&p["body"])) {
                return Ok(raise("UnicodeEncodeError", "surrogates not allowed"));
            }
            result.unwrap_or(Value::Null)
        }
        _ => return Err(format!("unknown function rea_intent.{function}")),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn body(text: &str) -> Value {
        json!({"messages": [{"role": "user", "content": text}]})
    }

    #[test]
    fn selects_explicit_static_request() {
        let r = rea_request(&body("Analizza staticamente il progetto progetto-0123456789ab: come funziona il login?")).unwrap();
        assert_eq!(r["project_id"], "progetto-0123456789ab");
        assert_eq!(r["question"], "come funziona il login?");
        assert!(r.get("skill_error").is_none());
        let keys: Vec<&String> = r.as_object().unwrap().keys().collect();
        assert_eq!(keys[0], "skill_id");
        assert_eq!(keys[9], "request_sha256");
    }

    #[test]
    fn errors_and_cancel() {
        assert!(rea_request(&body("Analizza staticamente il progetto x: ma annulla")).is_none());
        assert_eq!(rea_request(&body("Analizza staticamente il progetto x: login")).unwrap()["skill_error"], "project_not_selected");
        assert_eq!(
            rea_request(&body("Analizza staticamente il progetto progetto-0123456789ab: e compila")).unwrap()["skill_error"],
            "unsupported_target"
        );
        assert!(rea_request(&body("Ciao")).is_none());
        assert!(rea_request(&json!("x")).is_none());
        let assistant = json!({"user_message": {"role": "assistant", "content": "Analizza staticamente"}});
        assert!(rea_request(&assistant).is_none());
    }
}
