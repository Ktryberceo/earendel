//! Shared fixtures of the `rea_contract` tests (ported on 2026-11-29 from `tests/test_rea_contract.py`,
//! whose `ContractTests.setUp`, `record`, `structured_explanation` and `semantic_fixture` these are).
//! Each test file includes this module; not every file uses every helper.
#![allow(dead_code)]

use earendel_core::rea_contract::{self as contract, Exc, Export, Limits, Read, REVIEW_FIELDS, R};
use pycompat::json::Dumps;
use serde_json::{json, Value};
use std::io::Read as _;

pub fn sha(raw: &[u8]) -> String {
    contract::sha(raw)
}

/// `record(normalized, letter)`: a well-formed Evidence record.
pub fn record(normalized: Value, letter: char) -> Value {
    json!({"evidence_id": format!("ev_{}", letter.to_string().repeat(64)), "subject": null,
           "provider": {"id": "static", "name": "Static", "version": "6.5.0"},
           "analysis_profile": null, "predicate_type": "rea.analysis",
           "operation": "analyze_javascript_application", "parameters": {},
           "raw_result": null, "normalized_result": normalized,
           "confidence": "observed", "authority": "shipped-artifact",
           "environment": null, "limitations": ["Static, not runtime"],
           "relationship_coverage": null, "locations": [], "evidence_links": []})
}

/// `contract.source_citations(rows, lambda path: files[path], records)` with default limits.
pub fn citations_of(rows: &Value, files: &[(&str, &[u8])], records: &Value) -> R<Value> {
    let mut reader = |path: &str| -> R<Read> {
        Ok(match files.iter().find(|(p, _)| *p == path) {
            Some((_, raw)) => Read::Bytes(raw.to_vec()),
            None => return Err(Exc::Key),
        })
    };
    contract::source_citations(rows, &mut reader, records, &Limits::default())
}

/// `lambda _: raw`: the same bytes whatever the path.
pub fn citations_any(rows: &Value, raw: &[u8], records: &Value) -> R<Value> {
    let mut reader = |_: &str| -> R<Read> { Ok(Read::Bytes(raw.to_vec())) };
    contract::source_citations(rows, &mut reader, records, &Limits::default())
}

/// `assertRaisesRegex(ValueError, '^reason$')`.
#[track_caller]
pub fn value_error<T: std::fmt::Debug>(result: R<T>, reason: &str) {
    match result {
        Err(Exc::Value(got)) => assert_eq!(got, reason),
        other => panic!("expected ValueError({reason}), got {other:?}"),
    }
}

/// `json.dumps(value, indent=n).encode()` (ASCII escapes, Python's separators).
pub fn indented(value: &Value, n: usize) -> Vec<u8> {
    Dumps::new().indent(n).dumps(value).into_bytes()
}

/// `json.dumps(value, ensure_ascii=False, indent=n).encode()`.
pub fn indented_utf8(value: &Value, n: usize) -> Vec<u8> {
    Dumps::new().ascii(false).indent(n).dumps(value).into_bytes()
}

/// `json.dumps(value, ensure_ascii=False)`.
pub fn dumps_utf8(value: &Value) -> String {
    Dumps::new().ascii(false).dumps(value)
}

/// `json.dumps(value)`.
pub fn dumps(value: &Value) -> String {
    Dumps::new().dumps(value)
}

/// The members of an exported ZIP, in archive order.
pub fn members(payload: &[u8]) -> Vec<(String, Vec<u8>)> {
    let mut zip = zip::ZipArchive::new(std::io::Cursor::new(payload)).expect("zip");
    (0..zip.len())
        .map(|i| {
            let mut entry = zip.by_index(i).unwrap();
            let mut bytes = Vec::new();
            entry.read_to_end(&mut bytes).unwrap();
            (entry.name().to_string(), bytes)
        })
        .collect()
}

pub fn member(payload: &[u8], name: &str) -> Vec<u8> {
    members(payload).into_iter().find(|(n, _)| n == name).unwrap_or_else(|| panic!("no member {name}")).1
}

pub fn manifest(payload: &[u8]) -> Value {
    serde_json::from_slice(&member(payload, "manifest.json")).unwrap()
}

