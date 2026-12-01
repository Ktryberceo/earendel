//! Optional tools belong to the same guarded job. Looking up a schema adds a tool
//! result to the conversation without changing the model's cached prefix.
use super::*;
use earendel_core::tool_search::{rank, words};
use std::cmp::Reverse;

pub(super) fn schemas() -> [Value; 2] {
    [
        json!({"type":"function","function":{"name":"find_tools",
            "description":"Find an available capability by name or English keywords before searching for external software. Returns matching tool schemas.",
            "parameters":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}}}),
        json!({"type":"function","function":{"name":"use_tool",
            "description":"Call a deferred tool that find_tools lists with via=use_tool.",
            "parameters":{"type":"object","properties":{"name":{"type":"string"},"arguments":{"type":"object"}},"required":["name","arguments"]}}}),
    ]
}

/// The native browser is the first capability omitted by an imperfect route.
/// This allowlist only affects the gateway. Native tools retain their own paths.
pub(super) fn gateway_allows(h: &Host<'_>, name: &str) -> bool {
    name == "check_web" && h.workspace.has("check_web")
}

pub(super) fn find(job: &Job, h: &Host<'_>, query: &str) -> Value {
    let query = query.trim();
    let asked = words(query);
    let mut ranked = Vec::new();
    let mut names = Vec::new();
    for tool in py::list(&catalog_tools(job, h, true)) {
        let spec = &tool["function"];
        let name = spec["name"].as_str().unwrap_or("");
        if name == "observe_app" && !(job.inputs.needs_launch() && h.workspace.has("observe_app")) {
            continue;
        }
        let description = spec["description"].as_str().unwrap_or("");
        let (score, extra) = rank(&asked, name, description, query.eq_ignore_ascii_case(name));
        names.push(s(name));
        if score > 0 {
            let mut item = spec.clone();
            if gateway_allows(h, name) && !job.web_job(h) {
                item["via"] = s("use_tool");
                item["usage"] = s("Supply the project-relative path of an HTML file that exists.");
            }
            ranked.push((Reverse(score), extra, item));
        }
    }
    ranked.sort_by_key(|r| (r.0, r.1));
    let matches: Vec<Value> = ranked
        .into_iter()
        .take(5)
        .map(|(_, _, item)| item)
        .collect();
    if matches.is_empty() {
        return json!({"ok":true,"matches":[],"available":names});
    }
    json!({"ok":true,"matches":matches})
}
