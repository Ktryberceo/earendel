//! Pure decoders for the developer job's model transport (seam S3), ported from
//! `developer_jobs._read_http_body` and the `decode_line` closure of `developer_tools.chat_turn`.
//!
//! Both are byte-fed state machines with no I/O, so the async client (and its tests against a
//! fake Ollama) only moves bytes. Outcomes are the host's named error codes, which job receipts
//! and `tests/test_developer_transport.py` depend on.

use crate::py::{self, get};
use pycompat::json::dumps_utf8;
use pycompat::text::head;
use serde_json::{Map, Value};

pub const MAX_PLAN_BYTES: usize = 1024 * 1024;
pub const STREAM_LIMIT_BYTES: usize = 48 * 1024 * 1024;

pub const TRUNCATED: &str = "local_model_truncated";
pub const INVALID_UPSTREAM: &str = "invalid_upstream_response";
pub const TOO_LARGE: &str = "model_output_too_large";
pub const MODEL_INVALID: &str = "local_model_invalid";
pub const MODEL_FAILED: &str = "local_model_failed";
pub const THINKING_BUDGET: &str = "thinking_budget";
pub const INCOMPLETE: &str = "local_model_incomplete";

#[derive(Debug, Clone, PartialEq)]
enum Body {
    SizeLine,
    Data(usize),
    DataEnd,
    Trailer(usize),
    Length(usize),
    UntilClose,
    Done,
}

/// `_read_http_body`: bounded decoded HTTP body fragments, without buffering a full response.
#[derive(Debug)]
pub struct BodyReader {
    state: Body,
    pending: Vec<u8>,
    total: usize,
    limit: usize,
}

