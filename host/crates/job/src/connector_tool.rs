//! `connector_read`: the developer job's one door to the services the person connected in the
//! app (GitHub, Linear, Atlassian, Sentry, Notion: `earendel-host`'s `connectors`).
//!
//! Offered only when the host passes a [`Connectors`] with at least one connected service, so a
//! job with no connector (and every bench run, which passes none) has exactly the tools it had
//! before. `connector_read` is read-only. `connector_write` (docs/design/tool-parity.md, MCP) runs
//! a tool that changes data only after the person's yes on the app's card for exactly that call,
//! every time: the job waits for it within its deadline, and a no or no answer is a result.

use crate::refusals::Reason;
use serde_json::{json, Value};

pub const NAME: &str = "connector_read";
pub const WRITE_NAME: &str = "connector_write";
/// Writes a job may ask for: each one stops the job for the person.
pub const WRITES_PER_JOB: usize = 10;
/// `(required, optional)`: every argument is a string, as for every other job tool; `arguments`
/// is the service tool's arguments as JSON text.
pub const ARGUMENTS: (&[&str], &[&str]) = (&["connector", "tool"], &["arguments"]);

/// Tool names listed per service in the description; the rest come from `tool` "".
const LISTED_TOOLS: usize = 24;

/// The host's connectors as the job sees them. Both calls block (the host's HTTP is blocking);
/// the job runs `read` off its loop.
pub trait Connectors: Send + Sync {
    /// The connected services and their read tools, from what the host already knows (no
    /// network): `[{"id": "linear", "title": "Linear", "tools": [{"name", "description"}]}]`.
    fn readable(&self) -> Vec<Value>;
    /// One read call; the JSON the model reads (`ok`, then `result` or `reason`).
    fn read(&self, connector: &str, tool: &str, arguments: &Value) -> Value;
    /// The connected services and the tools that change data the person left on, as `readable`.
    fn writable(&self) -> Vec<Value> {
        Vec::new()
    }
    /// One write attempt for `chat`: done (`ok`), refused, or `{"ok": false, "reason":
    /// "confirmation_needed", "pending": id}` while the card waits for the person.
    fn write(&self, _connector: &str, _tool: &str, _arguments: &Value, _chat: &str) -> Value {
        Reason::WriteNotAllowed.without_detail()
    }
    /// The person's answer on card `pending`: None waiting, Some(yes), Some(false) for a no or a
    /// card that expired.
    fn write_answer(&self, _pending: &str) -> Option<bool> {
        Some(false)
    }
}

/// `connector_write`'s definition for the services in `writable`.
pub fn write_tool(writable: &[Value]) -> Value {
    let services: Vec<String> = writable
        .iter()
        .filter_map(|service| {
            let id = service.get("id")?.as_str()?;
            let names: Vec<&str> = service.get("tools").and_then(Value::as_array).into_iter().flatten().filter_map(|t| t.get("name").and_then(Value::as_str)).take(LISTED_TOOLS).collect();
            (!names.is_empty()).then(|| format!("{id} ({})", names.join(", ")))
        })
        .collect();
    json!({"type": "function", "function": {
        "name": WRITE_NAME,
        "description": format!(
            "Change data on a service the person connected (create an issue, comment, update a page). The person sees exactly this call and must allow it; the job waits. Only when the request asks for it. Writable: {}.",
            services.join("; ")
        ),
        "parameters": {"type": "object", "properties": {
            "connector": {"type": "string", "description": "The connector id."},
            "tool": {"type": "string", "description": "The connector's tool name."},
            "arguments": {"type": "string", "description": "The tool's arguments as a JSON object."}
        }, "required": ["connector", "tool"]}}})
}

/// The tool's definition for the connected services in `readable`.
pub fn tool(readable: &[Value]) -> Value {
    let services: Vec<String> = readable
        .iter()
        .filter_map(|service| {
            let id = service.get("id")?.as_str()?;
            let names: Vec<&str> = service
                .get("tools")
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
                .filter_map(|t| t.get("name").and_then(Value::as_str))
                .take(LISTED_TOOLS)
                .collect();
            Some(format!("{id} ({})", names.join(", ")))
        })
        .collect();
    json!({"type": "function", "function": {
        "name": NAME,
        "description": format!(
            "Read from a service the person connected (issues, pull requests, documents, errors). Read-only. \
             Connected: {}. Call with tool \"\" to list a connector's tools and their parameters.",
            services.join("; ")
        ),
        "parameters": {"type": "object", "properties": {
            "connector": {"type": "string", "description": "The connector id, e.g. linear."},
            "tool": {"type": "string", "description": "The connector's tool name, or \"\" to list them."},
            "arguments": {"type": "string", "description": "The tool's arguments as a JSON object, e.g. {\"id\": \"ENG-12\"}."}
        }, "required": ["connector", "tool"]}}})
}

/// Adds the tool to a job's tool list when a connector is connected; otherwise the list stays
/// exactly as it was (a job without connectors, the bench).
pub fn extend(tools: &mut Value, connectors: Option<&dyn Connectors>) {
    let Some(connectors) = connectors else { return };
    let readable = connectors.readable();
    if readable.is_empty() {
        return;
    }
    let writable: Vec<Value> = connectors.writable().into_iter().filter(|s| s.get("tools").and_then(Value::as_array).is_some_and(|t| !t.is_empty())).collect();
    if let Some(list) = tools.as_array_mut() {
        list.push(tool(&readable));
        if !writable.is_empty() {
            list.push(write_tool(&writable));
        }
    }
}

