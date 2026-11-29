//! `rea_contract`: the eight structured reviews (full explanation, one review, one named review),
//! their schemas and the source ranges the model chooses. Ported on 2026-11-29 from
//! `tests/test_rea_contract.py` (same inputs, same expected values); each test names the Python test
//! it replaces. The Python tests' "is not the same object" checks have no Rust counterpart: every
//! function borrows its input and returns an owned value, so detachment holds by construction.

mod rea_common;

use earendel_core::rea_contract::{self as contract, MAIN_REVIEWS, R, REVIEW_FIELDS};
use pycompat::json::Dumps;
use rea_common::*;
use serde_json::{json, Map, Value};

const NULL: Value = Value::Null;

fn explain(value: &Value, citations: &Value) -> R<Value> {
    contract::validate_explanation(value, citations, &NULL, None)
}

fn explain_with(value: &Value, citations: &Value, scopes: &Value, provenance: &mut Value) -> R<Value> {
    contract::validate_explanation(value, citations, scopes, Some(provenance))
}

fn keys(v: &Value) -> Vec<String> {
    v.as_object().unwrap().keys().cloned().collect()
}

fn wrap(name: &str, review: &Value) -> Value {
    let mut map = Map::new();
    map.insert(name.to_string(), review.clone());
    Value::Object(map)
}

fn bootstrap() -> Value {
    extra_source("bootstrap.js", "const opaque = 1;\n")
}

/// `('é' * 1023 + '\r\n' + 'const value = 1;\r\n' + <blank> + '\r\n').encode()` and its citations.
fn unicode_source(blank: &str) -> (Vec<u8>, Value) {
    let raw = format!("{}\r\nconst value = 1;\r\n{blank}\r\n", "\u{e9}".repeat(1023)).into_bytes();
    let app = record(json!({"graph": {"nodes": [], "edges": []}}), 'a');
    let refs = citations_any(&json!([{"path": "unicode.js", "sha256": sha(&raw)}]), &raw, &json!([app])).unwrap();
    (raw, refs)
}

/// test_explanation_empty_arrays_preserve_independent_legacy_type_reference_validation
#[test]
fn explanation_empty_arrays_preserve_independent_legacy_type_reference_validation() {
    let f = Fixture::new();
    let mut refs = f.citations.clone();
    refs[0]["state"] = json!("inferred");
    let mut c3 = refs[0].clone();
    c3["citation_id"] = json!("c3");
    c3["state"] = json!("observed");
    let mut c4 = refs[0].clone();
    c4["citation_id"] = json!("c4");
    c4["state"] = json!("unknown");
    refs.as_array_mut().unwrap().extend([c3, c4]);
    let schema = contract::explanation_schema(&refs, &NULL).unwrap();
    for name in ["claims", "limitations"] {
        assert!(schema["required"].as_array().unwrap().contains(&json!(name)));
        assert_eq!(schema["properties"][name]["type"], json!("array"));
        assert_eq!(schema["properties"][name]["maxItems"], json!(0));
        assert_eq!(schema["properties"][name]["items"], json!({}));
        let mut value = f.structured_explanation();
        value[name] = if name == "claims" { json!([f.claims["claims"][0]]) } else { json!(["Extra limitation"]) };
        value_error(explain(&value, &refs), "model_output_invalid");
    }
    // The canonical legacy validator remains independent of the model's empty extra arrays and
    // still rejects an inferred observation.
    value_error(contract::validate_claims(&f.claims, &refs), "model_output_invalid");
    let mut valid = f.claims.clone();
    valid["claims"][0]["citation_ids"] = json!(["source:src/note.js", "c3"]);
    assert_eq!(contract::validate_claims(&valid, &refs).unwrap()["claims"][0]["type"], json!("observation"));
}

/// test_required_generic_reviews_merge_without_inventing_text_or_expanding_twice
#[test]
fn required_generic_reviews_merge_without_inventing_text_or_expanding_twice() {
    let f = Fixture::new();
    let original = f.structured_explanation();
    let snapshot = original.clone();
    let merged = explain(&original, &f.citations).unwrap();
    let mut merged_keys = keys(&merged);
    merged_keys.sort();
    assert_eq!(merged_keys, ["claims", "limitations"]);
    let expected: Vec<Value> = REVIEW_FIELDS
        .iter()
        .map(|name| {
            let mut claim = original[*name]["claim"].clone();
            claim["citation_ids"] = json!(["source:src/note.js"]);
            claim["source_expressions"] = json!([{"citation_id": "source:src/note.js", "expression": f.source_text()}]);
            claim
        })
        .collect();
    assert_eq!(merged["claims"], Value::Array(expected));
    assert_eq!(original, snapshot);
    let final_ = contract::validate_claims(&merged, &f.citations).unwrap();
    assert_eq!(final_["claims"][0]["references"][0]["citation_id"], json!("source:src/note.js"));
    value_error(explain(&merged, &f.citations), "model_output_invalid");
    for name in REVIEW_FIELDS {
        let mut missing = f.structured_explanation();
        missing.as_object_mut().unwrap().remove(name);
        value_error(explain(&missing, &f.citations), "model_output_invalid");
    }
}

