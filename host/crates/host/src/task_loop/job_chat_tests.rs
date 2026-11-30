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

    // Replaying the same correction must not enqueue the change a second time.
    run(&host, async {
        let writer = Writer::buffer();
        handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a2", "chat-a", "Le lancette rosse.")).await.unwrap();
        assert!(writer.written().await.starts_with(b"HTTP/1.1 200"));
    });
    assert_eq!(corrections.lock().unwrap().len(), 1, "the retried message changed the job once");

    // Another chat is not a message to this job.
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

/// The saved chat as Open WebUI keeps it when the page sent a message the server never saw: the
/// pair is not there. Every POST of the chat is kept and read back.
fn saved_chat(saved: Arc<Mutex<Value>>) -> impl Fn(&super::testing::Call) -> Res<Exchanged> + Send + Sync + 'static {
    move |call| {
        if call.path == "/api/v1/chats/chat-a" {
            if call.method == "POST" {
                let body: Value = serde_json::from_slice(call.body.as_deref().unwrap_or(b"{}")).unwrap();
                *saved.lock().unwrap() = body["chat"].clone();
                return ok(200, b"{}");
            }
            return ok(200, &super::view::dumps(&json!({"chat": saved.lock().unwrap().clone()})));
        }
        ok(200, b"true")
    }
}

/// The page does not save the person's message (Open WebUI's server does, and this one never reaches
/// it): the host saves the pair, fills the answer and tells the page.
#[test]
fn a_message_to_the_job_is_saved_with_its_answer_when_the_chat_lacks_it() {
    let dir = scratch("job-chat-saved-pair");
    let mut services = quiet_services();
    services.runtime = Box::new(Taking::default());
    let saved = Arc::new(Mutex::new(json!({"title": "Orologio", "models": ["qwen3.6:35b-coding"], "history": {"currentId": "a1", "messages": {
        "u1": {"id": "u1", "role": "user", "content": "Un orologio.", "childrenIds": ["a1"]},
        "a1": {"id": "a1", "parentId": "u1", "role": "assistant", "content": "Preparo il progetto locale.", "done": false, "childrenIds": []}}}})));
    let (host, calls) = host_with(&dir, services, Box::new(saved_chat(saved.clone())));
    let (_job, _task) = running_job(&host);
    run(&host, async {
        let writer = Writer::buffer();
        handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a2", "chat-a", "Le lancette rosse.")).await.unwrap();
        assert!(writer.written().await.starts_with(b"HTTP/1.1 200"));
    });
    let chat = saved.lock().unwrap().clone();
    let messages = &chat["history"]["messages"];
    assert_eq!(messages["u2"]["content"], json!("Le lancette rosse."), "{chat}");
    assert_eq!(messages["u2"]["parentId"], json!("a1"));
    assert!(messages["a1"]["childrenIds"].as_array().unwrap().contains(&json!("u2")));
    assert_eq!((messages["a2"]["parentId"].clone(), messages["a2"]["done"].clone()), (json!("u2"), json!(true)));
    assert!(messages["a2"]["content"].as_str().unwrap().contains("lo passo al lavoro in corso"));
    assert_eq!(chat["history"]["currentId"], json!("a2"));
    assert_eq!(messages["a1"]["content"], json!("Preparo il progetto locale."), "the job's own message is untouched");
    let event = calls.lock().unwrap().iter().any(|c| c.path == "/api/v1/chats/chat-a/messages/a2/event"
        && String::from_utf8_lossy(c.body.as_deref().unwrap_or_default()).contains("chat:completion"));
    assert!(event, "the page is told");
    let _ = std::fs::remove_dir_all(&dir);
}

