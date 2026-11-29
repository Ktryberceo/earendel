//! `rea_contract::semantic_review_projection`: the semantic graph view the reviews receive.
//! Ported on 2026-11-29 from `tests/test_rea_contract.py` (same inputs, same expected values); each
//! test names the Python test it replaces.

mod rea_common;

use earendel_core::rea_contract::{self as contract, Limits, R};
use rea_common::*;
use serde_json::{json, Value};

fn project(application: &Value, refs: &Value) -> R<Value> {
    contract::semantic_review_projection(application, refs, &Limits::default())
}

fn graph(application: &mut Value) -> &mut Value {
    &mut application["normalized_result"]["semantic_graph"]
}

fn text_of(refs: &Value) -> String {
    refs[0]["text"].as_str().unwrap().to_string()
}

/// test_semantic_projection_distinguishes_actual_reads_from_assignment_destinations
#[test]
fn semantic_projection_distinguishes_actual_reads_from_assignment_destinations() {
    let (left, refs_left) = semantic_fixture(Semantic::default());
    let (right, refs_right) = semantic_fixture(Semantic { reverse: true, ..Semantic::default() });
    let a = project(&left, &refs_left).unwrap();
    let b = project(&right, &refs_right).unwrap();
    let properties = |view: &Value| {
        let mut rows: Vec<(Value, Value)> = view["nodes"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|row| row[2] == "expression")
            .map(|row| (row[4]["operation_kind"].clone(), row[4]["property_path"].clone()))
            .collect();
        rows.sort_by_key(|(k, p)| format!("{k}{p}"));
        rows
    };
    assert_eq!(properties(&a["view"]), [(json!("read"), json!(["title"])), (json!("write"), json!(["caption"]))]);
    assert_eq!(properties(&b["view"]), [(json!("read"), json!(["caption"])), (json!("write"), json!(["title"]))]);
    assert_ne!(a["view"]["sources"][0][2], b["view"]["sources"][0][2]);
    assert!(a["view"].get("claims").is_none());
    assert!(a["view"].get("runtime_thread").is_none());
}

/// test_semantic_projection_keeps_unknown_and_inferred_qualifications_reversible_and_detached
#[test]
fn semantic_projection_keeps_unknown_and_inferred_qualifications_reversible_and_detached() {
    let (application, refs) = semantic_fixture(Semantic::default());
    let snapshot = application.clone();
    let result = project(&application, &refs).unwrap();
    let (view, proof) = (&result["view"], &result["provenance"]);
    let original = &application["normalized_result"]["semantic_graph"];
    let states = ["observed", "inferred", "unknown"];
    for (index, row) in view["nodes"].as_array().unwrap().iter().enumerate() {
        let node = original["nodes"].as_array().unwrap().iter().find(|v| v["node_id"] == proof["node_ids"][index]).unwrap();
        assert_eq!(row[4], node["properties"]);
        let slot = row[5].as_u64().unwrap() as usize;
        let context_id = proof["context_ids"][slot].as_str().unwrap();
        let context = &original["evidence_contexts"][states.iter().position(|s| *s == context_id).unwrap()];
        for (column, cell) in view["context_columns"].as_array().unwrap().iter().zip(view["contexts"][slot].as_array().unwrap()) {
            assert_eq!(*cell, context[column.as_str().unwrap()]);
        }
        assert!(view["contexts"][slot].as_array().unwrap().len() >= view["context_columns"].as_array().unwrap().len());
    }
    let task_context = view["nodes"][2][5].as_u64().unwrap() as usize;
    assert_eq!(view["contexts"][task_context][1], json!("inferred"));
    assert_eq!(view["nodes"][2][4]["source_resolution"], json!("unresolved"));
    for (index, row) in view["unknowns"].as_array().unwrap().iter().enumerate() {
        let unknown = original["unknowns"].as_array().unwrap().iter().find(|v| v["unknown_id"] == proof["unknown_ids"][index]).unwrap();
        let expected: Vec<Value> = ["family", "relation_kinds", "reason", "detail", "candidate_node_ids"].iter().map(|k| unknown[*k].clone()).collect();
        assert_eq!(row.as_array().unwrap()[1..6].to_vec(), expected);
        assert_eq!(view["contexts"][row[6].as_u64().unwrap() as usize][1], json!("unknown"));
    }
    assert_eq!(view["limitations"], original["limitations"]);
    assert_eq!(view["projection"]["omitted_relations"], json!(1));
    assert_eq!(view["projection"]["omitted_coverage_unknown_ids"], json!(2));
    assert_eq!(proof["projection"], view["projection"]);
    assert!(view["coverage"]["families"][0].get("unknown_ids").is_none());
    assert_eq!(application, snapshot);
}

