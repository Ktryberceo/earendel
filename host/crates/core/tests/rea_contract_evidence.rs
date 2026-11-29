//! `rea_contract`: evidence records, source citations, seeds, canonical claims and the report export.
//! Ported on 2026-11-29 from `tests/test_rea_contract.py` (same inputs, same expected values); each
//! test names the Python test it replaces.

mod rea_common;

use earendel_core::rea_contract::{self as contract, Limits};
use rea_common::*;
use serde_json::{json, Value};

fn ids(refs: &Value) -> Vec<String> {
    refs.as_array().unwrap().iter().map(|r| r["citation_id"].as_str().unwrap().to_string()).collect()
}

/// test_real_ranges_hash_and_seed_schema_closed
#[test]
fn real_ranges_hash_and_seed_schema_closed() {
    let f = Fixture::new();
    assert_eq!(f.citations[0]["text"].as_str().unwrap().as_bytes(), f.source.as_slice());
    assert_eq!(f.citations[0]["sha256"], json!(sha(&f.source)));
    assert_eq!(f.citations[0]["node_id"], f.node["node_id"]);
    let seeds = contract::seed_candidates(&f.application, &Value::Null, &Limits::default()).unwrap();
    assert_eq!(seeds[0]["seed"], json!({"kind": "channel", "value": "test:channel", "match": "exact", "case_sensitive": true}));
    assert_eq!(contract::seed_schema(&seeds).unwrap()["properties"]["candidate_id"]["enum"], json!(["s1", ""]));
    assert_eq!(contract::explanation_schema(&f.citations, &Value::Null).unwrap()["additionalProperties"], json!(false));
}

/// test_mutated_source_wrong_hash_and_path_rejected
#[test]
fn mutated_source_wrong_hash_and_path_rejected() {
    let f = Fixture::new();
    let records = json!([f.application.clone()]);
    let mut changed = f.source.clone();
    changed.extend_from_slice(b"changed");
    value_error(citations_any(&f.rows, &changed, &records), "project_changed");
    for path in ["/etc/passwd", "../escape", "x/../y", "https://x", "C:\\x", "a//b", "e\u{301}.js"] {
        value_error(citations_any(&json!([{"path": path, "sha256": sha(&f.source)}]), &f.source, &records), "invalid_evidence");
    }
    let mut bad = f.application.clone();
    bad["normalized_result"]["graph"]["nodes"][0]["observations"][0]["evidence"]["artifact"]["sha256"] = json!("f".repeat(64));
    value_error(citations_any(&f.rows, &f.source, &json!([bad])), "invalid_evidence");
}