/// test_review_slots_are_individually_closed_and_not_replaceable_by_legacy_reviews
#[test]
fn review_slots_are_individually_closed_and_not_replaceable_by_legacy_reviews() {
    let f = Fixture::new();
    for name in REVIEW_FIELDS {
        for mutation in ["extra", "nested", "wrong_type"] {
            let mut bad = f.structured_explanation();
            match mutation {
                "extra" => bad[name]["semantic_pass"] = json!(true),
                "nested" => bad[name] = json!([bad[name].clone()]),
                _ => bad[name]["claim"]["type"] = json!("static_absence"),
            }
            value_error(explain(&bad, &f.citations), "model_output_invalid");
        }
    }
    let mut bad = f.structured_explanation();
    let review = bad.as_object_mut().unwrap().remove("main_window_creation_review").unwrap();
    bad["entrypoint_review"] = review;
    value_error(explain(&bad, &f.citations), "model_output_invalid");
}

/// test_review_claim_reference_rules_and_total_bound_are_unchanged
#[test]
fn review_claim_reference_rules_and_total_bound_are_unchanged() {
    let f = Fixture::new();
    for name in REVIEW_FIELDS {
        let mut bad = f.structured_explanation();
        bad[name]["primary_source"]["citation_id"] = json!("invented");
        value_error(explain(&bad, &f.citations), "model_output_invalid");
        let mut refs = f.citations.clone();
        refs[0]["state"] = json!("inferred");
        bad[name]["claim"]["type"] = json!("observation");
        bad[name]["primary_source"]["citation_id"] = json!("c1");
        value_error(explain(&bad, &refs), "model_output_invalid");
    }
    for (field, row) in [("claims", f.claims["claims"][0].clone()), ("limitations", json!("Unsupported extra model prose."))] {
        let mut bad = f.structured_explanation();
        bad[field].as_array_mut().unwrap().push(row);
        let snapshot = bad.clone();
        value_error(explain(&bad, &f.citations), "model_output_invalid");
        assert_eq!(bad, snapshot); // Never prune invalid model output.
    }
    // Canonical reports and older export consumers keep the original cap.
    let mut bounded = json!({"claims": vec![f.claims["claims"][0].clone(); 32], "limitations": ["Legacy canonical limitation."]});
    assert_eq!(contract::validate_claims(&bounded, &f.citations).unwrap()["claims"].as_array().unwrap().len(), 32);
    let legacy = export(&json!({"job_id": "legacy-32"}), &json!({"application": f.application}), &bounded, &f.citations, None).unwrap();
    let manifest = manifest(&legacy.payload);
    assert_eq!(manifest["claims"]["claims"].as_array().unwrap().len(), 32);
    assert_eq!(manifest["claims"]["limitations"], bounded["limitations"]);
    let first = bounded["claims"][0].clone();
    bounded["claims"].as_array_mut().unwrap().push(first);
    value_error(contract::validate_claims(&bounded, &f.citations), "model_output_invalid");
}

/// test_review_text_unicode_codepoint_boundaries_preserve_original_model_strings
#[test]
fn review_text_unicode_codepoint_boundaries_preserve_original_model_strings() {
    let f = Fixture::new();
    let schema = contract::explanation_schema(&f.citations, &NULL).unwrap();
    // Astral code points and decomposed combining sequences deliberately differ from UTF-8 bytes
    // and grapheme counts; neither is normalized.
    for text in ["\u{e9}".to_string(), "\u{1FA90}".repeat(4096), "e\u{301}".repeat(2048), format!("  {}  ", "\u{e9}".repeat(4092))] {
        assert!([1, 4096].contains(&text.chars().count()));
        let mut value = f.structured_explanation();
        for name in REVIEW_FIELDS {
            value[name]["claim"]["text"] = json!(text);
            assert_eq!(schema["properties"][name]["properties"]["claim"]["properties"]["text"], json!({"type": "string", "minLength": 1, "maxLength": 4096}));
        }
        let snapshot = value.clone();
        let mut provenance = json!({});
        let actual = explain_with(&value, &f.citations, &NULL, &mut provenance).unwrap();
        let texts: Vec<Value> = actual["claims"].as_array().unwrap().iter().map(|r| r["text"].clone()).collect();
        assert_eq!(texts, vec![json!(text); 8]);
        assert_eq!(value, snapshot);
        let mut names = keys(&provenance);
        names.sort();
        let mut fields: Vec<String> = REVIEW_FIELDS.iter().map(|s| s.to_string()).collect();
        fields.sort();
        assert_eq!(names, fields);
    }
}