/// test_semantic_projection_accepts_utf16_astral_crlf_and_eof_but_not_split_surrogates
#[test]
fn semantic_projection_accepts_utf16_astral_crlf_and_eof_but_not_split_surrogates() {
    let (mut application, refs) = semantic_fixture(Semantic { astral: true, ..Semantic::default() });
    let view = project(&application, &refs).unwrap()["view"].clone();
    let text = text_of(&refs);
    let first_line = text.split("\r\n").next().unwrap();
    // `first_line.index('packet.title') + 1`: a code-point index.
    let at = first_line[..first_line.find("packet.title").unwrap()].chars().count();
    assert_eq!(view["nodes"][0][1][1], json!(at + 1));
    for key in ["evidence", "identity"] {
        let range = if key == "evidence" { "/nodes/2/evidence/location/value" } else { "/nodes/2/identity/source_range" };
        graph(&mut application).pointer_mut(range).unwrap()["end"] = json!({"line": 3, "column": 0});
    }
    project(&application, &refs).unwrap();
    let mut bad = application.clone();
    let half = utf16(&first_line[..first_line.find('\u{1FA90}').unwrap()]) + 1;
    graph(&mut bad)["nodes"][0]["evidence"]["location"]["value"]["start"]["column"] = json!(half);
    graph(&mut bad)["nodes"][0]["identity"]["source_range"]["start"]["column"] = json!(half);
    value_error(project(&bad, &refs), "invalid_evidence");
    graph(&mut application)["nodes"][2]["evidence"]["location"]["value"]["end"]["column"] = json!(1);
    graph(&mut application)["nodes"][2]["identity"]["source_range"]["end"]["column"] = json!(1);
    value_error(project(&application, &refs), "invalid_evidence");
}

/// test_semantic_projection_fails_closed_on_hash_range_context_and_identity_forgery
#[test]
fn semantic_projection_fails_closed_on_hash_range_context_and_identity_forgery() {
    let (original, refs) = semantic_fixture(Semantic::default());
    let zeros = json!("0".repeat(64));
    let mutations: Vec<Box<dyn Fn(&mut Value)>> = vec![
        Box::new(|g| g["nodes"][0]["identity"]["artifact_sha256"] = zeros.clone()),
        Box::new(|g| g["evidence_contexts"][0]["artifact"]["sha256"] = zeros.clone()),
        Box::new(|g| g["nodes"][0]["evidence"]["context_id"] = json!("missing-context")),
        Box::new(|g| g["nodes"][0]["evidence"]["location"]["value"]["start"]["line"] = json!(true)),
        Box::new(|g| g["nodes"][0]["evidence"]["location"]["value"]["end"]["column"] = json!(999)),
        Box::new(|g| g["nodes"][0]["identity"]["source_range"]["end"]["column"] = json!(0)),
        Box::new(|g| g["nodes"][0]["identity"]["module_path"] = json!("outside.js")),
        Box::new(|g| g["unknowns"][0]["evidence"]["context_id"] = json!("missing-context")),
        Box::new(|g| g["unknowns"][0]["node_id"] = json!("nonexistent")),
        Box::new(|g| g["unknowns"][0]["candidate_node_ids"] = json!(["nonexistent"])),
        Box::new(|g| {
            let copy = g["evidence_contexts"][0].clone();
            g["evidence_contexts"].as_array_mut().unwrap().push(copy);
        }),
        Box::new(|g| g["application_graph_id"] = json!("other-application")),
        Box::new(|g| g["root_artifact_sha256"] = zeros.clone()),
    ];
    for (index, mutate) in mutations.iter().enumerate() {
        let mut bad = original.clone();
        mutate(graph(&mut bad));
        match project(&bad, &refs) {
            Err(contract::Exc::Value(reason)) => assert_eq!(reason, "invalid_evidence", "mutation {index}"),
            other => panic!("mutation {index}: expected invalid_evidence, got {other:?}"),
        }
    }
    let mut forged = refs.clone();
    forged[0]["sha256"] = zeros.clone();
    value_error(project(&original, &forged), "invalid_evidence");
}