/// The `arguments` string as an object: empty means `{}`; anything but a JSON object is refused.
pub fn parse_arguments(text: &str) -> Result<Value, &'static str> {
    validated_arguments(text).map_err(Reason::as_str)
}

pub(crate) fn validated_arguments(text: &str) -> Result<Value, Reason> {
    if text.trim().is_empty() {
        return Ok(json!({}));
    }
    match serde_json::from_str::<Value>(text) {
        Ok(value) if value.is_object() => Ok(value),
        _ => Err(Reason::ArgumentsNotAnObject),
    }
}

/// The step line of a write.
pub fn write_step_text(arguments: &Value) -> String {
    let arg = |k: &str| arguments.get(k).and_then(Value::as_str).unwrap_or("").chars().take(60).collect::<String>();
    format!("{} {}: {}", earendel_i18n::pick("modifica su", "changes on"), arg("connector"), arg("tool"))
}

/// The step line a person reads in the job's progress.
pub fn step_text(arguments: &Value) -> String {
    let arg = |k: &str| arguments.get(k).and_then(Value::as_str).unwrap_or("").chars().take(60).collect::<String>();
    let tool = arg("tool");
    if tool.is_empty() {
        match earendel_i18n::english() {
            true => format!("looks at what {} offers", arg("connector")),
            false => format!("guarda cosa offre {}", arg("connector")),
        }
    } else {
        format!("{} {}: {tool}", earendel_i18n::pick("legge da", "reads from"), arg("connector"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_tool_names_each_connected_service_and_its_read_tools() {
        let readable = vec![
            json!({"id": "linear", "title": "Linear", "tools": [{"name": "get_issue"}, {"name": "list_issues"}]}),
            json!({"id": "sentry", "title": "Sentry", "tools": []}),
        ];
        let tool = tool(&readable);
        let description = tool["function"]["description"].as_str().unwrap();
        assert_eq!(tool["function"]["name"], json!(NAME));
        assert!(description.contains("linear (get_issue, list_issues)"), "{description}");
        assert!(description.contains("sentry ()"), "{description}");
        assert!(description.contains("Read-only"), "{description}");
        assert_eq!(tool["function"]["parameters"]["required"], json!(["connector", "tool"]));
    }

    struct Fake(Vec<Value>);

    impl Connectors for Fake {
        fn readable(&self) -> Vec<Value> {
            self.0.clone()
        }
        fn read(&self, _connector: &str, _tool: &str, _arguments: &Value) -> Value {
            json!({"ok": true})
        }
    }

    #[test]
    fn a_read_only_connector_returns_the_original_write_refusal() {
        let reply = Fake(Vec::new()).write("linear", "create_issue", &json!({}), "chat");
        assert_eq!(reply.to_string(), r#"{"ok":false,"reason":"write_not_allowed"}"#);
    }

    #[test]
    fn without_a_connected_service_the_job_tools_stay_the_same() {
        let base = json!([{"type": "function", "function": {"name": "read_file"}}]);
        let mut tools = base.clone();
        extend(&mut tools, None);
        assert_eq!(tools, base);
        extend(&mut tools, Some(&Fake(Vec::new())));
        assert_eq!(tools, base, "connectors present but none connected");
        extend(&mut tools, Some(&Fake(vec![json!({"id": "linear", "tools": [{"name": "get_issue"}]})])));
        assert_eq!(tools.as_array().unwrap().len(), 2);
        assert_eq!(tools[1]["function"]["name"], json!(NAME));
    }

    struct Writes;

    impl Connectors for Writes {
        fn readable(&self) -> Vec<Value> {
            vec![json!({"id": "linear", "tools": [{"name": "get_issue"}]})]
        }
        fn read(&self, _connector: &str, _tool: &str, _arguments: &Value) -> Value {
            json!({"ok": true})
        }
        fn writable(&self) -> Vec<Value> {
            vec![json!({"id": "linear", "tools": [{"name": "create_issue"}]}), json!({"id": "sentry", "tools": []})]
        }
    }

    #[test]
    fn write_tools_come_only_with_a_writable_service_and_name_its_tools() {
        let mut tools = json!([]);
        extend(&mut tools, Some(&Writes));
        assert_eq!((tools[0]["function"]["name"].clone(), tools[1]["function"]["name"].clone()), (json!(NAME), json!(WRITE_NAME)));
        let description = tools[1]["function"]["description"].as_str().unwrap();
        assert!(description.contains("linear (create_issue)") && !description.contains("sentry") && description.contains("must allow"), "{description}");
        let mut only_reads = json!([]);
        extend(&mut only_reads, Some(&Fake(vec![json!({"id": "linear", "tools": [{"name": "get_issue"}]})])));
        assert_eq!(only_reads.as_array().unwrap().len(), 1, "no writable tool: no connector_write");
    }

    #[test]
    fn arguments_are_a_json_object_or_nothing() {
        assert_eq!(parse_arguments(""), Ok(json!({})));
        assert_eq!(parse_arguments(" {\"id\": \"ENG-1\"} "), Ok(json!({"id": "ENG-1"})));
        assert_eq!(parse_arguments("[1]"), Err("arguments_not_an_object"));
        assert_eq!(parse_arguments("{"), Err("arguments_not_an_object"));
    }

    #[test]
    fn the_step_names_the_service_and_the_tool() {
        assert_eq!(step_text(&json!({"connector": "linear", "tool": "get_issue"})), "legge da linear: get_issue");
        assert_eq!(step_text(&json!({"connector": "github", "tool": ""})), "guarda cosa offre github");
    }
}