impl BodyReader {
    /// `headers` are lower-cased names with stripped values, as the Python head parser makes them.
    pub fn new(headers: &Map<String, Value>, limit: usize) -> Result<BodyReader, &'static str> {
        let transfer = headers.get("transfer-encoding").and_then(Value::as_str).unwrap_or("").to_lowercase();
        if !transfer.is_empty() && transfer != "chunked" {
            return Err(INVALID_UPSTREAM);
        }
        if !transfer.is_empty() && headers.contains_key("content-length") {
            return Err(INVALID_UPSTREAM);
        }
        let state = if !transfer.is_empty() {
            Body::SizeLine
        } else if let Some(raw) = headers.get("content-length") {
            let raw = raw.as_str().unwrap_or("");
            if raw.is_empty() || !raw.bytes().all(|b| b.is_ascii_digit()) {
                return Err(INVALID_UPSTREAM);
            }
            // Python's int() has no size limit; anything beyond usize is over the limit.
            let size = raw.parse::<usize>().unwrap_or(usize::MAX);
            if size > limit {
                return Err(TOO_LARGE);
            }
            if size == 0 {
                Body::Done
            } else {
                Body::Length(size)
            }
        } else {
            Body::UntilClose
        };
        Ok(BodyReader { state, pending: Vec::new(), total: 0, limit })
    }

    pub fn done(&self) -> bool {
        self.state == Body::Done
    }

    /// Feed received bytes; returns the decoded body bytes they complete.
    pub fn feed(&mut self, input: &[u8]) -> Result<Vec<u8>, &'static str> {
        self.pending.extend_from_slice(input);
        let mut out = Vec::new();
        loop {
            match self.state.clone() {
                Body::Done => {
                    self.pending.clear();
                    return Ok(out);
                }
                Body::UntilClose => {
                    self.total += self.pending.len();
                    if self.total > self.limit {
                        return Err(TOO_LARGE);
                    }
                    out.append(&mut self.pending);
                    return Ok(out);
                }
                Body::Length(left) => {
                    let n = left.min(self.pending.len());
                    out.extend(self.pending.drain(..n));
                    self.state = if left == n { Body::Done } else { Body::Length(left - n) };
                    if self.pending.is_empty() || self.state == Body::Done {
                        if self.state == Body::Done {
                            self.pending.clear();
                        }
                        return Ok(out);
                    }
                }
                Body::SizeLine => {
                    let Some(newline) = self.pending.iter().position(|&b| b == b'\n') else {
                        return Ok(out);
                    };
                    let line: Vec<u8> = self.pending.drain(..=newline).collect();
                    let size = chunk_size(&line)?;
                    if !line.ends_with(b"\r\n") {
                        return Err(INVALID_UPSTREAM);
                    }
                    if self.total.saturating_add(size) > self.limit {
                        return Err(TOO_LARGE);
                    }
                    if size == 0 {
                        self.state = Body::Trailer(0);
                    } else {
                        self.total += size;
                        self.state = Body::Data(size);
                    }
                }
                Body::Data(left) => {
                    if self.pending.is_empty() {
                        return Ok(out);
                    }
                    let n = left.min(self.pending.len());
                    out.extend(self.pending.drain(..n));
                    self.state = if left == n { Body::DataEnd } else { Body::Data(left - n) };
                }
                Body::DataEnd => {
                    if self.pending.len() < 2 {
                        return Ok(out);
                    }
                    if &self.pending[..2] != b"\r\n" {
                        return Err(INVALID_UPSTREAM);
                    }
                    self.pending.drain(..2);
                    self.state = Body::SizeLine;
                }
                Body::Trailer(seen) => {
                    let Some(newline) = self.pending.iter().position(|&b| b == b'\n') else {
                        return Ok(out);
                    };
                    let line: Vec<u8> = self.pending.drain(..=newline).collect();
                    let seen = seen + line.len();
                    if seen > 65536 {
                        return Err(INVALID_UPSTREAM);
                    }
                    if line == b"\r\n" {
                        self.state = Body::Done;
                        continue;
                    }
                    if !line.ends_with(b"\r\n") || !line.contains(&b':') {
                        return Err(INVALID_UPSTREAM);
                    }
                    self.state = Body::Trailer(seen);
                }
            }
        }
    }

    /// The connection closed: the outcome of what was left unread.
    pub fn eof(&mut self) -> Result<(), &'static str> {
        match self.state {
            Body::Done | Body::UntilClose => Ok(()),
            Body::SizeLine => {
                if self.pending.is_empty() {
                    Err(TRUNCATED)
                } else {
                    // readline() returns the partial line: its size is parsed, then it lacks CRLF.
                    let line = std::mem::take(&mut self.pending);
                    chunk_size(&line)?;
                    Err(INVALID_UPSTREAM)
                }
            }
            Body::Trailer(seen) => {
                if self.pending.is_empty() {
                    return Err(TRUNCATED);
                }
                if seen + self.pending.len() > 65536 {
                    return Err(INVALID_UPSTREAM);
                }
                Err(INVALID_UPSTREAM)
            }
            Body::Data(_) | Body::DataEnd | Body::Length(_) => Err(TRUNCATED),
        }
    }
}

/// The hex size of a chunk-size line (`line.split(b';', 1)[0].strip()`).
fn chunk_size(line: &[u8]) -> Result<usize, &'static str> {
    let raw = line.split(|&b| b == b';').next().unwrap_or(b"");
    let raw = trim_ascii(raw);
    if raw.is_empty() || !raw.iter().all(u8::is_ascii_hexdigit) {
        return Err(INVALID_UPSTREAM);
    }
    let text = std::str::from_utf8(raw).unwrap();
    Ok(usize::from_str_radix(text, 16).unwrap_or(usize::MAX))
}

/// `bytes.strip()`: ASCII whitespace (space, \t, \n, \r, \x0b, \x0c).
fn trim_ascii(b: &[u8]) -> &[u8] {
    let ws = |c: &u8| matches!(c, b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c);
    let start = b.iter().position(|c| !ws(c)).unwrap_or(b.len());
    let end = b.iter().rposition(|c| !ws(c)).map(|i| i + 1).unwrap_or(start);
    &b[start..end]
}