/// test_review_text_oversize_or_nonstring_rejected_atomically_without_repair
#[test]
fn review_text_oversize_or_nonstring_rejected_atomically_without_repair() {
    let f = Fixture::new();
    let texts = [json!("x".repeat(4097)), json!("\u{1FA90}".repeat(4097)), json!(format!("{}x", "e\u{301}".repeat(2048))),
                 json!(""), Value::Null, json!(true), json!(300), json!([])];
    for name in REVIEW_FIELDS {
        for text in &texts {
            let mut value = f.structured_explanation();
            value[name]["claim"]["text"] = text.clone();
            let snapshot = value.clone();
            let mut provenance = json!({});
            value_error(explain_with(&value, &f.citations, &NULL, &mut provenance), "model_output_invalid");
            assert_eq!(value, snapshot);
            assert_eq!(provenance, json!({}));
        }
    }
    // Canonical report admission retains its independently bounded legacy cap.
    let mut legacy = f.claims.clone();
    legacy["claims"][0]["text"] = json!("\u{1FA90}".repeat(4096));
    assert_eq!(contract::validate_claims(&legacy, &f.citations).unwrap()["claims"][0]["text"], legacy["claims"][0]["text"]);
    legacy["claims"][0]["text"] = json!(format!("{}x", "\u{1FA90}".repeat(4096)));
    value_error(contract::validate_claims(&legacy, &f.citations), "model_output_invalid");
}

/// test_review_schema_has_closed_complete_branches_and_no_fixture_facts
#[test]
fn review_schema_has_closed_complete_branches_and_no_fixture_facts() {
    let f = Fixture::new();
    let schema = contract::explanation_schema(&f.citations, &NULL).unwrap();
    assert_eq!(REVIEW_FIELDS, ["feature_path_review", "input_transformations_review", "main_window_creation_review",
        "main_window_document_load_call_review", "main_window_preload_configuration_review",
        "renderer_async_completion_review", "renderer_result_property_use_review", "disk_write_operations_review"]);
    let mut all: Vec<String> = REVIEW_FIELDS.iter().map(|s| s.to_string()).collect();
    all.extend(["claims".to_string(), "limitations".to_string()]);
    assert_eq!(keys(&schema["properties"]), all);
    assert_eq!(schema["required"], json!(all));
    assert_eq!(schema["additionalProperties"], json!(false));
    assert_eq!(schema["properties"]["claims"]["maxItems"], json!(0));
    assert_eq!(schema["properties"]["limitations"]["maxItems"], json!(0));
    for name in REVIEW_FIELDS {
        let review = &schema["properties"][name];
        let names = ["claim", "primary_source", "supporting_sources"];
        assert_eq!(review["additionalProperties"], json!(false));
        assert_eq!(keys(&review["properties"]), names);
        assert_eq!(review["required"], json!(names));
        let supports = &review["properties"]["supporting_sources"];
        assert_eq!((supports["minItems"].clone(), supports["maxItems"].clone()), (json!(0), json!(3)));
        for range in [&review["properties"]["primary_source"], &supports["items"]] {
            assert_eq!(range["additionalProperties"], json!(false));
            assert_eq!(range["required"], json!(["citation_id", "start_line", "end_line"]));
            assert_eq!(range["properties"]["citation_id"]["enum"], json!(["source:src/note.js"]));
            for coordinate in ["start_line", "end_line"] {
                assert_eq!(range["properties"][coordinate], json!({"type": "integer", "minimum": 1, "maximum": 3}));
            }
        }
        let claim = &review["properties"]["claim"];
        assert_eq!(claim["additionalProperties"], json!(false));
        assert_eq!(claim["required"], json!(["type", "text"]));
        assert_eq!(claim["properties"]["type"]["enum"], json!(["observation", "inference", "unknown"]));
    }
    let encoded = dumps(&schema);
    for fact in ["BrowserWindow", "normalizeNote", "nota.txt", "earendel:export-note", "main.cjs"] {
        assert!(!encoded.contains(fact));
    }
}

/// test_named_review_schema_exact_bare_order_and_distinct_request_name_hashes
#[test]
fn named_review_schema_exact_bare_order_and_distinct_request_name_hashes() {
    let f = Fixture::new();
    let mut hashes = std::collections::HashSet::new();
    for name in REVIEW_FIELDS {
        let wrapped = contract::named_explanation_review_schema(&json!(name), &f.citations, &NULL).unwrap();
        let bare = contract::explanation_review_schema(&json!(name), &f.citations, &NULL).unwrap();
        assert_eq!(wrapped["type"], json!("object"));
        assert_eq!(wrapped["additionalProperties"], json!(false));
        assert_eq!(keys(&wrapped["properties"]), [name]);
        assert_eq!(wrapped["required"], json!([name]));
        assert_eq!(dumps_utf8(&wrapped["properties"][name]), dumps_utf8(&bare));
        assert_eq!(keys(&wrapped["properties"][name]["properties"]), ["claim", "primary_source", "supporting_sources"]);
        hashes.insert(sha(Dumps::new().ascii(false).compact().dumps(&wrapped).as_bytes()));
        // A fresh schema is never a shared object a caller could have changed.
        assert_eq!(contract::explanation_review_schema(&json!(name), &f.citations, &NULL).unwrap()["required"],
                   json!(["claim", "primary_source", "supporting_sources"]));
    }
    assert_eq!(hashes.len(), 8); // Expected key is part of the actual request schema.
}