/// test_source_ids_follow_validated_paths_not_graph_counts_or_record_order
#[test]
fn source_ids_follow_validated_paths_not_graph_counts_or_record_order() {
    let f = Fixture::new();
    let other = "const message = \"\u{e8}\";\r\n// complete second line\r\n".as_bytes().to_vec();
    let files: [(&str, &[u8]); 2] = [("src/note.js", &f.source), ("ui/index.js", &other)];
    let rows: Vec<Value> = files.iter().map(|(p, raw)| json!({"path": p, "sha256": sha(raw)})).collect();
    let mut second = f.application.clone();
    second["evidence_id"] = json!(format!("ev_{}", "d".repeat(64)));
    let records = vec![f.application.clone(), second];
    let reversed_rows: Vec<Value> = rows.iter().rev().cloned().collect();
    let reversed_records: Vec<Value> = records.iter().rev().cloned().collect();
    let variants = [
        citations_of(&Value::Array(rows.clone()), &files, &Value::Array(records.clone())).unwrap(),
        citations_of(&Value::Array(reversed_rows), &files, &Value::Array(reversed_records)).unwrap(),
    ];
    for refs in &variants {
        let all = ids(refs);
        let unique: std::collections::HashSet<&String> = all.iter().collect();
        assert_eq!(unique.len(), all.len());
        let graph: Vec<String> = refs.as_array().unwrap().iter().filter(|r| r["kind"] == "graph").map(|r| r["citation_id"].as_str().unwrap().to_string()).collect();
        assert_eq!(graph, ["c1", "c2"]);
        let direct: Vec<&Value> = refs.as_array().unwrap().iter().filter(|r| r["kind"] == "source").collect();
        let mut paths: Vec<&str> = direct.iter().map(|r| r["path"].as_str().unwrap()).collect();
        paths.sort();
        assert_eq!(paths, ["src/note.js", "ui/index.js"]);
        for (path, raw) in files {
            let row = direct.iter().find(|r| r["path"] == path).unwrap();
            assert_eq!(row["citation_id"], json!(format!("source:{path}")));
            assert_eq!(row["text"].as_str().unwrap().as_bytes(), raw);
            assert_eq!(row["sha256"], json!(sha(raw)));
        }
    }
    // A repeated identical record is still invalid; readable IDs do not weaken the Evidence
    // identity rule or manufacture duplicate sources.
    value_error(citations_of(&Value::Array(rows), &files, &json!([f.application.clone(), f.application.clone()])), "invalid_evidence");
    let renamed = "lib/renamed-note.js";
    let mut renamed_record = f.application.clone();
    renamed_record["normalized_result"]["graph"]["nodes"][0]["observations"][0]["evidence"]["location"]["value"]["source"] = json!(renamed);
    let refs = citations_any(&json!([{"path": renamed, "sha256": sha(&f.source)}]), &f.source, &json!([renamed_record])).unwrap();
    assert_eq!(ids(&refs), ["c1".to_string(), format!("source:{renamed}")]);
    assert_eq!(refs[refs.as_array().unwrap().len() - 1]["text"].as_str().unwrap().as_bytes(), f.source.as_slice());
}

/// test_old_opaque_source_ids_remain_valid_in_canonical_32_claim_export
#[test]
fn old_opaque_source_ids_remain_valid_in_canonical_32_claim_export() {
    let f = Fixture::new();
    let mut legacy_ref = f.citations[1].clone();
    legacy_ref["citation_id"] = json!("c88");
    let legacy = json!([legacy_ref]);
    let claim = json!({"type": "observation", "text": "\u{e9}".repeat(4096), "citation_ids": ["c88"],
                       "source_expressions": [{"citation_id": "c88", "expression": "String(input).trim()"}]});
    let value = json!({"claims": vec![claim.clone(); 32], "limitations": ["Legacy canonical limit remains valid."]});
    let normalized = contract::validate_claims(&value, &legacy).unwrap();
    assert_eq!(normalized["claims"].as_array().unwrap().len(), 32);
    let mut raw = b" \n".to_vec();
    raw.extend(indented(&f.application, 3));
    raw.extend(b"\n\n");
    let result = export(&json!({"job_id": "legacy-opaque"}), &json!({"application": f.application}), &value, &legacy,
                        Some(&[("application", &raw)])).unwrap();
    let manifest = manifest(&result.payload);
    assert_eq!(member(&result.payload, "evidence/application.json"), raw);
    assert_eq!(member(&result.payload, "sources/src/note.js.L1-3.txt"), f.source);
    assert_eq!(manifest["claims"]["claims"].as_array().unwrap().len(), 32);
    assert_eq!(manifest["claims"]["limitations"], value["limitations"]);
    assert_eq!(manifest["citations"][0]["citation_id"], json!("c88"));
    for stored in manifest["claims"]["claims"].as_array().unwrap() {
        assert_eq!(stored["text"], claim["text"]);
        assert_eq!(stored["citation_ids"], json!(["c88"]));
        assert_eq!(stored["source_expressions"], claim["source_expressions"]);
    }
}

