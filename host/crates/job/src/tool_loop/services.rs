use super::*;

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
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::validated_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
            Err(reason) => return Ok(reason.without_detail()),
        };
        self.history_push(json!({"step": turn, "phase": "connector_read", "connector": connector, "tool": tool}));
        let (service, action) = (connector.clone(), if tool.is_empty() { "elenco strumenti".to_string() } else { tool.clone() });
        let result = tokio::task::spawn_blocking(move || connectors.read(&connector, &tool, &parsed))
            .await
            .map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": service, "action": action, "state": state}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
    }

    /// `connector_write`: one write to a connected service, after the person's yes on the app's card
    /// for exactly this call; the job waits within its deadline. A no, an expired card or a refusal
    /// is a result the model reads.
    pub(super) async fn connector_write(&self, h: &Host<'_>, arguments: &Value, turn: i64) -> JR<Value> {
        let Some(connectors) = h.connectors else {
            return Ok(Value::from_iter([("ok", json!(false)), ("reason", Reason::UnknownTool.value()), ("tools", self.offered_tool_names(h))]));
        };
        let arg = |k: &str| py::str_of(get(arguments, k));
        let (connector, tool) = (arg("connector"), arg("tool"));
        let parsed = match crate::connector_tool::validated_arguments(&arg("arguments")) {
            Ok(parsed) => parsed,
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
        self.history_push(json!({"step": turn, "phase": "connector_write", "connector": connector, "tool": tool}));
        let attempt = |connector: String, tool: String, parsed: Value, chat: String| {
            tokio::task::spawn_blocking(move || connectors.write(&connector, &tool, &parsed, &chat))
        };
        let mut result = attempt(connector.clone(), tool.clone(), parsed.clone(), chat.clone()).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?;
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
                attempt(connector.clone(), tool.clone(), parsed, chat).await.map_err(|e| JobError::raise("RuntimeError", e.to_string()))?
            } else {
                Reason::WriteDenied.with_detail("The person did not allow this change (or did not answer in time). Do not ask again for the same change; say in the summary what was not done.")
            };
        }
        let state = if py::truthy(get(&result, "ok")) { "ok" } else { "failed" };
        self.tl(|t| {
            t.connector_calls.push(json!({"service": connector, "action": tool, "state": state, "write": true}));
            if t.connector_calls.len() > 50 {
                t.connector_calls.remove(0);
            }
        });
        Ok(result)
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
