//! `rea_contract`: host-supplied source bindings per review role (main window, renderer callers,
//! disk writes) and the frozen schema goldens. Ported on 2026-11-29 from `tests/test_rea_contract.py`
//! (same inputs, same expected values); each test names the Python test it replaces.

mod rea_common;

use earendel_core::rea_contract::{self as contract, R, CALLER_REVIEWS, MAIN_REVIEWS, REVIEW_FIELDS};
use pycompat::json::Dumps;
use rea_common::*;
use serde_json::{json, Map, Value};

const NULL: Value = Value::Null;

fn wrap(name: &str, review: &Value) -> Value {
    let mut map = Map::new();
    map.insert(name.to_string(), review.clone());
    Value::Object(map)
}

fn index_of(name: &str) -> usize {
    REVIEW_FIELDS.iter().position(|n| *n == name).unwrap()
}

/// test_primary_role_scope_is_host_supplied_and_supports_remain_all_sources
#[test]
fn primary_role_scope_is_host_supplied_and_supports_remain_all_sources() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &extra_source("bootstrap.js", "const value = 1;\n"));
    let scopes = scopes(&MAIN_REVIEWS, "source:bootstrap.js");
    let schema = contract::explanation_schema(&refs, &scopes).unwrap();
    let all_ids = json!(["source:src/note.js", "source:bootstrap.js"]);
    for name in REVIEW_FIELDS {
        let props = &schema["properties"][name]["properties"];
        let expected = if MAIN_REVIEWS.contains(&name) { json!(["source:bootstrap.js"]) } else { all_ids.clone() };
        assert_eq!(props["primary_source"]["properties"]["citation_id"]["enum"], expected);
        assert_eq!(props["supporting_sources"]["items"]["properties"]["citation_id"]["enum"], all_ids);
    }
    let mut value = f.structured_explanation();
    value_error(contract::validate_explanation(&value, &refs, &scopes, None), "model_output_invalid");
    for name in MAIN_REVIEWS {
        value[name]["primary_source"] = json!({"citation_id": "source:bootstrap.js", "start_line": 1, "end_line": 1});
        value[name]["supporting_sources"] = json!([{"citation_id": "source:src/note.js", "start_line": 2, "end_line": 2}]);
    }
    let canonical = contract::validate_explanation(&value, &refs, &scopes, None).unwrap();
    assert_eq!(canonical["claims"][index_of(MAIN_REVIEWS[0])]["citation_ids"], json!(["source:bootstrap.js", "source:src/note.js"]));
    for default in [Value::Null, json!({})] {
        assert_eq!(contract::explanation_schema(&refs, &default).unwrap()["properties"][MAIN_REVIEWS[0]]["properties"]["primary_source"]["properties"]["citation_id"]["enum"], all_ids);
        contract::validate_explanation(&f.structured_explanation(), &refs, &default, None).unwrap();
    }
    for invalid in [json!({"feature_path_review": ["source:bootstrap.js"]}), wrap(MAIN_REVIEWS[0], &json!([])),
                    wrap(MAIN_REVIEWS[0], &json!(["invented"])), wrap(MAIN_REVIEWS[0], &json!(["c1"])),
                    wrap(MAIN_REVIEWS[0], &json!(["source:bootstrap.js", "source:bootstrap.js"]))] {
        value_error(contract::explanation_schema(&refs, &invalid), "invalid_evidence");
    }
}