/// Prova guidata 2026-11-27 (chat 05e35d28): a correction sent 4 s after a job request, while the
/// job was still being admitted. Admission reads the chat, sets up the project, then saves the
/// request's answer (the job's own message, where the delivery is written) with the whole chat; the
/// correction read and saved the whole chat in between. One write lost the other: the job's message
/// was gone, the delivery found nowhere to land, and the chat showed «Loading…» for good. The
/// correction now waits for the admission to finish its write, and both stay.
#[test]
fn a_correction_during_the_jobs_admission_keeps_the_jobs_message() {
    let dir = scratch("job-chat-during-admission");
    let mut services = quiet_services();
    services.runtime = Box::new(Taking::default());
    let saved = Arc::new(Mutex::new(json!({"title": "Allenamenti", "models": ["qwen3.6:35b-coding"], "history": {"currentId": "u1", "messages": {
        "u1": {"id": "u1", "role": "user", "content": "Uno strumento per gli allenamenti.", "childrenIds": []}}}})));
    let (host, _calls) = host_with(&dir, services, Box::new(saved_chat(saved.clone())));
    let (_job, _task) = running_job(&host);
    run(&host, async {
        // The admission: holds its lock, read the chat before the correction, saves its answer later.
        let guard = host.admission.clone().lock_owned().await;
        let snapshot = saved.lock().unwrap().clone();
        let admitted = saved.clone();
        tokio::task::spawn_local(async move {
            tokio::time::sleep(std::time::Duration::from_millis(800)).await;
            let mut chat = snapshot;
            chat["history"]["messages"]["u1"]["childrenIds"] = json!(["a1"]);
            chat["history"]["messages"]["a1"] = json!({"id": "a1", "parentId": "u1", "role": "assistant",
                "content": "Preparo il progetto locale.", "done": false, "childrenIds": []});
            chat["history"]["currentId"] = json!("a1");
            *admitted.lock().unwrap() = chat;
            drop(guard);
        });
        let writer = Writer::buffer();
        handle_completion(&host, &writer, "/api/chat/completions", &Headers::new(), follow_up("a2", "chat-a", "Accetta anche le miglia.")).await.unwrap();
        assert!(writer.written().await.starts_with(b"HTTP/1.1 200"));
    });
    let chat = saved.lock().unwrap().clone();
    let messages = &chat["history"]["messages"];
    assert_eq!(messages["a1"]["parentId"], json!("u1"), "the job's message stays: {chat}");
    assert_eq!(messages["u1"]["childrenIds"], json!(["a1"]));
    assert_eq!(messages["u2"]["parentId"], json!("a1"), "the correction follows it: {chat}");
    assert!(messages["a1"]["childrenIds"].as_array().unwrap().contains(&json!("u2")));
    assert!(messages["a2"]["content"].as_str().unwrap().contains("lo passo al lavoro in corso"));
    let _ = std::fs::remove_dir_all(&dir);
}

/// Prova guidata 2026-11-28 (chat 6aa8291b): a message sent by accident, then Stop before Arc's first
/// word (Light was being loaded back beside Medium): Open WebUI saved the answer empty, and the chat
/// showed an empty bubble. After a chat's Stop that matched no job, an empty answer at the chat's
/// end says it was stopped before Arc wrote anything; an answer with text, or with an error, stays.
#[test]
fn an_answer_stopped_before_its_first_word_says_so() {
    let dir = scratch("stopped-empty-answer");
    let mut services = quiet_services();
    services.runtime = Box::new(Taking::default());
    let chat = |content: &str, error: Value| json!({"title": "x", "models": ["m"], "history": {"currentId": "a2", "messages": {
        "u2": {"id": "u2", "role": "user", "content": "E' la mia vita.", "childrenIds": ["a2"]},
        "a2": {"id": "a2", "parentId": "u2", "role": "assistant", "content": content, "done": true, "error": error, "childrenIds": []}}}});
    for (content, error, filled) in [("", Value::Null, true), ("Ciao!", Value::Null, false), ("", json!({"content": "boom"}), false)] {
        let saved = Arc::new(Mutex::new(chat(content, error.clone())));
        let (host, _calls) = host_with(&dir, services_again(), Box::new(saved_chat(saved.clone())));
        run(&host, async { super::completion::fill_stopped_answer(&host, "chat-a", &Headers::new()).await.unwrap() });
        let after = saved.lock().unwrap()["history"]["messages"]["a2"]["content"].clone();
        if filled {
            assert_eq!(after, json!("Fermata prima della risposta: Arc non aveva ancora scritto niente."), "{after}");
        } else {
            assert_eq!(after, json!(content), "left as it was");
        }
    }
    let _ = services;
    let _ = std::fs::remove_dir_all(&dir);
}

fn services_again() -> super::services::Services {
    let mut services = quiet_services();
    services.runtime = Box::new(Taking::default());
    services
}