/// `export_report(...)` with default limits and the raw records given as (name, bytes).
pub fn export(metadata: &Value, records: &Value, claims: &Value, citations: &Value, raw: Option<&[(&str, &[u8])]>) -> R<Export> {
    let raw: Option<Vec<(String, Option<Vec<u8>>)>> = raw.map(|rows| rows.iter().map(|(k, v)| (k.to_string(), Some(v.to_vec()))).collect());
    contract::export_report(metadata, records, claims, citations, raw.as_deref(), &Limits::default())
}

/// Two exports are the same dict in Python: every field equal.
pub fn same_export(a: &Export, b: &Export) -> bool {
    a.payload == b.payload && a.sha256 == b.sha256 && a.name == b.name && a.sources == b.sources && a.manifest == b.manifest
}

/// `ContractTests.setUp`.
pub struct Fixture {
    pub source: Vec<u8>,
    pub rows: Value,
    pub node: Value,
    pub application: Value,
    pub citations: Value,
    pub claims: Value,
}

impl Fixture {
    pub fn new() -> Fixture {
        let source = b"function normalize(input) {\n  return String(input).trim() + \"\\n\";\n}\n".to_vec();
        let rows = json!([{"path": "src/note.js", "sha256": sha(&source)}]);
        let fact = json!({"state": "observed", "artifact": {"available": true, "sha256": sha(&source)},
            "location": {"available": true, "value": {"kind": "source-range", "source": "src/note.js",
                "start": {"line": 1, "column": 0}, "end": {"line": 3, "column": 1}}}});
        let node = json!({"node_id": format!("jag_node_{}", "b".repeat(64)), "kind": "ipc-channel",
            "identity": {"strategy": "observation-fingerprint", "scope": "electron-ipc-channel"},
            "observations": [{"label": "test:channel", "properties": {"channel": "test:channel"}, "evidence": fact}]});
        let application = record(json!({"graph": {"nodes": [node.clone()], "edges": []}, "coverage": {"status": "partial"}}), 'a');
        let citations = citations_any(&rows, &source, &json!([application.clone()])).expect("fixture citations");
        let claims = json!({"claims": [{"type": "observation", "text": "Normalizza il testo.", "citation_ids": ["c1"]},
                                       {"type": "unknown", "text": "Runtime non osservato.", "citation_ids": []}],
                            "limitations": ["Copertura parziale."]});
        Fixture { source, rows, node, application, citations, claims }
    }

    pub fn source_text(&self) -> String {
        String::from_utf8(self.source.clone()).unwrap()
    }

    /// `structured_explanation()`: every review on the whole of src/note.js.
    pub fn structured_explanation(&self) -> Value {
        let mut value = json!({"claims": [], "limitations": []});
        for name in REVIEW_FIELDS {
            value[name] = json!({"primary_source": {"citation_id": "source:src/note.js", "start_line": 1, "end_line": 3},
                                 "supporting_sources": [],
                                 "claim": {"type": "unknown", "text": format!("Revisione sintetica {name}")}});
        }
        value
    }
}

/// A source citation the tests append (`extra` in the Python tests).
pub fn extra_source(path: &str, text: &str) -> Value {
    json!({"citation_id": format!("source:{path}"), "kind": "source", "path": path, "text": text,
           "start_line": 1, "end_line": 1, "state": "source"})
}

/// The citations plus one extra source.
pub fn with_extra(citations: &Value, extra: &Value) -> Value {
    let mut refs = citations.as_array().unwrap().clone();
    refs.push(extra.clone());
    Value::Array(refs)
}

/// `{name: [id] for name in names}`.
pub fn scopes(names: &[&str], id: &str) -> Value {
    let mut map = serde_json::Map::new();
    for name in names {
        map.insert(name.to_string(), json!([id]));
    }
    Value::Object(map)
}

/// UTF-16 code units of `s` (`len(s.encode('utf-16-le')) // 2`).
pub fn utf16(s: &str) -> usize {
    s.encode_utf16().count()
}

pub struct Semantic {
    pub read: Option<String>,
    pub write: Option<String>,
    pub reverse: bool,
    pub path: String,
    pub astral: bool,
}

impl Default for Semantic {
    fn default() -> Self {
        Semantic { read: None, write: None, reverse: false, path: "ui/example.js".into(), astral: false }
    }
}