/// test_named_review_returns_wrapped_detached_exact_value_and_full_export_parity
#[test]
fn named_review_returns_wrapped_detached_exact_value_and_full_export_parity() {
    let f = Fixture::new();
    let mut value = f.structured_explanation();
    let text = format!("  {}  ", "\u{1FA90}".repeat(4092));
    let mut assembled = json!({"claims": [], "limitations": []});
    for (index, name) in REVIEW_FIELDS.iter().enumerate() {
        let kind = ["unknown", "inference", "observation"][index % 3];
        value[*name]["claim"]["type"] = json!(kind);
        value[*name]["claim"]["text"] = json!(text);
        let wrapped = wrap(name, &value[*name]);
        let response = contract::validate_named_explanation_review(&json!(name), &wrapped, &f.citations, &NULL).unwrap();
        assert_eq!(response, wrapped);
        assert_eq!(keys(&response), [*name]);
        assembled[*name] = response[*name].clone();
    }
    let canonical = explain(&assembled, &f.citations).unwrap();
    let expected = explain(&value, &f.citations).unwrap();
    assert_eq!(canonical, expected);
    let mut raw = b" \n".to_vec();
    raw.extend(indented(&f.application, 2));
    raw.extend(b"\n\n");
    let records = json!({"application": f.application});
    let a = export(&json!({"job_id": "named-parity"}), &records, &canonical, &f.citations, Some(&[("application", &raw)])).unwrap();
    let b = export(&json!({"job_id": "named-parity"}), &records, &expected, &f.citations, Some(&[("application", &raw)])).unwrap();
    assert!(same_export(&a, &b));
    assert_eq!(value[REVIEW_FIELDS[0]]["claim"]["text"], json!(text));
}

/// test_named_review_wrong_missing_extra_or_bare_wrapper_rejected_without_repair
#[test]
fn named_review_wrong_missing_extra_or_bare_wrapper_rejected_without_repair() {
    let f = Fixture::new();
    for name in REVIEW_FIELDS {
        let bare = f.structured_explanation()[name].clone();
        let other = REVIEW_FIELDS.iter().find(|k| **k != name).unwrap();
        let mut with_extra = wrap(name, &bare);
        with_extra["extra"] = bare.clone();
        let mut both = wrap(name, &bare);
        both[*other] = bare.clone();
        for value in [Value::Null, json!([]), json!({}), bare.clone(), wrap(other, &bare), with_extra, wrap(name, &Value::Null), both] {
            let snapshot = value.clone();
            value_error(contract::validate_named_explanation_review(&json!(name), &value, &f.citations, &NULL), "model_output_invalid");
            assert_eq!(value, snapshot);
        }
    }
    for name in [json!(""), json!("claims"), json!("invented"), Value::Null, json!(true), json!([]), json!({})] {
        value_error(contract::named_explanation_review_schema(&name, &f.citations, &NULL), "invalid_evidence");
        value_error(contract::validate_named_explanation_review(&name, &json!({}), &f.citations, &NULL), "invalid_evidence");
    }
}

/// test_named_review_nested_validation_and_main_source_binding_remain_bare_rules
#[test]
fn named_review_nested_validation_and_main_source_binding_remain_bare_rules() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &bootstrap());
    let scopes = scopes(&MAIN_REVIEWS, "source:bootstrap.js");
    for name in REVIEW_FIELDS {
        let mut bare = f.structured_explanation()[name].clone();
        let schema = contract::named_explanation_review_schema(&json!(name), &refs, &scopes).unwrap();
        assert_eq!(schema["properties"][name], contract::explanation_review_schema(&json!(name), &refs, &scopes).unwrap());
        if MAIN_REVIEWS.contains(&name) {
            value_error(contract::validate_named_explanation_review(&json!(name), &wrap(name, &bare), &refs, &scopes), "model_output_invalid");
            bare["primary_source"] = json!({"citation_id": "source:bootstrap.js", "start_line": 1, "end_line": 1});
        }
        bare["claim"]["type"] = json!("unknown");
        bare["claim"]["text"] = json!("Interpretazione arbitraria, nessun verdetto semantico host.");
        let wrapped = wrap(name, &bare);
        assert_eq!(contract::validate_named_explanation_review(&json!(name), &wrapped, &refs, &scopes).unwrap(), wrapped);
        for mutation in ["extra_claim", "invented_id", "bool_line", "support4", "oversize_text"] {
            let mut bad = wrapped.clone();
            match mutation {
                "extra_claim" => bad[name]["claim"]["semantic_pass"] = json!(true),
                "invented_id" => bad[name]["primary_source"]["citation_id"] = json!("invented"),
                "bool_line" => bad[name]["primary_source"]["start_line"] = json!(true),
                "support4" => bad[name]["supporting_sources"] = json!(vec![bad[name]["primary_source"].clone(); 4]),
                _ => bad[name]["claim"]["text"] = json!("\u{1FA90}".repeat(4097)),
            }
            let snapshot = bad.clone();
            value_error(contract::validate_named_explanation_review(&json!(name), &bad, &refs, &scopes), "model_output_invalid");
            assert_eq!(bad, snapshot);
        }
    }
}