/// The same bound project can be continued after every interrupted ending, including when
/// WebUI lost both history entries. The authenticated repair is exercised against a saved chat.
fn interrupted_ending(state: &str, reason: &str, missing: bool, expected: &str) {
    use super::recall::recover_project;
    use crate::developer_runtime::{ancestor_project, py};
    let account = scratch("interrupted-project").canonicalize().unwrap();
    let records = account.join(".earendel-jobs");
    let root = account.join("progetto-test");
    std::fs::create_dir_all(&records).unwrap();
    std::fs::create_dir_all(&root).unwrap();
    std::fs::write(root.join("main.js"), "let x = 1").unwrap();
    let sha = |s: &str| pycompat::text::sha256_hex(s.as_bytes());
    let receipt = json!({"chat_id":"chat-a","assistant_message_id":"reply","user_message_id":"user",
        "user_parent_id":null,"user_message_sha256":sha("make a program"),"workspace_slug":"progetto-test",
        "state":state,"reason":reason,"last_live_sha256":sha("Working")});
    let record = records.join(format!("{}.json", sha("reply")));
    std::fs::write(&record, receipt.to_string()).unwrap();
    if state != "running" || !missing {
        std::fs::write(records.join(format!("chat-{}.ref", sha("chat-a"))), b"\"reply\"").unwrap();
    } // The restarted host can also reopen an older job that predates the pointer.
    let user = json!({"id":"user","role":"user","content":"make a program","parentId":null,"childrenIds":["reply"]});
    let saved = Arc::new(Mutex::new(if missing {
        json!({"history":{"currentId":null,"messages":{}}})
    } else {
        json!({"history":{"currentId":"reply","messages":{"user":user,"reply":{
            "id":"reply","parentId":"user","role":"assistant","childrenIds":[],"content":"Working","done":true}}}})
    }));
    let history = saved.clone();
    let (host, _) = host_with(
        &account,
        quiet_services(),
        Box::new(move |c| {
            let mut chat = history.lock().unwrap();
            if c.method == "GET" {
                return ok(200, &serde_json::to_vec(&json!({"id":"chat-a","chat":*chat})).unwrap());
            }
            if c.path.ends_with("/restore-project-reply") {
                let form: Value = serde_json::from_slice(c.body.as_ref().unwrap()).unwrap();
                assert_eq!(form["user_message_sha256"], sha("make a program"));
                assert_eq!(form["closing_project"], true);
                assert_eq!(form["reopening"], true);
                assert_eq!(form["reply"]["parentId"], "user");
                chat["history"]["messages"]["user"] = user.clone();
                chat["history"]["messages"]["reply"] = form["reply"].clone();
                chat["history"]["currentId"] = json!("reply");
            }
            ok(200, b"true")
        }),
    );
    run(&host, async {
        let snapshot = saved.lock().unwrap().clone();
        host.active_set("reply", Turn::new(json!({"chat_id":"chat-a"}), false));
        assert!(!recover_project(&host, &account, "chat-a", &Headers::new(), &snapshot).await.unwrap());
        assert_eq!(serde_json::from_slice::<Value>(&std::fs::read(&record).unwrap()).unwrap()["state"], state);
        host.active_pop("reply");
        assert!(recover_project(&host, &account, "chat-a", &Headers::new(), &snapshot).await.unwrap());
        let snapshot = saved.lock().unwrap().clone();
        assert!(!recover_project(&host, &account, "chat-a", &Headers::new(), &snapshot).await.unwrap());
    });
    let chat = saved.lock().unwrap();
    let messages = &chat["history"]["messages"];
    assert_eq!(messages.as_object().unwrap().len(), 2);
    assert_eq!(chat["history"]["currentId"], "reply");
    assert_eq!(messages["reply"]["done"], true);
    let text = messages["reply"]["content"].as_str().unwrap();
    assert!(text.contains(expected) && text.contains("main.js"), "{text}");
    assert_ne!(serde_json::from_slice::<Value>(&std::fs::read(record).unwrap()).unwrap()["state"], "running");
    let found = ancestor_project(
        &py::path_value(&records.to_string_lossy()),
        &json!("chat-a"),
        messages,
        &json!({"id":"next","parentId":"reply"}),
        &host.routes(),
        &|_| Ok(Value::Null),
    )
    .unwrap();
    assert_eq!(found["workspace_slug"], "progetto-test");
    assert_eq!(std::fs::read(root.join("main.js")).unwrap(), b"let x = 1");
    std::fs::remove_dir_all(account).unwrap();
}

#[test]
fn interrupted_job_error() {
    interrupted_ending("failed", "developer_failed", true, "errore");
}
#[test]
fn interrupted_stop() {
    interrupted_ending("cancelled", "", true, "fermato");
}
#[test]
fn interrupted_app_quit() {
    interrupted_ending("running", "", false, "interrotto");
}
#[test]
fn interrupted_engine_death() {
    for reason in ["local_model_unreachable", "engine_silent", "[Errno 61] Connect call failed ('127.0.0.1', 1)"] {
        interrupted_ending("failed", reason, true, "modello");
    }
}
#[test]
fn interrupted_host_restart() {
    interrupted_ending("running", "", true, "interrotto");
}