/// `semantic_fixture(...)`: an application record with a semantic graph over one source file,
/// and that file's citations.
pub fn semantic_fixture(options: Semantic) -> (Value, Value) {
    let (read, write) = if options.reverse { ("destination.caption", "packet.title") } else { ("packet.title", "destination.caption") };
    let read = options.read.clone().unwrap_or(read.to_string());
    let write = options.write.clone().unwrap_or(write.to_string());
    let path = options.path.as_str();
    let mut first = format!("{write} = {read};");
    if options.astral {
        first = format!("const marker = \"\u{1FA90}\"; {first}");
    }
    let text = format!("{first}\r\nconst reply = await exchange(packet);\r\n");
    let raw = text.as_bytes().to_vec();
    let mut application = record(json!({"graph": {"graph_id": "application-graph", "nodes": [], "edges": []},
                                         "root_artifact_sha256": "f".repeat(64)}), 'a');
    let refs = citations_any(&json!([{"path": path, "sha256": sha(&raw)}]), &raw, &json!([application.clone()])).expect("semantic citations");
    let mut qualifications = Vec::new();
    for (state, authority) in [("observed", "ast-static-analysis"), ("inferred", "static-relationship-inference"), ("unknown", "unknown")] {
        qualifications.push(json!({"context_id": state, "authority": authority, "state": state,
            "confidence": if state == "observed" { "exact" } else { state },
            "artifact": {"available": true, "sha256": sha(&raw)},
            "coverage": {"status": "partial", "truncated": false, "omitted_count": 0, "limits": []},
            "limitations": ["Static candidate only."]}));
    }
    let last = |e: &str| e.rsplit('.').next().unwrap().to_string();
    let lines: Vec<&str> = text.split("\r\n").collect();
    let mut nodes = Vec::new();
    for (identity, line, expression, kind, props, context) in [
        ("read-node", 1usize, read.clone(), "expression", json!({"operation_kind": "read", "property_path": [last(&read)]}), "observed"),
        ("write-node", 1, write.clone(), "expression", json!({"operation_kind": "write", "property_path": [last(&write)]}), "observed"),
        ("task-node", 2, "await exchange(packet)".to_string(), "task",
         json!({"method": "await", "ownership": "awaited", "source_resolution": "unresolved"}), "inferred"),
    ] {
        let content = lines[line - 1];
        let start = utf16(&content[..content.find(&expression).unwrap()]);
        let coordinates = json!({"start": {"line": line, "column": start}, "end": {"line": line, "column": start + utf16(&expression)}});
        let mut value = json!({"kind": "source-range", "source": path});
        value["start"] = coordinates["start"].clone();
        value["end"] = coordinates["end"].clone();
        nodes.push(json!({"node_id": identity, "kind": kind, "label": expression, "properties": props,
            "identity": {"module_path": path, "artifact_sha256": sha(&raw), "source_range": coordinates},
            "evidence": {"context_id": context, "location": {"available": true, "value": value}}}));
    }
    let unknowns: Vec<Value> = [&nodes[0], &nodes[2]]
        .iter()
        .map(|node| {
            let task = node["kind"] == "task";
            let mut evidence = node["evidence"].clone();
            evidence["context_id"] = json!("unknown");
            json!({"unknown_id": format!("unknown-{}", node["node_id"].as_str().unwrap()), "node_id": node["node_id"],
                "family": if task { "promise-ownership" } else { "object-flow" },
                "relation_kinds": if task { json!(["awaits"]) } else { json!(["reads-property"]) },
                "reason": "ambiguous-target", "detail": "Receiver identity remains unresolved.",
                "candidate_node_ids": [node["node_id"]],
                "evidence": evidence})
        })
        .collect();
    let unknown_ids: Vec<Value> = unknowns.iter().map(|u| u["unknown_id"].clone()).collect();
    application["normalized_result"]["semantic_graph"] = json!({
        "schema": "JavaScriptSemanticRelationGraph", "graph_id": "semantic-graph",
        "application_graph_id": "application-graph", "root_artifact_sha256": "f".repeat(64),
        "nodes": nodes, "relations": [{"relation": "not projected"}], "unknowns": unknowns,
        "evidence_contexts": qualifications, "limitations": ["No runtime execution established."],
        "coverage": {"status": "partial", "truncated": false, "omitted_nodes": 0, "omitted_relations": 0,
            "limits": [], "families": [{"family": "object-flow", "status": "partial",
                "retained_relations": 1, "omitted_relations": 0, "unknown_ids": unknown_ids}]}});
    (application, refs)
}