/// test_bad_evidence_and_resource_limits_never_clipped. The Python validator returned the record;
/// the Rust one borrows it and returns nothing, so "never clipped" is that it is accepted whole.
#[test]
fn bad_evidence_and_resource_limits_never_clipped() {
    let f = Fixture::new();
    let mutations: [fn(&mut Value); 5] = [
        |r| {
            r.as_object_mut().unwrap().remove("raw_result");
        },
        |r| r["evidence_id"] = json!("made-up"),
        |r| r["error"] = json!("failed"),
        |r| r["confidence"] = json!("certain"),
        |r| r["normalized_result"] = Value::Null,
    ];
    for mutate in mutations {
        let mut bad = f.application.clone();
        mutate(&mut bad);
        value_error(contract::validate_evidence(&bad, &Limits::default()), "invalid_evidence");
    }
    let large = record(json!({"data": "x".repeat(65536)}), 'a');
    contract::validate_evidence(&large, &Limits::default()).unwrap();
    assert_eq!(large["normalized_result"]["data"].as_str().unwrap().len(), 65536);
    let limits = Limits { max_record_bytes: 30000, ..Limits::default() };
    value_error(contract::validate_evidence(&large, &limits), "analysis_resource_limit");
}

/// test_invalid_refs_and_inference_not_promoted
#[test]
fn invalid_refs_and_inference_not_promoted() {
    let f = Fixture::new();
    assert_eq!(contract::validate_claims(&f.claims, &f.citations).unwrap()["claims"][0]["references"][0]["path"], json!("src/note.js"));
    let mut bad = f.claims.clone();
    bad["claims"][0]["citation_ids"] = json!(["invented"]);
    value_error(contract::validate_claims(&bad, &f.citations), "model_output_invalid");
    bad["claims"][0]["citation_ids"] = json!([]);
    value_error(contract::validate_claims(&bad, &f.citations), "model_output_invalid");
    let mut citations = f.citations.clone();
    citations[0]["state"] = json!("inferred");
    value_error(contract::validate_claims(&f.claims, &citations), "model_output_invalid");
    let mut claims = f.claims.clone();
    claims["claims"][0]["type"] = json!("inference");
    assert_eq!(contract::validate_claims(&claims, &citations).unwrap()["claims"][0]["type"], json!("inference"));
}

/// test_invalid_graph_endpoint_and_out_of_range_are_rejected
#[test]
fn invalid_graph_endpoint_and_out_of_range_are_rejected() {
    let f = Fixture::new();
    let mut out_of_range = f.application.clone();
    out_of_range["normalized_result"]["graph"]["nodes"][0]["observations"][0]["evidence"]["location"]["value"]["end"]["line"] = json!(99);
    let mut missing_endpoint = f.application.clone();
    missing_endpoint["normalized_result"]["graph"]["edges"]
        .as_array_mut()
        .unwrap()
        .push(json!({"source_node_id": "missing", "target_node_id": f.node["node_id"]}));
    for bad in [out_of_range, missing_endpoint] {
        value_error(citations_any(&f.rows, &f.source, &json!([bad])), "invalid_evidence");
    }
}

/// test_export_exact_records_hashes_only_cited_excerpts_and_inert_prose
#[test]
fn export_exact_records_hashes_only_cited_excerpts_and_inert_prose() {
    let f = Fixture::new();
    let mut claims = f.claims.clone();
    claims["claims"][0]["text"] = json!("<script>alert(1)</script> [click](javascript:alert(1)) ![fetch](https://x)\n```html");
    let metadata = json!({"job_id": "job-1", "question": "<img src=x onerror=alert(1)>",
        "model": {"id": "test-only"}, "policy": {"target_executed": false, "network_allowed": false,
        "evidence": "qualification/example"}, "source_fingerprint": "f".repeat(64),
        "excluded": ["node_modules"], "coverage": "partial"});
    let records = json!({"application": f.application});
    let result = export(&metadata, &records, &claims, &f.citations, None).unwrap();
    assert_eq!(sha(&result.payload), result.sha256);
    assert_eq!(result.name, "analisi-rea-job-1.zip");
    let mut names: Vec<String> = members(&result.payload).into_iter().map(|(n, _)| n).collect();
    names.sort();
    assert_eq!(names, ["evidence/application.json", "manifest.json", "rapporto.md", "sources/src/note.js.L1-3.txt"]);
    let manifest = manifest(&result.payload);
    for row in manifest["files"].as_array().unwrap() {
        let raw = member(&result.payload, row["path"].as_str().unwrap());
        assert_eq!((json!(raw.len()), json!(sha(&raw))), (row["bytes"].clone(), row["sha256"].clone()));
    }
    let stored: Value = serde_json::from_slice(&member(&result.payload, "evidence/application.json")).unwrap();
    assert_eq!(stored, f.application);
    assert_eq!(member(&result.payload, "sources/src/note.js.L1-3.txt"), f.source);
    let prose = String::from_utf8(member(&result.payload, "rapporto.md")).unwrap();
    assert!(!prose.contains("<script>"));
    assert!(!prose.contains("[click]("));
    assert!(!prose.contains("```"));
    assert!(prose.contains("Incognite"));
    assert_eq!(manifest["metadata"], metadata);
    assert!(manifest.get("zip_sha256").is_none());
    // Reproducible archive avoids accidental timestamp-only content changes.
    assert_eq!(export(&metadata, &records, &claims, &f.citations, None).unwrap().sha256, result.sha256);
}