/// test_optional_caller_bindings_restrict_only_two_primaries_without_semantic_judgment
#[test]
fn optional_caller_bindings_restrict_only_two_primaries_without_semantic_judgment() {
    let f = Fixture::new();
    let callers = ["renderer_async_completion_review", "renderer_result_property_use_review"];
    assert_eq!(CALLER_REVIEWS, callers);
    let extra = extra_source("renamed/caller.js", "const other = 1;\r\n");
    let extra_id = extra["citation_id"].as_str().unwrap().to_string();
    let refs = with_extra(&f.citations, &extra);
    let scopes = scopes(&callers, &extra_id);
    let schema = contract::explanation_schema(&refs, &scopes).unwrap();
    let all_ids = ["source:src/note.js".to_string(), extra_id.clone()];
    let mut value = f.structured_explanation();
    for name in REVIEW_FIELDS {
        let bare = contract::explanation_review_schema(&json!(name), &refs, &scopes).unwrap();
        assert_eq!(schema["properties"][name], bare);
        assert_eq!(contract::named_explanation_review_schema(&json!(name), &refs, &scopes).unwrap()["properties"][name], bare);
        let expected = if callers.contains(&name) { json!([extra_id]) } else { json!(all_ids) };
        assert_eq!(bare["properties"]["primary_source"]["properties"]["citation_id"]["enum"], expected);
        assert_eq!(bare["properties"]["supporting_sources"]["items"]["properties"]["citation_id"]["enum"], json!(all_ids));
        if callers.contains(&name) {
            value_error(contract::validate_explanation_review(&json!(name), &value[name], &refs, &scopes), "model_output_invalid");
            value[name]["primary_source"] = json!({"citation_id": extra_id, "start_line": 1, "end_line": 1});
            value[name]["supporting_sources"] = json!([{"citation_id": all_ids[0], "start_line": 2, "end_line": 2}]);
            // Admission authenticates ranges; it does not decide what this arbitrary prose means.
            value[name]["claim"] = json!({"type": "unknown", "text": "  Testo arbitrario \u{1FA90}.  "});
        }
        assert_eq!(contract::validate_explanation_review(&json!(name), &value[name], &refs, &scopes).unwrap(), value[name]);
        let wrapped = wrap(name, &value[name]);
        assert_eq!(contract::validate_named_explanation_review(&json!(name), &wrapped, &refs, &scopes).unwrap(), wrapped);
    }
    let mut provenance = json!({});
    let canonical = contract::validate_explanation(&value, &refs, &scopes, Some(&mut provenance)).unwrap();
    for name in callers {
        let claim = &canonical["claims"][index_of(name)];
        assert_eq!(claim["text"], value[name]["claim"]["text"]);
        assert_eq!(claim["citation_ids"], json!([extra_id, all_ids[0]]));
        assert_eq!(claim["source_expressions"][0]["expression"], extra["text"]);
    }
    let mut bad = value.clone();
    bad[callers[1]]["primary_source"]["citation_id"] = json!(all_ids[0]);
    let mut failed = json!({});
    value_error(contract::validate_explanation(&bad, &refs, &scopes, Some(&mut failed)), "model_output_invalid");
    assert_eq!(failed, json!({}));
}

/// test_caller_binding_rejects_other_review_roles_and_unauthorized_source_ids
#[test]
fn caller_binding_rejects_other_review_roles_and_unauthorized_source_ids() {
    let f = Fixture::new();
    let caller = "renderer_result_property_use_review";
    let good = f.structured_explanation();
    let scopes = [
        json!({"feature_path_review": ["source:src/note.js"]}),
        json!({"input_transformations_review": ["source:src/note.js"]}),
        json!({"disk_write_operations_review": ["source:invented.js"]}),
        json!({"electron-renderer": ["source:src/note.js"]}),
        wrap(caller, &json!(["c1"])),
        wrap(caller, &json!(["source:invented.js"])),
        wrap(caller, &json!([])),
        wrap(caller, &json!(["source:src/note.js", "source:src/note.js"])),
        wrap(caller, &json!("source:src/note.js")),
        wrap(caller, &json!([true])),
    ];
    let c = &f.citations;
    let name = json!(caller);
    for scope in &scopes {
        let calls: [Box<dyn Fn() -> R<Value>>; 6] = [
            Box::new(|| contract::explanation_schema(c, scope)),
            Box::new(|| contract::explanation_review_schema(&name, c, scope)),
            Box::new(|| contract::named_explanation_review_schema(&name, c, scope)),
            Box::new(|| contract::validate_explanation(&good, c, scope, None)),
            Box::new(|| contract::validate_explanation_review(&name, &good[caller], c, scope)),
            Box::new(|| contract::validate_named_explanation_review(&name, &wrap(caller, &good[caller]), c, scope)),
        ];
        for invoke in calls {
            value_error(invoke(), "invalid_evidence");
        }
    }
}

