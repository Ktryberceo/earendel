use super::*;

struct ConnectorCall {
    connector: String,
    tool: String,
    arguments: Value,
}

impl ConnectorCall {
    fn decode(raw: &Value) -> Result<Self, Reason> {
        let field = |key| get(raw, key);
        let text = |value: &Value| value.as_str().map(str::to_owned).unwrap_or_else(|| py::str_of(value));
        let arguments = field("arguments");
        let arguments = match arguments.as_str() {
            Some(text) => crate::connector_tool::validated_arguments(text)?,
            None => crate::connector_tool::validated_arguments(&py::str_of(arguments))?,
        };
        Ok(Self { connector: text(field("connector")), tool: text(field("tool")), arguments })
    }
}


impl Job {
    /// web_search and read_web_page, run off the job's loop (blocking HTTP, bounded by earendel-web).
    pub(super) async fn web_tool(&self, h: &Host<'_>, name: &str, arguments: &Value) -> JR<Value> {
        let Some(web) = h.web else {
            return Ok(Value::from_iter([("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        if !self.with_state(|st| st.tl.connector_calls.is_empty()) {
            return Ok(Reason::WebAfterConnector.with_detail("This job read from a connected service, so it no longer uses the web."));
        }
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (query, url, from) = (arg("query"), arg("url"), arg("from").trim().parse::<usize>().unwrap_or(0));
        let search = name == "web_search";
        let joined = tokio::task::spawn_blocking(move || {
            if search {
                Err(web.search(&query, 6))
            } else {
                Ok(web.page(&url, from, earendel_web::DEFAULT_PAGE_CHARS))
            }
        })
        .await
        .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        Ok(match joined {
            Err(out) => {
                let ok = matches!(out.status, earendel_web::Status::Ok | earendel_web::Status::NoResults);
                let mut result = Value::from_iter([("ok", json!(ok)), ("status", json!(out.status)), ("provider", json!(out.provider))]);
                if ok {
                    result["results"] = json!(out.results);
                    if out.cached {
                        result["cached"] = json!(out.fetched_at.map(earendel_web::utc));
                    }
                }
                if !ok || out.stale || out.status == earendel_web::Status::NoResults {
                    result[if ok { "note" } else { "detail" }] = s(&out.message);
                }
                if !ok {
                    result["reason"] = if out.status == earendel_web::Status::Offline { Reason::Offline } else { Reason::SearchFailed }.value();
                }
                result
            }
            Ok(page) if page.status == earendel_web::PageStatus::Ok => {
                let source = page.final_url.clone();
                self.tl(|t| {
                    if !t.web_sources.contains(&source) {
                        t.web_sources.push(source.clone());
                    }
                });
                let mut result = Value::from_iter([("ok", json!(true)), ("source", s(&source)), ("title", s(&page.title)), ("text", s(&page.text))]);
                if page.truncated || page.from > 0 {
                    result["part"] = json!({"from": page.from, "next_from": page.next_from, "total_chars": page.total_chars});
                }
                if page.stale {
                    result["note"] = s(&page.message);
                }
                result
            }
            Ok(page) => Value::from_iter([("ok", json!(false)), ("reason", json!(page.status)), ("detail", s(&page.message))]),
        })
    }

    /// `connector_read`, run off the job's loop (the host's HTTP to the service is blocking).
    pub(super) async fn connector_tool(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(Value::from_iter([("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        let call = match ConnectorCall::decode(arguments) {
            Ok(call) => call,
            Err(reason) => return Ok(reason.without_detail()),
        };
        self.history_push(json!({"step": turn, "phase": "connector_read", "connector": call.connector, "tool": call.tool}));
        let (call, result) = tokio::task::spawn_blocking(move || {
            let result = connectors.read(&call.connector, &call.tool, &call.arguments);
            (call, result)
        }).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        self.record_connector(call, &result, false);
        Ok(result)
    }

    /// `connector_write`: one write to a connected service, after the person's yes on the app's card
    /// for exactly this call; the job waits within its deadline. A no, an expired card or a refusal
    /// is a result the model reads.
    pub(super) async fn connector_write(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(Value::from_iter([("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        let call = match ConnectorCall::decode(arguments) {
            Ok(call) => call,
            Err(reason) => return Ok(reason.without_detail()),
        };
        let written = self.tl(|t| {
            t.connector_writes += 1;
            t.connector_writes - 1
        });
        if written >= crate::connector_tool::WRITES_PER_JOB {
            return Ok(Reason::TooManyWrites.with_detail("This job already asked for the most writes a job may: finish, and name what is left in the summary."));
        }
        let chat = self.with_state(|st| st.tl.chat_id.clone());
        self.history_push(json!({"step": turn, "phase": "connector_write", "connector": call.connector, "tool": call.tool}));
        let attempt = |call: ConnectorCall, chat: String| tokio::task::spawn_blocking(move || {
            let result = connectors.write(&call.connector, &call.tool, &call.arguments, &chat);
            (call, chat, result)
        });
        let (mut call, chat, mut result) = attempt(call, chat).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        if get(&result, "reason").as_str() == Some("confirmation_needed") {
            let pending = py::str_or_empty(get(&result, "pending"));
            let left = (self.remaining(h)? - 30.0).max(0.0);
            let started = std::time::Instant::now();
            let answer = loop {
                if let Some(answer) = connectors.write_answer(&pending) {
                    break answer;
                }
                if h.cancel.is_set() {
                    return Err(JobError::cancelled());
                }
                if started.elapsed().as_secs_f64() >= left {
                    break false;
                }
                tokio::time::sleep(std::time::Duration::from_millis(1000)).await;
            };
            result = if answer {
                let (retried, _, reply) = attempt(call, chat).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
                call = retried;
                reply
            } else {
                Reason::WriteDenied.with_detail("The person did not allow this change (or did not answer in time). Do not ask again for the same change; say in the summary what was not done.")
            };
        }
        self.record_connector(call, &result, true);
        Ok(result)
    }

    fn record_connector(&self, call: ConnectorCall, result: &Value, write: bool) {
        let state = if py::truthy(get(result, "ok")) { "ok" } else { "failed" };
        let action = if !write && call.tool.is_empty() { "elenco strumenti".into() } else { call.tool };
        let mut row = json!({"service": call.connector, "action": action, "state": state});
        if write { row["write"] = Value::Bool(true); }
        self.tl(|t| {
            t.connector_calls.push(row);
            if t.connector_calls.len() > 50 { t.connector_calls.remove(0); }
        });
    }

    /// The summary with the web pages the job read, so every delivered answer names its sources.
    /// Only when they fit the summary limit and the summary does not already cite them.
    pub fn with_web_sources(&self, summary: &Value) -> Value {
        let sources = self.with_state(|st| st.tl.web_sources.clone());
        let Some(text) = summary.as_str() else { return summary.clone() };
        let missing: Vec<&String> = sources.iter().filter(|u| !text.contains(u.as_str())).collect();
        if missing.is_empty() {
            return summary.clone();
        }
        let extended = format!("{}\n\nFonti web: {}", text.trim_end(), missing.iter().map(|u| u.as_str()).collect::<Vec<_>>().join(", "));
        if extended.encode_utf16().count() > dt::SUMMARY_MAX_CHARS {
            return summary.clone();
        }
        s(&extended)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn connector_call_preserves_argument_errors_and_legacy_names() {
        for raw in [json!({"connector":"x", "tool":"y"}), json!({"arguments":null}), json!({"arguments":"[]"})] {
            assert!(matches!(ConnectorCall::decode(&raw), Err(Reason::ArgumentsNotAnObject)));
        }
        let call = ConnectorCall::decode(&json!({"connector":0, "tool":true, "arguments":"  "})).unwrap();
        assert_eq!((call.connector.as_str(), call.tool.as_str(), call.arguments), ("0", "True", json!({})));
        let call = ConnectorCall::decode(&json!({"connector":"drive", "tool":"create", "arguments":r#"{"id":2}"#})).unwrap();
        assert_eq!(call.arguments, json!({"id":2}));
    }
}