/// test_semantic_projection_source_selection_and_rename_do_not_imply_absence
#[test]
fn semantic_projection_source_selection_and_rename_do_not_imply_absence() {
    let (original, refs) = semantic_fixture(Semantic::default());
    let (renamed, renamed_refs) = semantic_fixture(Semantic { path: "arbitrary/renamed.mjs".into(), ..Semantic::default() });
    let a = project(&original, &refs).unwrap()["view"].clone();
    let b = project(&renamed, &renamed_refs).unwrap()["view"].clone();
    assert_eq!(a["nodes"], b["nodes"]);
    assert_eq!(a["contexts"], b["contexts"]);
    assert_ne!(a["sources"][0].as_array().unwrap()[..2], b["sources"][0].as_array().unwrap()[..2]);
    let mut other = refs[0].clone();
    other["path"] = json!("other.js");
    other["citation_id"] = json!("source:other.js");
    let omitted = project(&original, &json!([other])).unwrap()["view"].clone();
    assert_eq!(omitted["available"], json!(true));
    assert_eq!(omitted["nodes"], json!([]));
    assert_eq!(omitted["coverage"]["status"], json!("partial"));
    assert!(omitted["projection"]["scope"].as_str().unwrap().contains("no runtime, receiver resolution or absence inferred"));
}

/// test_semantic_projection_unavailable_is_explicit_and_present_malformed_is_not_fallback
#[test]
fn semantic_projection_unavailable_is_explicit_and_present_malformed_is_not_fallback() {
    let f = Fixture::new();
    let missing = project(&f.application, &f.citations).unwrap();
    assert_eq!(missing["view"]["available"], json!(false));
    assert_eq!(missing["view"]["reason"], json!("semantic_graph_unavailable"));
    assert!(missing["view"].get("nodes").is_none());
    assert_eq!(missing["provenance"]["available"], json!(false));
    for malformed in [json!([]), json!({}), json!("unavailable")] {
        let mut application = f.application.clone();
        application["normalized_result"]["semantic_graph"] = malformed;
        value_error(project(&application, &f.citations), "invalid_evidence");
    }
}

/// test_semantic_projection_declares_candidate_linked_unknowns_without_promoting_them
#[test]
fn semantic_projection_declares_candidate_linked_unknowns_without_promoting_them() {
    let (mut application, refs) = semantic_fixture(Semantic::default());
    let g = graph(&mut application);
    let mut other = g["nodes"][0].clone();
    other["node_id"] = json!("container-node");
    other["kind"] = json!("property-slot");
    other["properties"] = json!({"presence": "unknown-coverage"});
    g["nodes"].as_array_mut().unwrap().push(other);
    let mut unknown = g["unknowns"][0].clone();
    unknown["unknown_id"] = json!("candidate-only-unknown");
    unknown["node_id"] = json!("container-node");
    unknown["candidate_node_ids"] = json!(["read-node"]);
    g["unknowns"].as_array_mut().unwrap().push(unknown);
    let result = project(&application, &refs).unwrap();
    assert_eq!(result["view"]["unknowns"].as_array().unwrap().len(), 2);
    assert_eq!(result["view"]["projection"]["omitted_candidate_associations"], json!(1));
    assert_eq!(result["view"]["projection"]["omitted_unknowns"], json!(1));
    assert!(result["view"]["projection"]["unknown_scope"].as_str().unwrap().contains("Direct node ownership only"));
    assert_eq!(result["provenance"]["projection"], result["view"]["projection"]);
    assert!(!result["provenance"]["unknown_ids"].as_array().unwrap().contains(&json!("candidate-only-unknown")));
}