/// What a decoded line contributed, for the live view and the progress observer.
#[derive(Debug, Clone, PartialEq)]
pub enum Event {
    /// `live('thinking' | 'text', fragment)`.
    Live(&'static str, String),
    /// `observer({'outputbytes': …, 'thinkingbytes': …})`.
    Progress(usize, usize),
}

/// The NDJSON lines of one `/api/chat` stream (`decode_line` of `chat_turn`).
#[derive(Debug)]
pub struct ChatStream {
    model: String,
    think_budget: Option<usize>,
    pending: Vec<u8>,
    pub content: Vec<String>,
    pub reasoning: Vec<String>,
    pub calls: Vec<Value>,
    pub final_frame: Option<Value>,
    pub firstcontent_ms: Option<f64>,
    pub outputbytes: usize,
    pub thinkingbytes: usize,
    pub upstream_error: Option<String>,
}

impl ChatStream {
    pub fn new(model: &str, think_budget: Option<usize>) -> Self {
        ChatStream {
            model: model.to_string(),
            think_budget: think_budget.filter(|b| *b > 0),
            pending: Vec::new(),
            content: Vec::new(),
            reasoning: Vec::new(),
            calls: Vec::new(),
            final_frame: None,
            firstcontent_ms: None,
            outputbytes: 0,
            thinkingbytes: 0,
            upstream_error: None,
        }
    }

    /// Feed decoded body bytes; complete lines are decoded at once (`elapsed_ms` stamps the first
    /// content).
    pub fn feed(&mut self, body: &[u8], elapsed_ms: f64, events: &mut Vec<Event>) -> Result<(), &'static str> {
        self.pending.extend_from_slice(body);
        while let Some(newline) = self.pending.iter().position(|&b| b == b'\n') {
            let raw: Vec<u8> = self.pending.drain(..=newline).collect();
            self.decode_line(&raw[..raw.len() - 1], elapsed_ms, events)?;
        }
        Ok(())
    }

