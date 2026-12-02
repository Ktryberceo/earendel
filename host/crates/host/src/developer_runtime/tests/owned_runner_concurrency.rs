use super::*;
use std::path::Path;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::thread;
use std::time::Duration;

#[derive(Debug, PartialEq)]
enum Stage { Waiting, Running(String) }

struct RunnerEnv {
    chat: ChatFollowupEnv,
    reached: Sender<Stage>,
    resume: Receiver<()>,
}

// All ordinary turn operations use the existing test host. Only workspace admission, chat
// notification, the job callback and its release point need behavior specific to this test.
macro_rules! use_chat {
    ($(fn $name:ident(&self $(, $arg:ident: $ty:ty)*) -> $ret:ty;)+) => {
        $(fn $name(&self $(, $arg: $ty)*) -> $ret { self.chat.$name($($arg),*) })+
    };
}

impl Env for RunnerEnv {
    fn global(&self, name: &str) -> Global {
        if matches!(name, "event" | "finish_lifecycle") {
            Global { value: s(name), native: false }
        } else {
            self.chat.global(name)
        }
    }

    fn call(&self, target: &Value, method: Option<&str>, args: Vec<Value>, kwargs: Map<String, Value>, mode: Mode, timeout: Option<f64>) -> R<Value> {
        match (target.as_str(), method) {
            (Some("event" | "finish_lifecycle"), None) => Ok(Value::Null),
            (Some("fixture-class"), None) => Ok(obj_ref(args[2].as_str().expect("selected job model"))),
            (_, Some("admission")) => Ok(json!({"ok":true,"prerequisites":{"tools":{}}})),
            (_, Some("__contains__")) if ChatFollowupEnv::is_turn(target) => {
                Ok(json!(self.chat.turn.borrow().contains_key(args[0].as_str().unwrap())))
            }
            _ => self.chat.call(target, method, args, kwargs, mode, timeout),
        }
    }

    fn call_keep(&self, job: &Value, method: Option<&str>, _: Option<f64>) -> R<(Value, Value)> {
        assert_eq!(method, Some("run"));
        self.reached.send(Stage::Running(job["id"].as_str().unwrap().to_owned())).unwrap();
        self.resume.recv_timeout(Duration::from_secs(30)).expect("runner release");
        // Exercise the real cleanup and release after the controlled job callback.
        Err(RtErr::Expired(4321))
    }

    fn sleep(&self, _: &Value) -> R<()> {
        self.reached.send(Stage::Waiting).unwrap();
        self.resume.recv_timeout(Duration::from_secs(30)).expect("wake queued runner");
        Ok(())
    }

    fn new_dict(&self) -> R<Value> { Ok(obj_ref("cell")) }
    fn closure(&self, name: &str, _: Map<String, Value>, _: bool) -> R<Value> { Ok(obj_ref(name)) }

    use_chat! {
        fn call_refs(&self, target: &Value, method: &str, args: Vec<Value>) -> R<Value>;
        fn get(&self, obj: &Value, key: &Value, refs: bool) -> R<Value>;
        fn item(&self, obj: &Value, key: &str, refs: bool) -> R<Value>;
        fn set_item(&self, obj: &Value, key: &str, value: Value) -> R<()>;
        fn update(&self, obj: &Value, fields: Map<String, Value>) -> R<()>;
        fn pop(&self, obj: &Value, key: &str) -> R<Value>;
        fn values(&self, obj: &Value) -> R<Vec<Value>>;
        fn attr(&self, obj: &Value, name: &str, default: Option<Value>, refs: bool) -> R<Value>;
        fn set_attr(&self, obj: &Value, name: &str, value: Value) -> R<()>;
        fn has_attr(&self, obj: &Value, name: &str) -> R<bool>;
        fn callable(&self, obj: &Value) -> R<bool>;
        fn str(&self, v: &Value) -> R<String>;
        fn same(&self, a: &Value, b: &Value) -> bool;
        fn current_task(&self) -> Value;
        fn create_task(&self, target: &Value, args: Vec<Value>, kwargs: Map<String, Value>) -> R<Value>;
        fn on_done_finish_owned(&self, task: &Value, args: Vec<Value>) -> R<()>;
        fn wait_task(&self, task: &Value, timeout: f64) -> R<()>;
        fn acquire(&self, lock: &Value) -> R<()>;
        fn release(&self, lock: &Value) -> R<()>;
        fn environ(&self, key: &str) -> R<Option<String>>;
        fn home(&self) -> R<String>;
        fn routes(&self) -> R<di::Routes>;
        fn engine(&self) -> R<Value>;
        fn heavy_model(&self) -> R<Value>;
        fn heavy_inventory(&self) -> R<Value>;
        fn job_class(&self, choice: &JobChoice) -> R<Value>;
        fn workspace(&self, root: &str) -> R<Value>;
        fn sessions_stop_project(&self, root: &str) -> R<()>;
        fn sessions_migration_binding(&self, project: &Value, data: &Value) -> R<Value>;
        fn sessions_project(&self, user: &Value, slug: &Value) -> R<Value>;
        fn rea_runner(&self) -> R<Value>;
        fn rea_aggregate_mode(&self) -> R<Value>;
        fn exchange(&self, lp: &Value, method: &str, path: &str, headers: &Value, body: Option<Vec<u8>>, timeout: Option<f64>, scope: Option<f64>) -> R<(Value, Value)>;
    }
}