/// test_named_review_utf8_2048byte_ranges_crlf_and_blank_range_rules_unchanged
#[test]
fn named_review_utf8_2048byte_ranges_crlf_and_blank_range_rules_unchanged() {
    let (raw, refs) = unicode_source("  ");
    let name = REVIEW_FIELDS[0];
    let bare = json!({"primary_source": {"citation_id": "source:unicode.js", "start_line": 1, "end_line": 1},
                      "supporting_sources": [], "claim": {"type": "unknown", "text": "  Testo e\u{301} \u{1FA90} immutato  "}});
    let wrapped = wrap(name, &bare);
    let valid = contract::validate_named_explanation_review(&json!(name), &wrapped, &refs, &NULL).unwrap();
    assert_eq!(valid, wrapped);
    let mut full = json!({"claims": [], "limitations": []});
    for key in REVIEW_FIELDS {
        full[key] = valid[name].clone();
    }
    let materialized = explain(&full, &refs).unwrap()["claims"][0]["source_expressions"][0].clone();
    assert_eq!(materialized["expression"].as_str().unwrap().as_bytes(), &raw[..2048]);
    assert_eq!(materialized["expression"].as_str().unwrap().len(), 2048);
    for (start, end) in [(1, 2), (3, 3)] {
        let mut bad = wrapped.clone();
        bad[name]["primary_source"]["start_line"] = json!(start);
        bad[name]["primary_source"]["end_line"] = json!(end);
        value_error(contract::validate_named_explanation_review(&json!(name), &bad, &refs, &NULL), "model_output_invalid");
    }
}

/// test_atomic_review_schema_exactly_matches_full_schema_for_all_fixed_names
#[test]
fn atomic_review_schema_exactly_matches_full_schema_for_all_fixed_names() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &extra_source("bootstrap.js", "const value = 1;\n"));
    for bindings in [Value::Null, scopes(&MAIN_REVIEWS, "source:bootstrap.js")] {
        let full = contract::explanation_schema(&refs, &bindings).unwrap();
        for name in REVIEW_FIELDS {
            let one = contract::explanation_review_schema(&json!(name), &refs, &bindings).unwrap();
            assert_eq!(dumps_utf8(&one), dumps_utf8(&full["properties"][name]));
            assert_eq!(keys(&one["properties"]), ["claim", "primary_source", "supporting_sources"]);
            assert_eq!(one["additionalProperties"], json!(false));
            assert!(one["properties"].get("claims").is_none());
            assert_eq!(contract::explanation_schema(&refs, &bindings).unwrap()["properties"][name]["properties"]["claim"]["properties"]["text"]["maxLength"], json!(4096));
        }
    }
}

/// test_atomic_reviews_return_exact_detached_raw_values_and_full_export_parity
#[test]
fn atomic_reviews_return_exact_detached_raw_values_and_full_export_parity() {
    let f = Fixture::new();
    let mut value = f.structured_explanation();
    for (index, name) in REVIEW_FIELDS.iter().enumerate() {
        let kind = ["observation", "inference", "unknown"][index % 3];
        value[*name]["claim"] = json!({"type": kind,
                                       "text": format!("  Testo arbitrario \u{1FA90} e\u{301} {index}  ")});
    }
    let snapshot = value.clone();
    let mut assembled = json!({"claims": [], "limitations": []});
    for name in REVIEW_FIELDS {
        let raw = contract::validate_explanation_review(&json!(name), &value[name], &f.citations, &NULL).unwrap();
        assert_eq!(raw, value[name]);
        assert_eq!(keys(&raw), keys(&value[name]));
        assembled[name] = raw;
    }
    let mut provenance = json!({});
    let canonical = explain_with(&assembled, &f.citations, &NULL, &mut provenance).unwrap();
    let expected = explain(&value, &f.citations).unwrap();
    assert_eq!(canonical, expected);
    assert_eq!(provenance.as_object().unwrap().len(), 8);
    let mut original = b" \n".to_vec();
    original.extend(indented(&f.application, 3));
    original.extend(b"\n\n");
    let records = json!({"application": f.application});
    let a = export(&json!({"job_id": "atomic-parity"}), &records, &canonical, &f.citations, Some(&[("application", &original)])).unwrap();
    let b = export(&json!({"job_id": "atomic-parity"}), &records, &expected, &f.citations, Some(&[("application", &original)])).unwrap();
    assert!(same_export(&a, &b));
    assert_eq!(value, snapshot);
}