    /// End of body: the last unterminated line, then a complete `done:true` stream is required.
    pub fn finish(&mut self, elapsed_ms: f64, events: &mut Vec<Event>) -> Result<(), &'static str> {
        if !self.pending.is_empty() {
            let raw = std::mem::take(&mut self.pending);
            self.decode_line(&raw, elapsed_ms, events)?;
        }
        if self.final_frame.is_none() {
            return Err(INCOMPLETE);
        }
        Ok(())
    }

    fn decode_line(&mut self, raw: &[u8], elapsed_ms: f64, events: &mut Vec<Event>) -> Result<(), &'static str> {
        if trim_ascii(raw).is_empty() {
            return Ok(());
        }
        if self.final_frame.is_some() {
            return Err(MODEL_INVALID);
        }
        // json.loads(bytes) also accepts UTF-16/32 with a BOM; Ollama sends UTF-8.
        let response: Value = serde_json::from_slice(raw).map_err(|_| MODEL_INVALID)?;
        if !response.is_object() {
            return Err(MODEL_INVALID);
        }
        if let Some(error) = response.get("error") {
            self.upstream_error = Some(head(&py::py_str(error), 300).to_string());
            return Err(MODEL_FAILED);
        }
        let model_ok = match response.get("model") {
            None => true,
            Some(m) => m.as_str() == Some(self.model.as_str()),
        };
        if !model_ok || !get(&response, "done").is_boolean() {
            return Err(MODEL_INVALID);
        }
        let message = get(&response, "message");
        if !message.is_object() {
            return Err(MODEL_INVALID);
        }
        let fragment = match message.get("content") {
            None => String::new(),
            Some(Value::String(s)) => s.clone(),
            Some(_) => return Err(MODEL_INVALID),
        };
        let thinking = match message.get("thinking") {
            None => String::new(),
            Some(Value::String(s)) => s.clone(),
            Some(_) => return Err(MODEL_INVALID),
        };
        let received = match message.get("tool_calls") {
            Some(v) if py::truthy(v) => match v {
                Value::Array(a) => a.clone(),
                _ => return Err(MODEL_INVALID),
            },
            _ => Vec::new(),
        };
        self.calls.extend(received.iter().cloned());
        let size = fragment.len() + dumps_utf8(&Value::Array(received)).len();
        if self.outputbytes + size > MAX_PLAN_BYTES || self.thinkingbytes + thinking.len() > MAX_PLAN_BYTES {
            return Err(TOO_LARGE);
        }
        if size > 0 && self.firstcontent_ms.is_none() {
            self.firstcontent_ms = Some(elapsed_ms);
        }
        self.outputbytes += size;
        self.thinkingbytes += thinking.len();
        self.content.push(fragment.clone());
        if let Some(budget) = self.think_budget {
            if self.thinkingbytes > budget && self.calls.is_empty() && pycompat::text::strip(&self.content.concat()).is_empty() {
                return Err(THINKING_BUDGET);
            }
        }
        self.reasoning.push(thinking.clone());
        if !thinking.is_empty() || !fragment.is_empty() {
            if !thinking.is_empty() {
                events.push(Event::Live("thinking", thinking.clone()));
            } else {
                events.push(Event::Live("text", fragment.clone()));
            }
        }
        if size > 0 || !thinking.is_empty() {
            events.push(Event::Progress(self.outputbytes, self.thinkingbytes));
        }
        if get(&response, "done").as_bool() == Some(true) {
            self.final_frame = Some(response);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn headers(v: Value) -> Map<String, Value> {
        v.as_object().unwrap().clone()
    }

    #[test]
    fn chunked_body_with_trailer() {
        let mut r = BodyReader::new(&headers(json!({"transfer-encoding": "chunked"})), 100).unwrap();
        let mut out = r.feed(b"3\r\nabc\r\n2;x=1\r\nde\r\n0\r\nX-T: 1\r\n\r\n").unwrap();
        assert_eq!(out, b"abcde");
        assert!(r.done());
        out = r.feed(b"ignored").unwrap();
        assert!(out.is_empty());
    }

    #[test]
    fn body_errors_have_python_codes() {
        let chunked = || BodyReader::new(&headers(json!({"transfer-encoding": "chunked"})), 4).unwrap();
        assert_eq!(chunked().feed(b"zz\r\n"), Err(INVALID_UPSTREAM));
        assert_eq!(chunked().feed(b"5\r\n"), Err(TOO_LARGE));
        assert_eq!(chunked().feed(b"3\n"), Err(INVALID_UPSTREAM));
        let mut r = chunked();
        r.feed(b"3\r\nab").unwrap();
        assert_eq!(r.eof(), Err(TRUNCATED));
        let mut r = chunked();
        assert_eq!(r.feed(b"3\r\nabcXY"), Err(INVALID_UPSTREAM));
        assert!(BodyReader::new(&headers(json!({"transfer-encoding": "gzip"})), 4).is_err());
        assert_eq!(BodyReader::new(&headers(json!({"content-length": "9"})), 4).unwrap_err(), TOO_LARGE);
        assert_eq!(BodyReader::new(&headers(json!({"content-length": "-1"})), 4).unwrap_err(), INVALID_UPSTREAM);
    }

    #[test]
    fn chat_stream_rules() {
        let mut events = Vec::new();
        let mut s = ChatStream::new("m", None);
        s.feed(b"{\"model\":\"m\",\"done\":false,\"message\":{\"content\":\"hi\"}}\n", 5.0, &mut events).unwrap();
        s.feed(b"{\"model\":\"m\",\"done\":true,\"message\":{\"content\":\"\"}}", 9.0, &mut events).unwrap();
        s.finish(10.0, &mut events).unwrap();
        assert_eq!(s.content.concat(), "hi");
        assert_eq!(s.firstcontent_ms, Some(5.0));
        let mut s = ChatStream::new("m", None);
        assert_eq!(s.feed(b"{\"model\":\"other\",\"done\":false,\"message\":{}}\n", 0.0, &mut events), Err(MODEL_INVALID));
        let mut s = ChatStream::new("m", None);
        assert_eq!(s.feed(b"{\"error\":\"boom\"}\n", 0.0, &mut events), Err(MODEL_FAILED));
        assert_eq!(s.upstream_error.as_deref(), Some("boom"));
        let mut s = ChatStream::new("m", None);
        assert_eq!(s.finish(0.0, &mut events), Err(INCOMPLETE));
    }
}