/// test_large_raw_evidence_retained_and_invalid_export_node_rejected
#[test]
fn large_raw_evidence_retained_and_invalid_export_node_rejected() {
    let f = Fixture::new();
    let mut application = f.application.clone();
    application["raw_result"] = json!({"full_stdout": "x".repeat(70000)});
    let records = json!({"application": application});
    let result = export(&json!({"job_id": "large"}), &records, &f.claims, &f.citations, None).unwrap();
    let stored: Value = serde_json::from_slice(&member(&result.payload, "evidence/application.json")).unwrap();
    assert_eq!(stored["raw_result"]["full_stdout"], json!("x".repeat(70000)));
    let mut invalid = f.citations.clone();
    invalid[0]["node_id"] = json!(format!("jag_node_{}", "f".repeat(64)));
    value_error(export(&json!({"job_id": "id"}), &records, &f.claims, &invalid, None).map(|e| e.sha256), "invalid_evidence");
}

/// test_export_preserves_original_cli_bytes_and_digest_exactly
#[test]
fn export_preserves_original_cli_bytes_and_digest_exactly() {
    let f = Fixture::new();
    // Deliberately differ from the host's sorted compact serialization.
    let mut raw = b"  \n".to_vec();
    raw.extend(indented_utf8(&f.application, 3));
    raw.extend(b"\n\n");
    let result = export(&json!({"job_id": "raw"}), &json!({"application": f.application}), &f.claims, &f.citations,
                        Some(&[("application", &raw)])).unwrap();
    assert_eq!(member(&result.payload, "evidence/application.json"), raw);
    let manifest = manifest(&result.payload);
    assert_eq!(manifest["evidence"][0]["sha256"], json!(sha(&raw)));
    let row = manifest["files"].as_array().unwrap().iter().find(|r| r["path"] == "evidence/application.json").unwrap();
    assert_eq!((row["bytes"].clone(), row["sha256"].clone()), (json!(raw.len()), json!(sha(&raw))));
}

/// test_raw_record_mismatch_bad_json_missing_record_and_limits_refused
#[test]
fn raw_record_mismatch_bad_json_missing_record_and_limits_refused() {
    let f = Fixture::new();
    let records = json!({"application": f.application});
    let mut mismatch = f.application.clone();
    mismatch["normalized_result"]["coverage"]["status"] = json!("complete");
    let mismatch_raw = dumps(&mismatch).into_bytes();
    let variants: Vec<Vec<(String, Option<Vec<u8>>)>> = vec![
        vec![("application".into(), Some(mismatch_raw))],
        vec![("application".into(), Some(b"{truncated".to_vec()))],
        vec![],
        vec![("trace".into(), Some(b"{}".to_vec()))],
        // `json.dumps(...)` without `.encode()`: a str, not bytes.
        vec![("application".into(), None)],
    ];
    for raw in variants {
        let outcome = contract::export_report(&json!({"job_id": "raw"}), &records, &f.claims, &f.citations, Some(&raw), &Limits::default());
        value_error(outcome.map(|e| e.sha256), "invalid_evidence");
    }
    let mut raw = dumps(&f.application).into_bytes();
    raw.extend(vec![b' '; 5000]);
    let limits = Limits { max_record_bytes: 4000, ..Limits::default() };
    let raw = vec![("application".to_string(), Some(raw))];
    let outcome = contract::export_report(&json!({"job_id": "raw"}), &records, &f.claims, &f.citations, Some(&raw), &limits);
    value_error(outcome.map(|e| e.sha256), "analysis_resource_limit");
}