/// test_atomic_review_rejects_unknown_host_names_and_bad_role_scopes
#[test]
fn atomic_review_rejects_unknown_host_names_and_bad_role_scopes() {
    let f = Fixture::new();
    let good = f.structured_explanation()[REVIEW_FIELDS[0]].clone();
    for name in [json!(""), json!("other_review"), json!("claims"), Value::Null, json!(1), json!(true), json!([]), json!({})] {
        value_error(contract::explanation_review_schema(&name, &f.citations, &NULL), "invalid_evidence");
        value_error(contract::validate_explanation_review(&name, &good, &f.citations, &NULL), "invalid_evidence");
    }
    for scope in [json!({"arbitrary_review": ["source:src/note.js"]}), json!({"feature_path_review": ["source:src/note.js"]}),
                  wrap(MAIN_REVIEWS[0], &json!(["c1"])), wrap(MAIN_REVIEWS[0], &json!([]))] {
        for name in REVIEW_FIELDS {
            value_error(contract::explanation_review_schema(&json!(name), &f.citations, &scope), "invalid_evidence");
            value_error(contract::validate_explanation_review(&json!(name), &good, &f.citations, &scope), "invalid_evidence");
        }
    }
}

/// test_atomic_review_malformed_shape_ranges_supports_and_text_match_full_rejection
#[test]
fn atomic_review_malformed_shape_ranges_supports_and_text_match_full_rejection() {
    let f = Fixture::new();
    let good = f.structured_explanation()[REVIEW_FIELDS[0]].clone();
    let with = |key: &str, replacement: Value| {
        let mut v = good.clone();
        v[key] = replacement;
        v
    };
    let mut variants = vec![Value::Null, json!([]), with("semantic_pass", json!(true))];
    for (key, replacement) in [
        ("primary_source", json!({"citation_id": "c1", "start_line": 1, "end_line": 1})),
        ("primary_source", json!({"citation_id": "invented", "start_line": 1, "end_line": 1})),
        ("primary_source", json!({"citation_id": "source:src/note.js", "start_line": true, "end_line": 1})),
        ("primary_source", json!({"citation_id": "source:src/note.js", "start_line": 3, "end_line": 2})),
        ("supporting_sources", json!(vec![good["primary_source"].clone(); 4])),
        ("supporting_sources", json!([null])),
        ("supporting_sources", json!({})),
    ] {
        variants.push(with(key, replacement));
    }
    for text in [json!(""), json!("\u{1FA90}".repeat(4097)), Value::Null, json!(true), json!(4096)] {
        variants.push(with("claim", json!({"type": "unknown", "text": text})));
    }
    variants.push(with("claim", json!({"type": "wrong", "text": "arbitrary"})));
    let mut cited = good["claim"].clone();
    cited["citation_ids"] = json!([]);
    variants.push(with("claim", cited));
    for name in REVIEW_FIELDS {
        for bad in &variants {
            let mut full = f.structured_explanation();
            full[name] = bad.clone();
            let snapshot = full.clone();
            let mut provenance = json!({});
            value_error(contract::validate_explanation_review(&json!(name), bad, &f.citations, &NULL), "model_output_invalid");
            value_error(explain_with(&full, &f.citations, &NULL, &mut provenance), "model_output_invalid");
            assert_eq!(full, snapshot);
            assert_eq!(provenance, json!({}));
        }
    }
}

/// test_atomic_review_main_scope_enforced_without_semantic_or_support_scope_filter
#[test]
fn atomic_review_main_scope_enforced_without_semantic_or_support_scope_filter() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &bootstrap());
    let scopes = scopes(&MAIN_REVIEWS, "source:bootstrap.js");
    for name in REVIEW_FIELDS {
        let mut value = f.structured_explanation()[name].clone();
        if MAIN_REVIEWS.contains(&name) {
            value_error(contract::validate_explanation_review(&json!(name), &value, &refs, &scopes), "model_output_invalid");
            value["primary_source"] = json!({"citation_id": "source:bootstrap.js", "start_line": 1, "end_line": 1});
        }
        value["supporting_sources"] = json!([{"citation_id": "source:src/note.js", "start_line": 2, "end_line": 2}]);
        value["claim"]["text"] = json!("Interpretazione deliberatamente non giudicata dal validatore.");
        assert_eq!(contract::validate_explanation_review(&json!(name), &value, &refs, &scopes).unwrap(), value);
    }
}

