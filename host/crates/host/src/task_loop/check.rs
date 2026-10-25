//! `python3 task_loop.py check`: the module's own assertions, then "ok".

use super::handle::health_payload;
use super::state::{Task, Turn};
use super::testing::{host_with, ok, quiet_services, run, scratch};
use super::turns::{cancel_turns, schedule, single_forward};
use super::view::{assess, continuation_body, snapshot, stop_target};
use serde_json::{json, Value};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;

fn ensure(condition: bool, what: &str) -> Result<(), String> {
    if condition {
        Ok(())
    } else {
        Err(what.to_string())
    }
}

fn view(message: Value) -> Result<Value, String> {
    assess(&message).map_err(|e| e.to_string())
}

pub fn check() -> Result<(), String> {
    let sentence = json!({"role": "assistant", "content": "Il casco è quello di Daft Punk.", "done": true, "output": []});
    ensure(view(sentence.clone())?["finished"] == json!(true), "sentence finished")?;
    ensure(view(sentence)?["verified"] == json!([]), "sentence verified")?;
    for short in ["42", "Sì."] {
        let v = view(json!({"role": "assistant", "content": short, "done": true, "output": []}))?;
        ensure(v["finished"] == json!(true) && v["verified"] == json!([]), short)?;
    }
    let v = view(json!({"role": "assistant", "content": "Adesso cerco le informazioni e preparo il file.", "done": true, "output": []}))?;
    ensure(v["finished"] == json!(true) && v["tools"] == json!([]) && v["verified"] == json!([]), "promise")?;
    let v = view(json!({"role": "assistant", "content": "<think>cerco il casco</think>", "done": true}))?;
    ensure(v["finished"] == json!(false) && v["reason"] == json!("pensiero"), "thought")?;
    ensure(view(json!({"role": "assistant", "content": "<think>non chiudo", "done": true}))?["reason"] == json!("pensiero"), "open thought")?;
    let after_search = json!({"role": "assistant", "content": "", "done": true, "output": [
        {"type": "function_call", "name": "search_web", "call_id": "a", "status": "completed"},
        {"type": "function_call_output", "call_id": "a", "status": "completed", "output": [{"type": "input_text", "text": "risultati"}]}]});
    let v = view(after_search.clone())?;
    ensure(v["finished"] == json!(false) && v["reason"] == json!("dopo search_web") && v["pending"] == json!([]), "after search")?;
    let v = view(json!({"role": "assistant", "content": "", "done": true, "output": [{"type": "function_call", "name": "write_file", "call_id": "b", "status": "in_progress"}]}))?;
    ensure(v["finished"] == json!(false) && v["pending"] == json!(["write_file"]), "pending")?;
    let mut both = after_search;
    both["content"] = json!("Il casco bianco è quello di Daft Punk.");
    ensure(view(both)?["finished"] == json!(true), "both")?;
    ensure(view(json!({"role": "assistant", "content": "<details><summary>Thought</summary>solo pensiero</details>", "done": true}))?["reason"] == json!("pensiero"), "details")?;
    let same = json!({"content": "stesso", "done": true, "output": [{"type": "function_call", "name": "search_web", "call_id": "a", "status": "completed"}]});
    let mut changed = same.clone();
    changed["output"] = json!([{"type": "function_call", "name": "search_web", "call_id": "a", "status": "in_progress"}]);
    ensure(snapshot(&same).ok() != snapshot(&changed).ok(), "snapshot")?;
    let body = json!({"id": "asst", "model": "qwen3.5:9b", "user_message": {"id": "user-1", "role": "user", "content": "ciao"}, "session_id": "sess"});
    let follow = continuation_body(&body, "chat-1", "asst");
    ensure(follow["chat_id"] == json!("chat-1") && follow["assistant_message_id"] == json!("asst") && follow["id"] == json!("asst"), "follow ids")?;
    ensure(follow["user_message"]["id"] == json!("user-1") && follow["session_id"] == json!("sess"), "follow body")?;
    ensure(stop_target("POST", "/api/tasks/chat/chat-1/stop").ok() == Some(Some(("chat", "chat-1".into()))), "stop chat")?;
    ensure(stop_target("POST", "/api/tasks/stop/task-9").ok() == Some(Some(("task", "task-9".into()))), "stop task")?;
    ensure(stop_target("GET", "/api/tasks/stop/task-9").ok() == Some(None), "stop get")?;

    let dir = scratch("check");
    let (host, _calls) = host_with(&dir, quiet_services(), Box::new(|_| ok(200, br#"{"status":true}"#)));
    ensure(health_payload(&host, true).0 == 200, "health 200")?;
    let (code, payload) = health_payload(&host, false);
    ensure(
        code == 503
            && payload
                == json!({"steps": host.step_ceiling, "upstream": false, "version": super::MODULE_VERSION, "revision": host.revision,
                          "diagnostics_storage_errors": host.diagnostics.errors(), "turns": [], "notice": ""}),
        "health 503",
    )?;
    let outcome = run(&host, async {
        let first = Task::new();
        let turn = Turn::new(json!({"cancelled": false, "chat_id": "chat-1", "pending_forward": false}), false);
        turn.add_provider_tasks(["task-9".to_string()]);
        turn.set_task(Some(first.clone()));
        host.active_set("asst", turn.clone());
        schedule(&host, &json!({"id": "asst", "model": "qwen3.5:9b"}), &Default::default(), "chat-1", "asst", &[json!("task-9")]);
        ensure(host.active_get("asst").is_some_and(|t| Arc::ptr_eq(&t, &turn)), "schedule keeps the running turn")?;
        ensure(cancel_turns(&host, "chat", "chat-1") == vec!["asst".to_string()], "cancel by chat")?;
        ensure(first.cancel_requested(), "first cancelled")?;
        host.active_clear();
        let second = Task::new();
        let other = Turn::new(json!({"cancelled": false, "chat_id": "chat-2", "pending_forward": false}), false);
        other.add_provider_tasks(["task-9".to_string()]);
        other.set_task(Some(second.clone()));
        host.active_set("asst-2", other);
        ensure(cancel_turns(&host, "task", "task-9") == vec!["asst-2".to_string()], "cancel by task")?;
        ensure(second.cancel_requested(), "second cancelled")?;
        host.active_clear();

        let calls = Arc::new(AtomicUsize::new(0));
        let started = Arc::new(super::state::Event::new());
        let release = Arc::new(super::state::Event::new());
        let raw = super::view::dumps(&json!({"id": "same", "chat_id": "c", "model": "qwen3.5:9b"}));
        let sender = || {
            let (calls, started, release) = (calls.clone(), started.clone(), release.clone());
            move || async move {
                calls.fetch_add(1, Ordering::SeqCst);
                started.set();
                release.wait().await;
                ok(200, br#"{"task_ids":["t"],"chat_id":"c"}"#)
            }
        };
        let (h1, h2) = (host.clone(), host.clone());
        let (r1, r2) = (raw.clone(), raw.clone());
        let s1 = sender();
        let first_call = tokio::task::spawn_local(async move { single_forward(&h1, &r1, s1, None, false, None).await });
        started.wait().await;
        let s2 = sender();
        let second_call = tokio::task::spawn_local(async move { single_forward(&h2, &r2, s2, None, false, None).await });
        tokio::task::yield_now().await;
        ensure(calls.load(Ordering::SeqCst) == 1, "one send")?;
        release.set();
        let (first_result, first_owned) = first_call.await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
        let (second_result, second_owned) = second_call.await.map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
        ensure(calls.load(Ordering::SeqCst) == 1 && first_owned && !second_owned, "single forward")?;
        ensure(first_result.status == 200 && second_result.status == 200, "same result")?;
        host.active_clear();
        Ok::<(), String>(())
    });
    let _ = std::fs::remove_dir_all(&dir);
    outcome
}
