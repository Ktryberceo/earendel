//! A message in the chat of a running job, and after its Stop (final2, 2026-11-25).

use super::completion::handle_completion;
use super::http::Exchanged;
use super::services::{DeveloperRuntime, Writer};
use super::state::{Host, LocalFuture, Task, TraceRef, Turn, TurnRef};
use super::testing::{host_with, ok, quiet_services, run, scratch};
use super::view::Headers;
use super::{monotonic, Res};
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};

/// A developer runtime whose job takes messages; `dispatch` records that the request went on.
#[derive(Default)]
struct Taking {
    corrections: Arc<Mutex<Vec<String>>>,
    dispatched: Arc<Mutex<Vec<String>>>,
}

impl DeveloperRuntime for Taking {
    fn pending_clarification<'a>(&'a self, _h: &'a Arc<Host>, _b: &'a Value, _hd: &'a Headers) -> LocalFuture<'a, Res<Option<Value>>> {
        Box::pin(async { Ok(None) })
    }
    fn dispatch<'a>(&'a self, h: &'a Arc<Host>, w: &'a Writer, b: &'a Value, _hd: &'a Headers, _t: &'a TraceRef) -> LocalFuture<'a, Res<bool>> {
        Box::pin(async move {
            // As `dispatch_inner`: a busy job of the same chat refuses the request.
            let chat = b["chat_id"].clone();
            if h.active_values().iter().any(|t| super::state::turn_busy(Some(t)) && t.truthy("developer_contract") && t.get("chat_id") == chat) {
                w.write(&super::http::reply_json(409, "{\"detail\": \"Una richiesta è già in corso.\"}")).await?;
                return Ok(true);
            }
            self.dispatched.lock().unwrap().push(b["id"].as_str().unwrap_or("").to_string());
            w.write(&super::http::reply_json(200, "{\"status\": true}")).await?;
            Ok(true)
        })
    }
    fn stop_owned<'a>(&'a self, _h: &'a Arc<Host>, _t: &'a TurnRef) -> LocalFuture<'a, Res<bool>> {
        Box::pin(async { Ok(false) })
    }
    fn correct(&self, _turn: &TurnRef, text: &str) -> bool {
        self.corrections.lock().unwrap().push(text.to_string());
        true
    }
}

/// The saved chat Open WebUI keeps: the person's new message and its empty answer.
fn chat_answer(call: &super::testing::Call) -> Res<Exchanged> {
    if call.method == "GET" && call.path == "/api/v1/chats/chat-a" {
        return ok(200, &super::view::dumps(&json!({"chat": {"history": {"currentId": "a2", "messages": {
            "u2": {"id": "u2", "role": "user", "content": "Le lancette rosse."},
            "a2": {"id": "a2", "parentId": "u2", "role": "assistant", "content": "", "done": false}}}}})));
    }
    ok(200, b"{}")
}

/// A job of chat-a that is running (its task not done).
fn running_job(host: &Arc<Host>) -> (TurnRef, Arc<Task>) {
    let job = Turn::new(json!({"message_id": "a1", "chat_id": "chat-a", "developer_contract": {"runtime": "python"},
                               "cancelled": false, "pending_forward": false, "started_at": monotonic()}), true);
    let task = Task::new();
    job.set_task(Some(task.clone()));
    host.active_set("a1", job.clone());
    (job, task)
}

fn follow_up(id: &str, chat: &str, text: &str) -> Vec<u8> {
    super::view::dumps(&json!({"id": id, "chat_id": chat, "model": "qwen3.6:35b-coding",
        "user_message": {"id": "u2", "parentId": "a1", "content": text}, "messages": [{"role": "user", "content": text}]}))
}

/// final2: a correction typed in the job's chat waited in the queue until the job ended. It now goes
/// to the running job, and the chat answers at once; another chat's request is not taken by it.
#[test]
fn a_message_in_the_chat_of_a_running_job_goes_to_that_job() {
    let dir = scratch("job-chat-correction");
    let runtime = Taking::default();
    let (corrections, dispatched) = (runtime.corrections.clone(), runtime.dispatched.clone());
    let mut services = quiet_services();
    services.runtime = Box::new(runtime);
    let (host, calls) = host_with(&dir, services, Box::new(chat_answer));
    let (_job, _task) = running_job(&host);
    let answer = run(&host, async {
        let writer = Writer::buffer();
        handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a2", "chat-a", "Le lancette rosse.")).await.unwrap();
        writer.written().await
    });
    let text = String::from_utf8_lossy(&answer).to_string();
    assert!(text.starts_with("HTTP/1.1 200") && text.contains("\"task_ids\": []"), "{text}");
    assert_eq!(*corrections.lock().unwrap(), vec!["Le lancette rosse.".to_string()]);
    assert!(dispatched.lock().unwrap().is_empty(), "not a new job");
    let saved = calls.lock().unwrap().iter().any(|c| c.method == "POST" && c.path == "/api/v1/chats/chat-a"
        && String::from_utf8_lossy(c.body.as_deref().unwrap_or_default()).contains("lo passo al lavoro in corso"));
    assert!(saved, "the chat says the message went to the job");

    // The job's own message again (a retry) and another chat are not messages to the job.
    run(&host, async {
        let writer = Writer::buffer();
        let _ = handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a3", "chat-b", "Un altro progetto.")).await;
    });
    assert_eq!(corrections.lock().unwrap().len(), 1, "another chat's request is not the job's");
    let _ = std::fs::remove_dir_all(&dir);
}

/// final2 (Stop at 5 s, 07:19): the Stop never reached the host, the job ran on, and the page held
/// the correction until the job ended (07:20:46, 64 s later). With a Stop that does reach the host,
/// the correction arrives while the stopped job is still ending (its final checks, its last message)
/// and was refused with «Il progetto sta lavorando». It now waits for that job to end, then goes on.
#[test]
fn a_correction_right_after_a_stop_waits_for_the_stopped_job_to_end() {
    let dir = scratch("job-chat-after-stop");
    let runtime = Taking::default();
    let corrections = runtime.corrections.clone();
    let mut services = quiet_services();
    services.runtime = Box::new(runtime);
    let (host, _calls) = host_with(&dir, services, Box::new(chat_answer));
    let (job, task) = running_job(&host);
    job.set("cancelled", json!(true));
    let (answer, waited) = run(&host, async {
        let ending = task.clone();
        tokio::task::spawn_local(async move {
            tokio::time::sleep(std::time::Duration::from_secs(5)).await;
            ending.finish(true);
        });
        let started = monotonic();
        let writer = Writer::buffer();
        let _ = handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a2", "chat-a", "Ora fai le lancette rosse.")).await;
        (writer.written().await, monotonic() - started)
    });
    let text = String::from_utf8_lossy(&answer).to_string();
    assert!(!text.contains("HTTP/1.1 409"), "refused while the stopped job ended ({waited:.1} s): {text}");
    assert!(waited >= 4.5, "it waited for the stopped job: {waited}");
    assert!(corrections.lock().unwrap().is_empty(), "a stopped job takes no message: the request goes on as a new one");
    let _ = std::fs::remove_dir_all(&dir);
}
