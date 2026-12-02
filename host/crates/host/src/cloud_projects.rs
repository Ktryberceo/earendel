//! Project work on cloud models (design docs/design/cloud-tools.md §4, cloud-models.md §5 rule 3).
//!
//! A developer job can send the project's files through tool results. The chat can authorize
//! one cloud job in its composer using [`turn`]. The host checks and consumes that permission
//! before creating the job. A denied cloud reservation returns the engine's reason to the caller.
//!
//! The owner can also give persistent permission from the Projects window. Its host-owned
//! `<project>/.earendel/cloud.json` records the canonical folder: moving or copying the project
//! requires fresh consent. A one-job authorization does not change this file.
//!
//! The engine holds the job's estimated cost until the job ends. Individual model calls
//! reserve their own cost and produce their own egress records.

pub mod turn;

use crate::language::{tr, trf};
use serde_json::{json, Value};
use std::path::Path;
use std::sync::Mutex;

pub const FILE: &str = ".earendel/cloud.json";
pub const ROUTE: &str = "/earendel/cloud/projects";
/// Set by the host on a chat request whose chat uses a cloud model: that model's name. A client's
/// copy is discarded on arrival (`completion::route_entry`).
pub const JOB_KEY: &str = "earendel_cloud_job";

/// The consent for `project`, when it exists and names this very folder.
pub fn consent(project: &Path) -> Option<Value> {
    let text = std::fs::read_to_string(project.join(FILE)).ok()?;
    let v: Value = serde_json::from_str(&text).ok()?;
    let here = std::fs::canonicalize(project).ok()?;
    (v["format"] == 1 && v["cloud_consent"] == json!(true) && v["folder"].as_str() == Some(here.to_string_lossy().as_ref())).then_some(v)
}

/// Gives (`allow`) or withdraws consent for `project`: written whole, readable by this account only.
pub fn set_consent(project: &Path, allow: bool, now: u64) -> Result<Value, String> {
    let path = project.join(FILE);
    if !allow {
        return match std::fs::remove_file(&path) {
            Ok(()) => Ok(json!({"cloud_consent": false})),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(json!({"cloud_consent": false})),
            Err(e) => Err(e.to_string()),
        };
    }
    let here = std::fs::canonicalize(project).map_err(|e| e.to_string())?;
    let body = json!({"format": 1, "cloud_consent": true, "folder": here.to_string_lossy(), "granted_at": now});
    let dir = path.parent().ok_or("no folder")?;
    std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let temp = dir.join(format!(".cloud.{}.tmp", std::process::id()));
    {
        use std::io::Write;
        use std::os::unix::fs::OpenOptionsExt;
        let mut f = std::fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&temp).map_err(|e| e.to_string())?;
        f.write_all(format!("{body:#}\n").as_bytes()).map_err(|e| e.to_string())?;
    }
    std::fs::rename(&temp, &path).map_err(|e| {
        let _ = std::fs::remove_file(&temp);
        e.to_string()
    })?;
    Ok(body)
}

/// The model a job runs on, and what the delivery says about it.
#[derive(Debug, Clone, PartialEq)]
pub struct Decision {
    pub model: String,
    /// The engine's reservation ID. An empty value indicates that no hold was taken.
    pub hold: String,
    pub estimate_usd: f64,
    /// The decision or reservation details included in the delivery.
    pub note: String,
    /// Why the selected provider could not admit the job, before any project work.
    pub fallback_reason: Option<String>,
}

fn label_of(cloud: &str) -> &str {
    cloud.rsplit('/').next().unwrap_or(cloud)
}