/// test_atomic_review_unicode_crlf_byte_limits_and_literal_whitespace_are_preserved
#[test]
fn atomic_review_unicode_crlf_byte_limits_and_literal_whitespace_are_preserved() {
    let (raw, refs) = unicode_source("   ");
    let name = REVIEW_FIELDS[0];
    let value = json!({"claim": {"type": "unknown", "text": format!("  {}  ", "\u{1FA90}".repeat(4092))},
                       "primary_source": {"citation_id": "source:unicode.js", "start_line": 1, "end_line": 1},
                       "supporting_sources": [{"citation_id": "source:unicode.js", "start_line": 2, "end_line": 2}]});
    assert_eq!(contract::validate_explanation_review(&json!(name), &value, &refs, &NULL).unwrap(), value);
    // The final full boundary materializes the exact same 2048-byte CRLF span.
    let mut full = json!({"claims": [], "limitations": []});
    for key in REVIEW_FIELDS {
        full[key] = value.clone();
    }
    let canonical = explain(&full, &refs).unwrap();
    assert_eq!(canonical["claims"][0]["source_expressions"][0]["expression"].as_str().unwrap().as_bytes(), &raw[..2048]);
    for (start, end) in [(1, 2), (3, 3)] {
        let mut bad = value.clone();
        bad["primary_source"]["start_line"] = json!(start);
        bad["primary_source"]["end_line"] = json!(end);
        let snapshot = bad.clone();
        value_error(contract::validate_explanation_review(&json!(name), &bad, &refs, &NULL), "model_output_invalid");
        assert_eq!(bad, snapshot);
    }
}

/// test_model_ranges_reject_forged_ids_coordinates_and_model_written_quotes
#[test]
fn model_ranges_reject_forged_ids_coordinates_and_model_written_quotes() {
    let f = Fixture::new();
    let changes = [json!({"citation_id": "invented"}), json!({"citation_id": "c1"}), json!({"start_line": true}),
                   json!({"end_line": false}), json!({"start_line": 0}), json!({"end_line": 4}), json!({"start_line": 3, "end_line": 2}),
                   json!({"start_line": 1.0}), json!({"start_line": "1"}), json!({"expression": "invented()"})];
    for change in changes {
        let mut bad = f.structured_explanation();
        for (k, v) in change.as_object().unwrap() {
            bad[REVIEW_FIELDS[0]]["primary_source"][k] = v.clone();
        }
        value_error(explain(&bad, &f.citations), "model_output_invalid");
    }
    for supports in [json!({}), json!([null]), json!([{"citation_id": "c1", "start_line": 1, "end_line": 1}]),
                     json!(vec![json!({"citation_id": "source:src/note.js", "start_line": 1, "end_line": 1}); 4])] {
        let mut bad = f.structured_explanation();
        bad[REVIEW_FIELDS[0]]["supporting_sources"] = supports;
        value_error(explain(&bad, &f.citations), "model_output_invalid");
    }
    let mut bad = f.structured_explanation();
    bad[REVIEW_FIELDS[0]]["claim"]["citation_ids"] = json!(["source:src/note.js"]);
    value_error(explain(&bad, &f.citations), "model_output_invalid");
}

/// test_ranges_preserve_model_prose_and_publish_provenance_only_after_global_validation
#[test]
fn ranges_preserve_model_prose_and_publish_provenance_only_after_global_validation() {
    let f = Fixture::new();
    let mut value = f.structured_explanation();
    let sentence = "  Testo arbitrario del modello: non un verdetto semantico host.  ";
    value[REVIEW_FIELDS[0]]["claim"]["type"] = json!("inference");
    value[REVIEW_FIELDS[0]]["claim"]["text"] = json!(sentence);
    let mut provenance = json!({});
    let canonical = explain_with(&value, &f.citations, &NULL, &mut provenance).unwrap();
    assert_eq!(canonical["claims"].as_array().unwrap().len(), 8);
    assert_eq!(canonical["claims"][0]["text"], json!(sentence));
    assert_eq!(canonical["claims"][0]["type"], json!("inference"));
    assert_eq!(canonical["claims"][0]["source_expressions"], json!([{"citation_id": "source:src/note.js", "expression": f.source_text()}]));
    let mut expected = json!({});
    for name in REVIEW_FIELDS {
        expected[name] = json!({"primary_source": value[name]["primary_source"].clone(), "supporting_sources": []});
    }
    assert_eq!(provenance, expected);
    value[REVIEW_FIELDS[0]]["primary_source"]["start_line"] = json!(2);
    assert_eq!(provenance, expected);
    for failure in ["last_range", "last_claim"] {
        let mut bad = f.structured_explanation();
        let mut output = json!({});
        let last = REVIEW_FIELDS[REVIEW_FIELDS.len() - 1];
        if failure == "last_range" {
            bad[last]["primary_source"]["end_line"] = json!(999);
        } else {
            bad[last]["claim"]["text"] = json!(123);
        }
        value_error(explain_with(&bad, &f.citations, &NULL, &mut output), "model_output_invalid");
        assert_eq!(output, json!({}));
    }
    let mut output = json!({"already_owned": "preserve"});
    value_error(explain_with(&f.structured_explanation(), &f.citations, &NULL, &mut output), "invalid_evidence");
    assert_eq!(output, json!({"already_owned": "preserve"}));
}

