use earendel_engine::cloud::chatgpt::{responses_request, responses_request_with_tools};
use earendel_job::developer_brief::{brief_schema, check_schema};
use serde_json::{json, Value};

#[test]
fn the_cloud_brief_and_its_review_send_closed_objects_including_array_items() {
    for original in [brief_schema(), check_schema()] {
        let body = json!({"model":"cloud/chatgpt/m","messages":[{"role":"user","content":"Plan my project"}],"format":original});
        for send in [responses_request, responses_request_with_tools] {
            let payload = send(&body, "m").unwrap();
            let format = &payload["text"]["format"];
            assert_eq!(format["type"], "json_schema");
            let mut expected = original.clone();
            expected["additionalProperties"] = json!(false);
            for field in expected["properties"].as_object_mut().unwrap().values_mut() {
                if field["items"]["type"] == "object" {
                    field["items"]["additionalProperties"] = json!(false);
                }
            }
            assert_eq!(format["schema"], expected);
            assert_eq!(format["strict"], true);
        }
        assert_eq!(&body["format"], original);
    }
}

#[test]
fn optional_fields_keep_their_omission_semantics() {
    let schema = earendel_job::developer_jobs::plan_schema();
    let body = json!({"model":"cloud/chatgpt/m","messages":[{"role":"user","content":"Plan my project"}],"format":schema});
    let sent = responses_request(&body,"m").unwrap();
    assert_eq!(sent["text"]["format"]["type"], "json_object");
    let guide = sent["input"].as_array().unwrap().last().unwrap();
    assert_eq!(guide["role"], "user");
    let encoded = guide["content"].as_str().unwrap().lines().last().unwrap();
    assert_eq!(serde_json::from_str::<Value>(encoded).unwrap(), *schema);
    assert!(!schema["required"].as_array().unwrap().contains(&json!("edits")));
}

#[test]
fn nested_schemas_and_property_names_stay_distinct() {
    let property = json!({"type":"object","properties":{"type":{"type":["string","null"]}},"required":["type"]});
    let schema = json!({"type":"object","$defs":{"entry":property},"properties":{
        "properties":{"type":"array","items":{"anyOf":[{"$ref":"#/$defs/entry"},property]}}
    },"required":["properties"]});
    let send = |schema: Value| responses_request(&json!({"messages":[{"role":"user","content":"JSON"}],"format":schema}),"m").unwrap();
    let result = send(schema.clone());
    let strict = &result["text"]["format"]["schema"];
    assert_eq!(strict["$defs"]["entry"]["additionalProperties"], false);
    assert_eq!(strict["properties"]["properties"]["items"]["anyOf"][1]["additionalProperties"], false);
    assert_eq!(strict["$defs"]["entry"]["properties"]["type"]["type"], json!(["string","null"]));
    for variant in [json!({"type":"object","additionalProperties":{"type":"integer"}}),
                    json!({"type":"object","properties":{"name":{"type":"string"}}})] {
        let mut nested = schema.clone();
        nested["$defs"]["entry"] = variant;
        assert_eq!(send(nested)["text"]["format"]["type"],"json_object");
    }
}
