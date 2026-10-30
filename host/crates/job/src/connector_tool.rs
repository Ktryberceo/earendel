//! `connector_read`: the developer job's one door to the services the person connected in the
//! app (GitHub, Linear, Atlassian, Sentry, Notion: `earendel-host`'s `connectors`).
//!
//! Offered only when the host passes a [`Connectors`] with at least one connected service, so a
//! job with no connector (and every bench run, which passes none) has exactly the tools it had
//! before. Read-only: the host refuses any tool the service does not mark read-only, and a job
//! never writes to a service (the chat asks the person first; the job cannot ask).

use serde_json::{json, Value};

pub const NAME: &str = "connector_read";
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
    if let Some(list) = tools.as_array_mut() {
        list.push(tool(&readable));
    }
}

/// The `arguments` string as an object: empty means `{}`; anything but a JSON object is refused.
pub fn parse_arguments(text: &str) -> Result<Value, &'static str> {
    if text.trim().is_empty() {
        return Ok(json!({}));
    }
    match serde_json::from_str::<Value>(text) {
        Ok(value) if value.is_object() => Ok(value),
        _ => Err("arguments_not_an_object"),
    }
}

/// The step line a person reads in the job's progress.
pub fn step_text(arguments: &Value) -> String {
    let arg = |k: &str| arguments.get(k).and_then(Value::as_str).unwrap_or("").chars().take(60).collect::<String>();
    let tool = arg("tool");
    if tool.is_empty() {
        format!("guarda cosa offre {}", arg("connector"))
    } else {
        format!("legge da {}: {tool}", arg("connector"))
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