/// test_unbound_and_main_only_schema_order_has_explicit_frozen_goldens
#[test]
fn unbound_and_main_only_schema_order_has_explicit_frozen_goldens() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &extra_source("bootstrap.js", "const value = 1;\n"));
    assert_eq!(MAIN_REVIEWS, ["main_window_creation_review", "main_window_document_load_call_review", "main_window_preload_configuration_review"]);
    for (scope, expected) in [
        (Value::Null, "b6cef44e69d84ade01f18d333aedce22dbf8756c9213cb2fca14cb6cf33e496e"),
        (json!({}), "b6cef44e69d84ade01f18d333aedce22dbf8756c9213cb2fca14cb6cf33e496e"),
        (scopes(&MAIN_REVIEWS, "source:bootstrap.js"), "8460641d1800076e16c81c7e254f507c5d351b2c91e919061a8c9332c12339e4"),
    ] {
        let mut schemas = vec![contract::explanation_schema(&refs, &scope).unwrap()];
        for name in REVIEW_FIELDS {
            schemas.push(contract::explanation_review_schema(&json!(name), &refs, &scope).unwrap());
        }
        for name in REVIEW_FIELDS {
            schemas.push(contract::named_explanation_review_schema(&json!(name), &refs, &scope).unwrap());
        }
        let raw = Dumps::new().ascii(false).compact().dumps(&Value::Array(schemas));
        assert_eq!(sha(raw.as_bytes()), expected); // BUILD31 order-only migration; all BUILD23 field definitions preserved.
    }
}

/// test_disk_review_binding_restricts_only_primary_and_preserves_limits
#[test]
fn disk_review_binding_restricts_only_primary_and_preserves_limits() {
    let f = Fixture::new();
    let refs = with_extra(&f.citations, &extra_source("entry.js", "const value = 1;\n"));
    let name = "disk_write_operations_review";
    let scope = wrap(name, &json!(["source:entry.js"]));
    let plain = contract::explanation_schema(&refs, &NULL).unwrap();
    let scoped = contract::explanation_schema(&refs, &scope).unwrap();
    let primary = &scoped["properties"][name]["properties"]["primary_source"];
    assert_eq!(primary["properties"]["citation_id"]["enum"], json!(["source:entry.js"]));
    let supports = &scoped["properties"][name]["properties"]["supporting_sources"];
    assert_eq!(*supports, plain["properties"][name]["properties"]["supporting_sources"]);
    assert_eq!((supports["minItems"].clone(), supports["maxItems"].clone()), (json!(0), json!(3)));
    for other in REVIEW_FIELDS {
        if other != name {
            assert_eq!(dumps(&scoped["properties"][other]), dumps(&plain["properties"][other]));
        }
    }
    assert_eq!(scoped["properties"][name]["properties"]["claim"], plain["properties"][name]["properties"]["claim"]);
    let bare = contract::explanation_review_schema(&json!(name), &refs, &scope).unwrap();
    assert_eq!(bare, scoped["properties"][name]);
    let named = contract::named_explanation_review_schema(&json!(name), &refs, &scope).unwrap();
    assert_eq!(named["properties"][name], scoped["properties"][name]);
}

/// test_disk_review_binding_rejects_unlisted_sources_and_never_rewrites_raw_claim
#[test]
fn disk_review_binding_rejects_unlisted_sources_and_never_rewrites_raw_claim() {
    let f = Fixture::new();
    let name = "disk_write_operations_review";
    let allowed = f.citations[1]["citation_id"].as_str().unwrap().to_string();
    let mut value = f.structured_explanation()[name].clone();
    value["claim"]["text"] = json!("  Literal \"quoted\" <node> \u{1} stays parsed text.  ");
    let snapshot = value.clone();
    let actual = contract::validate_named_explanation_review(&json!(name), &wrap(name, &value), &f.citations, &wrap(name, &json!([allowed]))).unwrap();
    assert_eq!(actual, wrap(name, &snapshot));
    for invalid in [json!([true]), json!(["source:forged.js"]), json!([]), json!([allowed, allowed]), json!(allowed)] {
        value_error(contract::explanation_schema(&f.citations, &wrap(name, &invalid)), "invalid_evidence");
    }
    assert_eq!(value, snapshot);
}