/// test_actual_upstream_identities_and_exclusive_end_source_range
#[test]
fn actual_upstream_identities_and_exclusive_end_source_range() {
    let f = Fixture::new();
    let mut application = f.application.clone();
    let mut handler = f.node.clone();
    handler["node_id"] = json!(format!("jag_node_{}", "c".repeat(64)));
    handler["kind"] = json!("ipc-handler");
    handler["identity"] = json!({"strategy": "artifact-local-key", "namespace": "electron-ipc-handler", "key": "main:handle:test:channel:1:0-3:1"});
    let mut bridge = f.node.clone();
    bridge["node_id"] = json!(format!("jag_node_{}", "d".repeat(64)));
    bridge["kind"] = json!("context-bridge-api");
    bridge["identity"] = json!({"strategy": "artifact-local-key", "namespace": "electron-context-bridge", "key": "main:notes:1:0-3:1"});
    bridge["observations"][0]["properties"] = json!({"api_key": "notes"});
    application["normalized_result"]["graph"]["nodes"] = json!([handler, f.node.clone(), bridge]);
    let seeds = contract::seed_candidates(&application, &Value::Null, &Limits::default()).unwrap();
    let pairs: Vec<(Value, Value)> = seeds.as_array().unwrap().iter().map(|r| (r["seed"]["kind"].clone(), r["seed"]["value"].clone())).collect();
    assert_eq!(pairs, [(json!("channel"), json!("test:channel")), (json!("api"), json!("notes"))]);
    let range = "/normalized_result/graph/nodes/0/observations/0/evidence/location/value";
    application.pointer_mut(range).unwrap()["end"] = json!({"line": 4, "column": 0});
    let citations = citations_any(&f.rows, &f.source, &json!([application.clone()])).unwrap();
    assert_eq!(citations[0]["end_line"], json!(3));
    assert_eq!(citations[0]["source_range"]["end"], json!({"line": 4, "column": 0}));
    assert_eq!(citations[0]["text"].as_str().unwrap().as_bytes(), f.source.as_slice());
    let mut malformed = application.clone();
    malformed.pointer_mut(range).unwrap()["start"].as_object_mut().unwrap().remove("line");
    value_error(citations_any(&f.rows, &f.source, &json!([malformed])), "invalid_evidence");
    application.pointer_mut(range).unwrap()["end"]["column"] = json!(1);
    value_error(citations_any(&f.rows, &f.source, &json!([application])), "invalid_evidence");
}

/// test_no_silent_truncation_or_unsafe_zip_members
#[test]
fn no_silent_truncation_or_unsafe_zip_members() {
    let f = Fixture::new();
    let records = json!({"application": f.application});
    let limits = Limits { max_zip_bytes: 100, ..Limits::default() };
    let outcome = contract::export_report(&json!({"job_id": "id"}), &records, &f.claims, &f.citations, None, &limits);
    value_error(outcome.map(|e| e.sha256), "analysis_resource_limit");
    value_error(export(&json!({"job_id": "../bad"}), &records, &f.claims, &f.citations, None).map(|e| e.sha256), "invalid_evidence");
    let mut citations = f.citations.clone();
    citations[0]["path"] = json!("../evil");
    value_error(export(&json!({"job_id": "id"}), &records, &f.claims, &citations, None).map(|e| e.sha256), "invalid_evidence");
}
