//! `LiveView`: what the person sees while a project job works (founder, 2026-10-20): the actor's
//! reasoning streaming in a reasoning block (animated while it thinks), the actions it took, and
//! the current phase. Posted at most once a second; failures never touch the job.
//!
//! The state lives here; the loop, the turn and the pending flush task belong to the host (the
//! Python proxy object in the bridge), so every method takes the [`Rt`] and the view's handle.

use super::py;
use super::{Rt, RtErr, R};
use crate::chat_agent::support::monotonic;
use earendel_job::jobs_py as jp;
use pycompat::text;
use serde_json::{json, Value};
use std::sync::Mutex;

#[derive(Debug, Clone)]
pub struct LiveState {
    pub reasoning: String,
    pub steps: Vec<Value>,
    pub thinking: bool,
    pub turn_started: f64,
    pub last_post: f64,
    pub closed: bool,
}

impl LiveState {
    pub fn new() -> LiveState {
        LiveState { reasoning: String::new(), steps: Vec::new(), thinking: false, turn_started: monotonic(), last_post: 0.0, closed: false }
    }

    /// The state change of `sink(kind, text)` (before `schedule()`).
    pub fn take(&mut self, kind: &Value, text: &Value) -> R<()> {
        match kind.as_str() {
            Some("turn") => {
                self.reasoning.clear();
                self.thinking = true;
                self.turn_started = monotonic();
            }
            Some("thinking") => {
                let Some(more) = text.as_str() else {
                    return Err(RtErr::raise("TypeError", format!("can only concatenate str (not \"{}\") to str", py::type_name(text))));
                };
                let joined = format!("{}{more}", self.reasoning);
                self.reasoning = text::tail(&joined, 12000).to_string();
                self.thinking = true;
            }
            Some("text") => self.thinking = false,
            Some("step") => {
                self.steps.push(text.clone());
                if self.steps.len() > 10 {
                    let drop = self.steps.len() - 10;
                    self.steps.drain(..drop);
                }
                self.thinking = false;
            }
            _ => {}
        }
        Ok(())
    }

    /// `render()` with the turn's current notice.
    pub fn render(&self, notice: &Value) -> R<String> {
        let mut parts = Vec::new();
        if !text::strip(&self.reasoning).is_empty() {
            let safe = text::tail(&self.reasoning, 3500).replace('<', "\u{2039}").replace('>', "\u{203a}");
            let quoted: Vec<String> = jp::splitlines(&safe)
                .into_iter()
                .map(|line| if text::strip(line).is_empty() { ">".to_string() } else { format!("> {line}") })
                .collect();
            let quoted = quoted.join("\n");
            if self.thinking {
                parts.push(format!("<details type=\"reasoning\" done=\"false\">\n<summary>Sta ragionando\u{2026}</summary>\n{quoted}\n</details>"));
            } else {
                let seconds = ((monotonic() - self.turn_started) as i64).max(1);
                parts.push(format!(
                    "<details type=\"reasoning\" done=\"true\" duration=\"{seconds}\">\n<summary>Ragionamento</summary>\n{quoted}\n</details>"
                ));
            }
        }
        if !self.steps.is_empty() {
            let mut lines = Vec::new();
            for step in &self.steps {
                let Some(step) = step.as_str() else {
                    return Err(RtErr::raise("TypeError", format!("can only concatenate str (not \"{}\") to str", py::type_name(step))));
                };
                lines.push(format!("- {step}"));
            }
            parts.push(lines.join("\n"));
        }
        if py::truthy(notice) {
            let Some(notice) = notice.as_str() else {
                return Err(RtErr::raise("TypeError", format!("can only concatenate str (not \"{}\") to str", py::type_name(notice))));
            };
            parts.push(format!("*{notice}*"));
        }
        Ok(parts.join("\n\n"))
    }

    /// Attributes the Python object exposes.
    pub fn attribute(&self, name: &str) -> Option<Value> {
        Some(match name {
            "reasoning" => json!(self.reasoning),
            "steps" => Value::Array(self.steps.clone()),
            "thinking" => json!(self.thinking),
            "turn_started" => pycompat::json::float(self.turn_started),
            "last_post" => pycompat::json::float(self.last_post),
            "closed" => json!(self.closed),
            _ => return None,
        })
    }
}

impl Default for LiveState {
    fn default() -> Self {
        LiveState::new()
    }
}

/// One view: its state, shared by the host's calls (never locked across a host call).
pub struct LiveView {
    pub state: Mutex<LiveState>,
}

impl LiveView {
    pub fn new() -> LiveView {
        LiveView { state: Mutex::new(LiveState::new()) }
    }

    fn st(&self) -> std::sync::MutexGuard<'_, LiveState> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// `close()`: the job ended, no live update may land after (and overwrite) the final message.
    pub fn close(&self, rt: &Rt, view: &Value) -> R<()> {
        self.st().closed = true;
        let pending = rt.attr(view, "pending")?;
        if !pending.is_null() && !py::truthy(&rt.sync(&pending, Some("done"), vec![])?) {
            rt.sync(&pending, Some("cancel"), vec![])?;
        }
        Ok(())
    }

    /// `sink(kind, text)`.
    pub fn sink(&self, rt: &Rt, view: &Value, kind: &Value, text: &Value) -> R<()> {
        self.st().take(kind, text)?;
        self.schedule(rt, view)
    }

    /// `schedule()`: one flush at most a second after the previous post.
    pub fn schedule(&self, rt: &Rt, view: &Value) -> R<()> {
        if self.st().closed {
            return Ok(());
        }
        let turn = rt.attr(view, "turn")?;
        if py::truthy(&rt.get(&turn, "cancelled")?) {
            return Ok(());
        }
        let pending = rt.attr(view, "pending")?;
        if !pending.is_null() && !py::truthy(&rt.sync(&pending, Some("done"), vec![])?) {
            return Ok(());
        }
        let delay = (1.0 - (monotonic() - self.st().last_post)).max(0.0);
        let flush = rt.attr(view, "flush")?;
        let task = rt.env.create_task(&flush, vec![pycompat::json::float(delay)], Default::default())?;
        rt.set_attr(view, "pending", task)
    }

    /// `flush(delay)`.
    pub fn flush(&self, rt: &Rt, view: &Value, delay: &Value) -> R<()> {
        rt.sleep(delay)?;
        if self.st().closed {
            return Ok(());
        }
        self.st().last_post = monotonic();
        let attempt = (|| -> R<()> {
            let lp = rt.attr(view, "loop")?;
            let turn = rt.attr(view, "turn")?;
            let content = self.render(rt, view)?;
            rt.post_live(&lp, &turn, &json!(content))
        })();
        match attempt {
            Err(e) if e.caught() => Ok(()),
            other => other,
        }
    }

    /// `render()`.
    pub fn render(&self, rt: &Rt, view: &Value) -> R<String> {
        let turn = rt.attr(view, "turn")?;
        let notice = rt.get(&turn, "notice")?;
        let state = self.st().clone();
        state.render(&notice)
    }
}

impl Default for LiveView {
    fn default() -> Self {
        LiveView::new()
    }
}