/// test_materialized_range_export_is_inert_and_preserves_raw_records_and_old_quote_shape
#[test]
fn materialized_range_export_is_inert_and_preserves_raw_records_and_old_quote_shape() {
    let hostile = "// <script>alert(1)</script> [x](javascript:bad) ![img](https://x)\n";
    let raw_source = hostile.as_bytes().to_vec();
    let application = record(json!({"graph": {"nodes": [], "edges": []}}), 'a');
    let refs = citations_any(&json!([{"path": "example.js", "sha256": sha(&raw_source)}]), &raw_source, &json!([application.clone()])).unwrap();
    let mut value = json!({"claims": [], "limitations": []});
    for name in REVIEW_FIELDS {
        value[name] = json!({"primary_source": {"citation_id": "source:example.js", "start_line": 1, "end_line": 1},
                             "supporting_sources": [], "claim": {"type": "unknown", "text": "Testo del modello <b>immutato</b>."}});
    }
    let mut provenance = json!({});
    let canonical = explain_with(&value, &refs, &NULL, &mut provenance).unwrap();
    let mut original = b" \n".to_vec();
    original.extend(indented(&application, 2));
    original.extend(b"\n\n");
    let records = json!({"application": application});
    let result = export(&json!({"job_id": "range-roundtrip", "model_source_ranges": provenance}), &records, &canonical, &refs,
                        Some(&[("application", &original)])).unwrap();
    let manifest = manifest(&result.payload);
    assert_eq!(manifest["metadata"]["model_source_ranges"], provenance);
    assert_eq!(member(&result.payload, "evidence/application.json"), original);
    assert_eq!(member(&result.payload, "sources/example.js.L1-1.txt"), raw_source);
    for claim in manifest["claims"]["claims"].as_array().unwrap() {
        assert_eq!(claim["text"], json!("Testo del modello <b>immutato</b>."));
        assert_eq!(claim["source_expressions"], json!([{"citation_id": "source:example.js", "expression": hostile}]));
    }
    let prose = String::from_utf8(member(&result.payload, "rapporto.md")).unwrap();
    assert!(prose.contains("materializzato da righe scelte dal modello"));
    assert!(!prose.contains("Estratto letterale del modello"));
    for active in ["<script>", "[x](", "![img](", "<b>"] {
        assert!(!prose.contains(active), "{active}");
    }
    for row in manifest["files"].as_array().unwrap() {
        let member = member(&result.payload, row["path"].as_str().unwrap());
        assert_eq!((json!(member.len()), json!(sha(&member))), (row["bytes"].clone(), row["sha256"].clone()));
    }
    let mut forged = canonical.clone();
    forged["claims"][0]["source_expressions"][0]["expression"] = json!("invented()");
    value_error(export(&json!({"job_id": "forged"}), &records, &forged, &refs, None).map(|e| e.sha256), "model_output_invalid");
}

/// test_ranges_count_utf8_bytes_preserve_crlf_and_order_union_without_clipping
#[test]
fn ranges_count_utf8_bytes_preserve_crlf_and_order_union_without_clipping() {
    let (_raw, refs) = unicode_source("   ");
    let mut value = json!({"claims": [], "limitations": []});
    for name in REVIEW_FIELDS {
        value[name] = json!({"primary_source": {"citation_id": "source:unicode.js", "start_line": 1, "end_line": 1},
                             "supporting_sources": [{"citation_id": "source:unicode.js", "start_line": 2, "end_line": 2}],
                             "claim": {"type": "observation", "text": "Model text unchanged."}});
    }
    let canonical = explain(&value, &refs).unwrap();
    for claim in canonical["claims"].as_array().unwrap() {
        assert_eq!(claim["citation_ids"], json!(["source:unicode.js"]));
        assert_eq!(claim["source_expressions"], json!([
            {"citation_id": "source:unicode.js", "expression": format!("{}\r\n", "\u{e9}".repeat(1023))},
            {"citation_id": "source:unicode.js", "expression": "const value = 1;\r\n"}]));
        assert_eq!(claim["source_expressions"][0]["expression"].as_str().unwrap().len(), 2048);
    }
    for (start, end) in [(1, 2), (3, 3)] {
        let mut bad = value.clone();
        bad[REVIEW_FIELDS[0]]["primary_source"]["start_line"] = json!(start);
        bad[REVIEW_FIELDS[0]]["primary_source"]["end_line"] = json!(end);
        value_error(explain(&bad, &refs), "model_output_invalid");
    }
    let oversized = format!("{}\n", "\u{e9}".repeat(1024)).into_bytes(); // Only 1025 characters, but 2049 bytes.
    let application = record(json!({"graph": {"nodes": [], "edges": []}}), 'a');
    let refs = citations_any(&json!([{"path": "unicode.js", "sha256": sha(&oversized)}]), &oversized, &json!([application])).unwrap();
    let mut bad = value.clone();
    for name in REVIEW_FIELDS {
        bad[name]["supporting_sources"] = json!([]);
    }
    value_error(explain(&bad, &refs), "model_output_invalid");
}
