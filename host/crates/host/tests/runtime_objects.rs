//! The native Env's object table must not grow with every job (S4 leak check, 2026-10-26).
//!
//! Every turn, task, trace, job, workspace, writer, closure and dict the developer runtime holds is
//! a reference into one table. Python frees those objects when the turn ends; the table kept them
//! for the life of the process, ≈ 0.5 MiB of footprint per developer job in `earendel-host`
//! (`tests/rust_port/app/leak_check.py`, docs/research/rust-s4-memory.md). Once no runtime
//! coroutine runs and no turn is active, nothing can hold a reference: the table drops back to
//! its fixed entries. While a turn is active, its objects stay.

use earendel_host::developer_runtime::Env;
use earendel_host::developer_sessions::{native::NativeResources, ProjectSessions};
use earendel_host::resident_model::io;
use earendel_host::task_loop::state::{Task, Turn};
use earendel_host::task_loop::{runtime_env::NativeEnv, testing};
use serde_json::{json, Map};
use std::time::{Duration, Instant};

fn env() -> (NativeEnv, std::sync::Arc<earendel_host::task_loop::Host>, tokio::runtime::Runtime) {
    std::env::set_var("EARENDEL_TEST_ISOLATION", "1");
    let base = std::env::temp_dir().join(format!("earendel-objects-{}", io::uuid4_hex()));
    std::fs::create_dir_all(&base).unwrap();
    let (host, _calls) = testing::host_with(&base, testing::quiet_services(), Box::new(|_| testing::ok(200, b"{}")));
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].into_iter().find(|p| std::path::Path::new(p).exists()).unwrap();
    let config = || earendel_sandbox::HostConfig { python: python.into(), support_dir: None };
    let runner = base.join("earendel-migrate");
    let sessions: &'static ProjectSessions = Box::leak(Box::new(ProjectSessions::new(&base.join("projects"), &base.join("access"), config(), runner.clone())));
    let resources: &'static NativeResources = Box::leak(Box::new(NativeResources::new(config(), runner)));
    (NativeEnv::new(host.clone(), runtime.handle().clone(), sessions, resources, config(), None), host, runtime)
}

/// One `create_task` coroutine that makes a few objects, as a turn does; waits until it ended.
fn coroutine(env: &NativeEnv) {
    let task = Task::new();
    let inner = env.clone();
    env.spawn(task.clone(), move |_rt| {
        inner.new_dict()?;
        inner.closure("notify", Map::new(), true)?;
        inner.turn_ref(&Turn::new(json!({"chat_id": "c"}), true));
        Ok(())
    });
    let deadline = Instant::now() + Duration::from_secs(10);
    while !task.done() && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(task.done(), "the coroutine did not end");
}

fn settled(env: &NativeEnv, expected: usize) -> usize {
    let deadline = Instant::now() + Duration::from_secs(5);
    while env.object_count() != expected && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(5));
    }
    env.object_count()
}

#[test]
fn finished_turns_leave_no_objects_behind() {
    let (env, _host, _runtime) = env();
    let fixed = env.object_count();
    for _ in 0..20 {
        coroutine(&env);
    }
    assert_eq!(settled(&env, fixed), fixed, "objects of finished coroutines are still in the table");
}

#[test]
fn an_active_turn_keeps_its_objects() {
    let (env, host, _runtime) = env();
    let fixed = env.object_count();
    let turn = Turn::new(json!({"chat_id": "c"}), true);
    host.active_set("m-1", turn.clone());
    let reference = env.turn_ref(&turn);
    coroutine(&env);
    assert!(settled(&env, fixed) > fixed, "a sweep while a turn is active dropped its objects");
    assert_eq!(env.turn_ref(&turn), reference, "the active turn keeps its reference");
    host.active_pop("m-1");
    coroutine(&env);
    assert_eq!(settled(&env, fixed), fixed);
}

#[test]
fn named_fields_match_dynamic_lookups_and_required_items_keep_their_errors() {
    let (env, host, _runtime) = env();
    let turn = Turn::new(json!({"chat_id": "c", "è": false}), true);
    let turn_ref = env.turn_ref(&turn);
    host.active_set("a", turn);
    let active = env.attr(&env.loop_ref(), "ACTIVE", None, true).unwrap();
    let dict = env.new_dict().unwrap();
    env.set_item(&dict, "è", json!({"answer": 1})).unwrap();
    env.set_item(&dict, "123", json!(true)).unwrap();

    for object in [&turn_ref, &active, &dict, &env.loop_ref(), &json!(null)] {
        for key in ["é", "è", "chat_id", "task", "stopped_event", "a", "", "missing"] {
            for refs in [false, true] {
                assert_eq!(env.get_named(object, key, refs), env.get(object, &json!(key), refs));
            }
        }
    }
    assert_eq!(env.get(&dict, &json!(123), true).unwrap(), json!(true));
    assert_eq!(env.get_named(&dict, "absent", false).unwrap(), json!(null));
    assert!(env.item(&dict, "absent", false).unwrap_err().is("KeyError"));
    assert!(env.item(&env.loop_ref(), "absent", false).unwrap_err().message().contains("__getitem__"));
    std::fs::remove_dir_all(&host.diagnostics.build.here).unwrap();
}