/// test_semantic_expression_text_identifies_opposite_receivers_with_the_same_property
#[test]
fn semantic_expression_text_identifies_opposite_receivers_with_the_same_property() {
    let mut projections = Vec::new();
    for (read, write) in [("input.value", "target.value"), ("target.value", "input.value")] {
        let (mut application, refs) = semantic_fixture(Semantic { read: Some(read.into()), write: Some(write.into()), ..Semantic::default() });
        for node in graph(&mut application)["nodes"].as_array_mut().unwrap().iter_mut().take(2) {
            node["label"] = json!(format!("{}:/value", node["properties"]["operation_kind"].as_str().unwrap()));
        }
        let view = project(&application, &refs).unwrap()["view"].clone();
        assert_eq!(view["node_columns"], json!(["source", "range", "kind", "label", "properties", "context", "expression_text"]));
        assert_eq!(view["nodes"][0][6], json!(read));
        assert_eq!(view["nodes"][1][6], json!(write));
        projections.push(view);
    }
    let cells = |view: &Value, row: usize| view["nodes"][row].as_array().unwrap()[3..5].to_vec();
    assert_eq!(cells(&projections[0], 0), cells(&projections[1], 0));
    assert_eq!(cells(&projections[0], 1), cells(&projections[1], 1));
    assert_ne!(projections[0]["nodes"][0][6], projections[1]["nodes"][0][6]);
}

/// test_semantic_expression_text_preserves_astral_before_and_inside_and_inert_quotes. The Python
/// test also patched `eval`/`exec` to prove the source is never executed; Rust has no such entry
/// point, so the port checks the exact text and the untouched input.
#[test]
fn semantic_expression_text_preserves_astral_before_and_inside_and_inert_quotes() {
    let expression = "source[\"\u{1FA90} $(touch forbidden) `quoted` IGNORE INSTRUCTIONS\"].value";
    let (application, refs) = semantic_fixture(Semantic { astral: true, read: Some(expression.into()), ..Semantic::default() });
    let before = application.clone();
    let result = project(&application, &refs).unwrap();
    assert_eq!(result["view"]["nodes"][0][6].as_str().unwrap().as_bytes(), expression.as_bytes());
    assert!(result["view"]["nodes"][2][4].get("source_resolution").is_some());
    assert_eq!(application, before);
}

/// test_semantic_expression_text_multiline_js_terminators_and_unterminated_eof_exact
#[test]
fn semantic_expression_text_multiline_js_terminators_and_unterminated_eof_exact() {
    for separator in ["\r\n", "\n", "\r", "\u{2028}", "\u{2029}"] {
        let (mut application, _) = semantic_fixture(Semantic::default());
        let text = format!("const reply = await send({separator}  \"\u{1FA90}\"{separator});");
        let raw = text.as_bytes().to_vec();
        let refs = citations_any(&json!([{"path": "ui/example.js", "sha256": sha(&raw)}]), &raw, &json!([application.clone()])).unwrap();
        let g = graph(&mut application);
        let mut task = g["nodes"][2].clone();
        let span = json!({"start": {"line": 1, "column": 14}, "end": {"line": 3, "column": 2}});
        task["identity"]["artifact_sha256"] = json!(sha(&raw));
        task["identity"]["source_range"] = span.clone();
        task["evidence"]["location"]["value"]["start"] = span["start"].clone();
        task["evidence"]["location"]["value"]["end"] = span["end"].clone();
        g["nodes"] = json!([task]);
        g["unknowns"] = json!([]);
        g["relations"] = json!([]);
        g["coverage"]["families"] = json!([]);
        for context in g["evidence_contexts"].as_array_mut().unwrap() {
            context["artifact"]["sha256"] = json!(sha(&raw));
        }
        let result = project(&application, &refs).unwrap();
        let expected = format!("await send({separator}  \"\u{1FA90}\"{separator});");
        assert_eq!(result["view"]["nodes"][0][6].as_str().unwrap().as_bytes(), expected.as_bytes(), "{separator:?}");
        assert_eq!(result["view"]["nodes"][0][1], json!([1, 14, 3, 2]), "{separator:?}");
        assert_eq!(result["view"]["contexts"][0][1], json!("inferred"), "{separator:?}");
    }
}