/// The job's model for `project` when the chat uses `cloud` (a `cloud/…` name), otherwise `local`.
/// `hold` asks the engine to hold the job's estimate (`POST /earendel/cloud/job`): `Err` is the
/// engine's reason. Without consent the engine is not asked at all.
pub fn decide(project: &Path, cloud: Option<&str>, local: &str, turns: u64, hold: &dyn Fn(&Value) -> Result<Value, String>) -> Decision {
    let stay = |note: String, fallback_reason| Decision { model: local.to_string(), hold: String::new(), estimate_usd: 0.0, note, fallback_reason };
    let Some(cloud) = cloud.filter(|c| c.starts_with("cloud/")) else { return stay(String::new(), None) };
    let folder = std::fs::canonicalize(project).unwrap_or_else(|_| project.to_path_buf());
    let name = label_of(cloud);
    if consent(project).is_none() {
        return stay(trf!(
            "\n\n_Il progetto è rimasto sul Mac: per farlo lavorare a {} serve il tuo consenso per la cartella {} \
             (Progetti › il progetto › «Consenti il cloud»), perché i suoi file uscirebbero dal Mac. L'ha fatto Arc sul Mac._",
            name,
            folder.display()
        ), Some(tr("Manca il consenso cloud per questa cartella.").to_owned()));
    }
    reserve_cloud(&folder, cloud, turns, hold)
        .unwrap_or_else(|why| stay(trf!("\n\n_Il progetto è rimasto sul Mac: {}. L'ha fatto Arc sul Mac._", why), Some(why)))
}

/// A cloud decision for an already authorized folder. Preserve the engine's refusal as an error
/// for admission paths where the person explicitly requested this cloud model.
fn reserve_cloud(folder: &Path, cloud: &str, turns: u64, hold: &dyn Fn(&Value) -> Result<Value, String>) -> Result<Decision, String> {
    let v = hold(&json!({"model": cloud, "turns": turns}))?;
    let estimate = v["estimate_usd"].as_f64().unwrap_or(0.0);
    let cost = if v["plan"] == json!(true) { tr("con il tuo piano ChatGPT").to_string() } else { trf!("stima prenotata sul budget di oggi: ${:.2}", estimate) };
    Ok(Decision {
        model: cloud.to_string(),
        hold: v["id"].as_str().unwrap_or("").to_string(),
        estimate_usd: estimate,
        fallback_reason: None,
        note: trf!("\n\n_Questo progetto l'ha fatto {} nel cloud, con il tuo consenso per {}: i file letti sono usciti dal Mac ({})._", label_of(cloud), folder.display(), cost),
    })
}

// Declarations report active reservation IDs without treating cloud jobs as local inference.
static ACTIVE_HOLDS: Mutex<Vec<String>> = Mutex::new(Vec::new());