struct Worker {
    reached: Receiver<Stage>,
    release: Sender<()>,
    handle: thread::JoinHandle<()>,
}

impl Worker {
    fn start(key: &'static str, root: &Path, actor: &str) -> Self {
        let (send, reached) = channel();
        let (release, resume) = channel();
        let root = root.to_str().unwrap().to_owned();
        let actor = actor.to_owned();
        let handle = thread::spawn(move || {
            let fields = json!({"message_id":key,"chat_id":key,"deadline":crate::chat_agent::support::monotonic()+120.0,
                "developer_contract":{"runtime":"generic","request":"fixture"},
                "developer_job_model":actor,"developer_job_class":"fixture-class","developer_project_root":root});
            let env = RunnerEnv {
                chat: ChatFollowupEnv { turn: RefCell::new(fields.as_object().unwrap().clone()), ..Default::default() },
                reached: send, resume,
            };
            let result = Rt::new(&env).run_owned(&Value::Null, &json!({"model":"qwen3.6:35b-coding"}), &obj_ref("turn"), &json!(root), &json!("record.json"), &json!({}));
            assert_eq!(result, Err(RtErr::Expired(4321)), "run callback must reach cleanup");
        });
        Self { reached, release, handle }
    }

    fn next(&self) -> Stage { self.reached.recv_timeout(Duration::from_secs(30)).expect("runner progress") }
    fn finish(self) {
        self.release.send(()).unwrap();
        self.handle.join().unwrap();
    }
}

#[test]
fn owned_runner_concurrency_obeys_actor_and_workspace() {
    // The real queue is process-wide. Other harness tests may add or remove legacy keys.
    // Use this same test executable in isolation, including during a parallel workspace test.
    const CHILD: &str = "EARENDEL_TEST_OWNED_RUNNER_CHILD";
    if std::env::var_os(CHILD).is_none() {
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", concat!(module_path!(), "::owned_runner_concurrency_obeys_actor_and_workspace").split_once("::").unwrap().1, "--nocapture"])
            .env(CHILD,"1").status().unwrap();
        assert!(status.success());
        return;
    }
    let temp = std::path::PathBuf::from(scratch("owned-concurrent"));
    let first_root = temp.join("project-a");
    let other_root = temp.join("project-b");
    let alias = temp.join("alias-a");
    for dir in [&first_root, &other_root] { std::fs::create_dir(dir).unwrap(); }
    std::os::unix::fs::symlink(&first_root, &alias).unwrap();

    let local = "qwen3.6:35b-coding";
    let cloud = "cloud/chatgpt/gpt-6.2-sol";
    let cloud_model = |root: &Path, allow_hold| {
        crate::cloud_projects::set_consent(root, true, 123).unwrap();
        let decision = crate::cloud_projects::decide(root, Some(cloud), local, 12, &|request| {
            assert_eq!(request, &json!({"model":cloud, "turns":12}));
            if allow_hold { Ok(json!({"id":"fixture-hold"})) } else { Err("fixture budget refused".into()) }
        });
        assert_eq!(decision.model, if allow_hold { cloud } else { local });
        decision.model
    };
    let cloud_a = cloud_model(&first_root, true);
    let cloud_b = cloud_model(&other_root, true);
    let refused_b = cloud_model(&other_root, false);
    for (a, b, root, waits) in [
        (local, refused_b.as_str(), &other_root, true),
        (cloud_a.as_str(), cloud_a.as_str(), &alias, true),
        (local, cloud_a.as_str(), &first_root, true),
        (local, cloud_b.as_str(), &other_root, false),
        (cloud_a.as_str(), local, &other_root, false),
        // Cloud reservation settlement is shared by the engine across jobs.
        (cloud_a.as_str(), cloud_b.as_str(), &other_root, true),
    ] {
        let first = Worker::start("first", &first_root, a);
        assert_eq!(first.next(), Stage::Running(a.into()));
        let second = Worker::start("second", root, b);
        let stage = second.next();
        let waited = stage == Stage::Waiting;
        if waited {
            first.finish();
            second.release.send(()).unwrap();
            assert_eq!(second.next(), Stage::Running(b.into()));
            second.finish();
        } else {
            assert_eq!(stage, Stage::Running(b.into()));
            second.finish();
            first.finish();
        }
        assert_eq!(waited, waits, "first={a}, second={b}, project={root:?}");
    }
    std::fs::remove_dir_all(temp).unwrap();
}