pub(crate) fn active_holds() -> Vec<String> {
    ACTIVE_HOLDS.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

/// Owned by a single native turn, from admission through cleanup (including queued turns).
pub struct CloudHold {
    id: String,
    release: fn(&str),
}

impl CloudHold {
    pub(crate) fn new(id: String) -> Option<Self> {
        Self::with_release(id, release_hold)
    }

    fn with_release(id: String, release: fn(&str)) -> Option<Self> {
        if id.is_empty() {
            return None;
        }
        ACTIVE_HOLDS.lock().unwrap_or_else(|e| e.into_inner()).push(id.clone());
        Some(Self { id, release })
    }
}

impl Drop for CloudHold {
    fn drop(&mut self) {
        ACTIVE_HOLDS.lock().unwrap_or_else(|e| e.into_inner()).retain(|id| id != &self.id);
        (self.release)(&self.id);
    }
}

/// The engine's hold for a job (`POST /earendel/cloud/job` with the admin token).
pub fn engine_hold(request: &Value) -> Result<Value, String> {
    let dir = crate::cloud_gate::support_dir();
    let port = crate::cloud_gate::engine_port_for_jobs().ok_or(tr("il motore dei modelli non risponde"))?;
    let token = crate::cloud_gate::admin_token_for_jobs(&dir).ok_or(tr("manca il permesso del motore dei modelli"))?;
    // Declare the reservation by ID for the whole turn, including time queued.
    // Older engines accept the owner and process identity.
    let mut request = request.clone();
    if let Some(owner) = crate::task_loop::runtime_env::engine_owner() {
        request["owner"] = json!(owner);
        request["host"] = json!(std::process::id().to_string());
        request["declare_hold"] = json!(true);
    }
    match crate::cloud_gate::engine_call(port, "POST", "/earendel/cloud/job", Some(&request), Some(&token)) {
        Some((200, v)) => Ok(v),
        Some((_, v)) => Err(v["reason"].as_str().unwrap_or(tr("il cloud ha rifiutato il lavoro")).to_string()),
        None => Err(tr("il motore dei modelli non risponde").into()),
    }
}

pub(super) fn release_hold(id: &str) {
    if id.is_empty() { return; }
    let dir = crate::cloud_gate::support_dir();
    if let (Some(port), Some(token)) = (crate::cloud_gate::engine_port_for_jobs(), crate::cloud_gate::admin_token_for_jobs(&dir)) {
        let _ = crate::cloud_gate::engine_call(port, "POST", "/earendel/cloud/job/release", Some(&json!({"id": id})), Some(&token));
    }
}

/// `GET /earendel/cloud/projects` (the owner's projects with their consent and folder) and
/// `POST /earendel/cloud/projects` `{project, allow}`, for the signed-in owner (`account`, the
/// Projects folder `<root>/<account>`). Only `progetto-…` folders that exist.
pub fn answer(root: &Path, account: &str, method: &str, body: &Value, now: u64) -> (u16, Value) {
    if !crate::cloud_gate::account_ok(account) {
        return (403, json!({}));
    }
    let owner = root.join(account);
    match method {
        "GET" => {
            let mut rows: Vec<Value> = std::fs::read_dir(&owner)
                .map(|rd| {
                    rd.flatten()
                        .filter_map(|e| e.file_name().into_string().ok())
                        .filter(|n| project_ok(n))
                        .map(|n| {
                            let dir = owner.join(&n);
                            let folder = std::fs::canonicalize(&dir).unwrap_or(dir.clone());
                            json!({"project": n, "folder": folder.to_string_lossy(), "cloud_consent": consent(&dir).is_some()})
                        })
                        .collect()
                })
                .unwrap_or_default();
            rows.sort_by(|a, b| a["project"].as_str().cmp(&b["project"].as_str()));
            (200, json!({"projects": rows}))
        }
        "POST" => {
            let (Some(project), Some(allow)) = (body["project"].as_str().filter(|p| project_ok(p)), body["allow"].as_bool()) else {
                return (400, json!({"reason": "invalid_request"}));
            };
            let dir = owner.join(project);
            if !dir.is_dir() || dir.is_symlink() {
                return (404, json!({"reason": "project_not_found"}));
            }
            match set_consent(&dir, allow, now) {
                Ok(v) => (200, json!({"project": project, "folder": v.get("folder").cloned().unwrap_or(json!(dir.to_string_lossy())), "cloud_consent": allow})),
                Err(e) => (500, json!({"reason": "not_saved", "detail": e})),
            }
        }
        _ => (404, json!({})),
    }
}

fn project_ok(id: &str) -> bool {
    id.len() == 21 && id.starts_with("progetto-") && id[9..].chars().all(|c| matches!(c, '0'..='9' | 'a'..='f'))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("earendel-cloud-projects-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::canonicalize(dir).unwrap()
    }

    const HAIKU: &str = "cloud/anthropic/claude-haiku-5-5";

    #[test]
    fn without_consent_the_job_stays_local_says_why_and_nothing_is_asked_of_the_engine() {
        let project = scratch("none");
        let asked = std::cell::Cell::new(false);
        let d = decide(&project, Some(HAIKU), "qwen3.6:35b-coding", 40, &|_| {
            asked.set(true);
            Ok(json!({"id": "x"}))
        });
        assert_eq!(d.model, "qwen3.6:35b-coding");
        assert!(!asked.get(), "no consent: the cloud is not even asked");
        assert_eq!(d.fallback_reason.as_deref(), Some("Manca il consenso cloud per questa cartella."));
        assert!(d.note.contains("rimasto sul Mac") && d.note.contains(&project.to_string_lossy().to_string()) && d.note.contains("Consenti il cloud"), "{}", d.note);
        assert_eq!(decide(&project, None, "qwen3.5:9b", 40, &|_| unreachable!()).note, "", "a local chat says nothing");
    }

    #[test]
    fn the_notes_follow_the_language_and_italian_is_unchanged() {
        let project = scratch("language");
        let notes = || {
            let none = decide(&project, Some(HAIKU), "qwen3.5:9b", 40, &|_| unreachable!()).note;
            set_consent(&project, true, 1_793_000_000).unwrap();
            let held = decide(&project, Some(HAIKU), "qwen3.5:9b", 40, &|_| Ok(json!({"id": "h", "estimate_usd": 0.096}))).note;
            let plan = decide(&project, Some(HAIKU), "qwen3.5:9b", 40, &|_| Ok(json!({"id": "h", "plan": true}))).note;
            let refused = decide(&project, Some(HAIKU), "qwen3.5:9b", 40, &|_| Err("x".into())).note;
            set_consent(&project, false, 0).unwrap();
            [none, held, plan, refused]
        };
        let shown = project.display();
        crate::language::FORCED.with(|f| f.set(Some(true)));
        let [none, held, plan, refused] = notes();
        crate::language::FORCED.with(|f| f.set(Some(false)));
        let italian = notes();
        crate::language::FORCED.with(|f| f.set(None));
        assert!(none.starts_with("\n\n_The project stayed on the Mac: for claude-haiku-5-5 to work on it") && none.contains("“Allow the cloud”"), "{none}");
        assert_eq!(held, format!("\n\n_claude-haiku-5-5 did this project in the cloud, with your consent for {shown}: the files it read left the Mac (estimate reserved on today's budget: $0.10)._"));
        assert!(plan.ends_with("(with your ChatGPT plan)._"), "{plan}");
        assert_eq!(refused, "\n\n_The project stayed on the Mac: x. Arc did it on the Mac._");
        assert_eq!(italian[0], format!("\n\n_Il progetto è rimasto sul Mac: per farlo lavorare a claude-haiku-5-5 serve il tuo consenso per la cartella {shown} (Progetti › il progetto › «Consenti il cloud»), perché i suoi file uscirebbero dal Mac. L'ha fatto Arc sul Mac._"));
        assert_eq!(italian[1], format!("\n\n_Questo progetto l'ha fatto claude-haiku-5-5 nel cloud, con il tuo consenso per {shown}: i file letti sono usciti dal Mac (stima prenotata sul budget di oggi: $0.10)._"));
        assert!(italian[2].ends_with("(con il tuo piano ChatGPT)._"), "{}", italian[2]);
        assert_eq!(italian[3], "\n\n_Il progetto è rimasto sul Mac: x. L'ha fatto Arc sul Mac._");
    }

    #[test]
    fn with_consent_the_job_runs_on_the_cloud_model_with_its_estimate_held() {
        let project = scratch("yes");
        set_consent(&project, true, 1_793_000_000).unwrap();
        let file = project.join(FILE);
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(&file).unwrap().permissions().mode() & 0o777, 0o600);
        let seen = std::cell::RefCell::new(Value::Null);
        let d = decide(&project, Some(HAIKU), "qwen3.6:35b-coding", 40, &|r| {
            *seen.borrow_mut() = r.clone();
            Ok(json!({"id": "hold-1", "estimate_usd": 0.096}))
        });
        assert_eq!(*seen.borrow(), json!({"model": HAIKU, "turns": 40}));
        assert_eq!((d.model.as_str(), d.hold.as_str()), (HAIKU, "hold-1"));
        assert_eq!(d.fallback_reason, None);
        assert!(d.note.contains("claude-haiku-5-5") && d.note.contains("$0.10") && d.note.contains("usciti dal Mac"), "{}", d.note);
        // The engine refuses (budget): local, with the engine's reason.
        let d = decide(&project, Some(HAIKU), "qwen3.6:35b-coding", 40, &|_| Err("la stima del lavoro ($3.80) supera il budget rimasto oggi ($2.00 di $2.00)".into()));
        assert_eq!(d.model, "qwen3.6:35b-coding");
        assert!(d.note.contains("supera il budget"), "{}", d.note);
        assert!(d.fallback_reason.as_deref().unwrap().contains("supera il budget"));
        // Withdrawn: local again.
        set_consent(&project, false, 0).unwrap();
        assert!(consent(&project).is_none() && !file.exists());
    }

    #[test]
    fn consent_belongs_to_its_folder_a_copied_project_asks_again() {
        let a = scratch("copy-a");
        set_consent(&a, true, 1).unwrap();
        let b = scratch("copy-b");
        std::fs::create_dir_all(b.join(".earendel")).unwrap();
        std::fs::copy(a.join(FILE), b.join(FILE)).unwrap();
        assert!(consent(&a).is_some());
        assert!(consent(&b).is_none(), "the file names another folder");
        std::fs::write(a.join(FILE), r#"{"format": 1, "cloud_consent": "yes", "folder": "x"}"#).unwrap();
        assert!(consent(&a).is_none(), "a damaged file is no consent");
    }

    #[test]
    fn the_owner_lists_and_sets_consent_only_for_their_own_existing_projects() {
        let root = scratch("routes");
        let account = "0123456789abcdef01234567";
        let project = "progetto-0123456789ab";
        std::fs::create_dir_all(root.join(account).join(project)).unwrap();
        std::fs::create_dir_all(root.join(account).join("not-a-project")).unwrap();
        let (code, list) = answer(&root, account, "GET", &json!({}), 0);
        assert_eq!(code, 200);
        assert_eq!(list["projects"].as_array().unwrap().len(), 1);
        assert_eq!(list["projects"][0]["cloud_consent"], false);
        assert!(list["projects"][0]["folder"].as_str().unwrap().ends_with(project), "the folder that would leave is shown");
        let (code, set) = answer(&root, account, "POST", &json!({"project": project, "allow": true}), 5);
        assert_eq!((code, set["cloud_consent"].clone()), (200, json!(true)));
        assert_eq!(answer(&root, account, "GET", &json!({}), 0).1["projects"][0]["cloud_consent"], true);
        assert_eq!(answer(&root, account, "POST", &json!({"project": "../x", "allow": true}), 5).0, 400);
        assert_eq!(answer(&root, account, "POST", &json!({"project": "progetto-ffffffffffff", "allow": true}), 5).0, 404);
        assert_eq!(answer(&root, "../other", "GET", &json!({}), 0).0, 403);
        assert_eq!(answer(&root, account, "POST", &json!({"project": project, "allow": false}), 5).1["cloud_consent"], false);
    }

    #[test]
    fn simultaneous_turns_release_only_their_own_budget_once() {
        use crate::task_loop::state::Turn;
        static RELEASED: Mutex<Vec<String>> = Mutex::new(Vec::new());
        let release = |id: &str| RELEASED.lock().unwrap().push(id.into());
        let a = Turn::new(json!({"root":"/same"}), true);
        let b = Turn::new(json!({"root":"/same"}), true);
        assert!(CloudHold::with_release(String::new(), release).is_none());
        assert!(a.attach_cloud_hold(CloudHold::with_release("hold-test-a".into(), release).unwrap()));
        assert!(b.attach_cloud_hold(CloudHold::with_release("hold-test-b".into(), release).unwrap()));
        a.release_cloud_hold();
        a.release_cloud_hold();
        assert!(!a.attach_cloud_hold(CloudHold::with_release("late".into(), release).unwrap()));
        drop(a);
        assert_eq!(*RELEASED.lock().unwrap(), ["hold-test-a", "late"]);
        assert!(active_holds().iter().any(|id| id == "hold-test-b"));
        drop(b);
        assert_eq!(*RELEASED.lock().unwrap(), ["hold-test-a", "late", "hold-test-b"]);
    }
}
