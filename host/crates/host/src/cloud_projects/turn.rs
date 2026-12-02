//! Single-use cloud authorization. Only the authenticated host resolves the project and user.
//! The table is process local: restarting the host invalidates pending grants.
use super::{Decision, Value};
use crate::{cloud_gate, language::pick};
use std::collections::HashMap;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};
use std::sync::{LazyLock, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Scope {
    New,
    Existing,
    Persistent,
}

#[derive(Clone, PartialEq, Eq)]
struct Project {
    folder: PathBuf,
    // If a confirmed directory is removed and replaced, ask again even at the same path.
    directory: Option<(u64, u64)>,
}

fn invalid_project() -> String {
    pick("La cartella del progetto non è disponibile.", "The project folder is unavailable.").into()
}

fn review_again() -> String {
    pick(
        "Ricontrolla il progetto e il modello nel composer prima di inviare.",
        "Review the project and model in the composer before sending.",
    )
    .into()
}

fn grant_required() -> String {
    pick(
        "Conferma l’invio di questo lavoro al modello cloud dalla chat.",
        "Confirm sending this job to the cloud model in the chat.",
    )
    .into()
}

// Resolve the existing prefix without creating the owner or project directories for a preview.
fn canonical_destination(path: &Path) -> Result<PathBuf, String> {
    match fs::canonicalize(path) {
        Ok(real) => Ok(real),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound && fs::symlink_metadata(path).is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound) => {
            let parent = path.parent().ok_or_else(invalid_project)?;
            Ok(canonical_destination(parent)?.join(path.file_name().ok_or_else(invalid_project)?))
        }
        Err(_) => Err(invalid_project()),
    }
}

impl Project {
    fn read(path: &Path) -> Result<Self, String> {
        let owner = path.parent().ok_or_else(invalid_project)?;
        if !path.is_absolute()
            || path.components().any(|c| c == Component::ParentDir)
            || owner.is_symlink()
            || !path
                .file_name()
                .and_then(|s| s.to_str())
                .is_some_and(|s| crate::developer_runtime::py::slug_ok(&Value::from(s)))
        {
            return Err(invalid_project());
        }
        let directory = match fs::symlink_metadata(path) {
            Ok(meta) if meta.is_dir() => Some((meta.dev(), meta.ino())),
            Ok(_) => return Err(invalid_project()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
            Err(_) => return Err(invalid_project()),
        };
        let folder = canonical_destination(owner)?.join(path.file_name().ok_or_else(invalid_project)?);
        Ok(Self { folder, directory })
    }

    fn scope(&self, has_inputs: bool) -> Scope {
        if self.directory.is_some() || has_inputs {
            Scope::Existing
        } else {
            Scope::New
        }
    }

    fn check_owner(&self, account: &str, message: &str, model: &str) -> Result<(), String> {
        let owner = self.folder.parent().and_then(Path::file_name).and_then(|s| s.to_str());
        if owner == Some(account) && cloud_gate::account_ok(account) && cloud_gate::chat_id_ok(message) && model_ok(model) {
            Ok(())
        } else {
            Err(review_again())
        }
    }
}

pub fn scope(project: &Path) -> Result<Scope, String> {
    Ok(Project::read(project)?.scope(false))
}

pub fn model_ok(model: &str) -> bool {
    if let Some(id) = model.strip_prefix("cloud/custom/") {
        // The custom OpenAI-compatible endpoint uses the same model-ID grammar as OpenAI.
        cloud_gate::cloud_name_ok(&format!("cloud/openai/{id}"))
    } else {
        cloud_gate::cloud_name_ok(model)
    }
}

/// Classify inputs without reading their content or fetching them. The real completion body
/// is checked again on arrival; the preview's hints cannot remove any of these inputs.
pub fn has_inputs(body: &Value) -> bool {
    fn present(value: &Value) -> bool {
        match value {
            Value::Null => false,
            Value::Array(a) => !a.is_empty(),
            Value::Object(o) => !o.is_empty(),
            Value::String(s) => !s.is_empty(),
            _ => true,
        }
    }
    fn in_message(message: &Value) -> bool {
        if ["files", "file_ids", "images", "attachments"].iter().any(|k| present(&message[k])) {
            return true;
        }
        let is_user = message["role"].as_str().is_none_or(|role| role == "user");
        let has_reference = |s: &str| is_user && s.contains('@') && !crate::at_references::tokens(s).is_empty();
        match &message["content"] {
            Value::String(text) => has_reference(text),
            Value::Array(parts) => parts.iter().any(|p| match p["type"].as_str() {
                Some("text" | "input_text" | "output_text") => p["text"].as_str().is_some_and(has_reference),
                _ => true,
            }),
            _ => false,
        }
    }
    if in_message(body)
        || in_message(&body["user_message"])
        || in_message(&body["metadata"])
        || body["messages"].as_array().is_some_and(|messages| messages.iter().any(in_message))
        || present(&body[crate::chat_agent::PREVIEW_KEY])
        || present(&body[crate::chat_agent::TEXT_KEY])
        || present(&body[crate::at_references::KEY]["paths"])
        || present(&body[crate::at_references::KEY]["missing"])
    {
        return true;
    }
    let current = body["user_message"]
        .get("content")
        .or_else(|| body["messages"].as_array()?.iter().rev().find(|m| m["role"] == "user")?.get("content"));
    current.is_some_and(earendel_core::developer_intent::migration_requested)
}

struct Grant {
    account: String,
    message: String,
    project: Project,
    model: String,
    approved: Scope,
    has_inputs: bool,
    text_hash: String,
    expires: Instant,
    spent: bool,
}

impl Grant {
    fn available(&self, account: &str, message: &str, model: &str) -> bool {
        !self.spent && self.expires > Instant::now() && self.account == account && self.message == message && self.model == model
    }

    fn covers(&self, project: &Project, inputs: bool, text: &str) -> bool {
        self.project == *project && self.has_inputs == inputs && self.text_hash == pycompat::text::sha256_hex(text.as_bytes())
            && match self.approved {
                Scope::Persistent => super::consent(&project.folder).is_some(),
                scope => project.scope(inputs) == scope,
            }
    }
}

const TTL: Duration = Duration::from_secs(5 * 60);
static GRANTS: LazyLock<Mutex<HashMap<String, Grant>>> = LazyLock::new(|| Mutex::new(HashMap::new()));

/// `approved` must come from the corresponding UI action: Send for a new empty workspace,
/// explicit confirmation for an existing directory or a request carrying input files.
pub fn issue(account: &str, message: &str, project: &Path, model: &str, approved: Scope, has_inputs: bool, text: &str) -> Result<String, String> {
    let project = Project::read(project)?;
    project.check_owner(account, message, model)?;
    let allowed = match approved {
        Scope::Persistent => super::consent(&project.folder).is_some(),
        action => project.scope(has_inputs) == action,
    };
    if !allowed {
        return Err(review_again());
    }
    let now = Instant::now();
    let mut grants = GRANTS.lock().unwrap_or_else(|e| e.into_inner());
    grants.retain(|_, g| g.expires > now);
    if grants.values().any(|g| g.account == account && g.message == message && g.spent) {
        return Err(review_again());
    }
    // A changed choice for this message invalidates its former pending permission.
    grants.retain(|_, g| g.account != account || g.message != message);
    let token = crate::connectors::oauth::random_token(32);
    grants.insert(
        token.clone(),
        Grant {
            account: account.into(),
            message: message.into(),
            project,
            model: model.into(),
            approved,
            has_inputs,
            text_hash: pycompat::text::sha256_hex(text.as_bytes()),
            expires: now + TTL,
            spent: false,
        },
    );
    Ok(token)
}

/// Resolves the previously approved destination for the trusted host binding. This is a read;
/// `admit` must still check the actual project and consume the grant before creating a job.
pub fn target(account: &str, message: &str, model: &str, token: &str, text: &str) -> Result<PathBuf, String> {
    let grants = GRANTS.lock().unwrap_or_else(|e| e.into_inner());
    let g = grants.get(token).ok_or_else(grant_required)?;
    if !g.available(account, message, model) || g.text_hash != pycompat::text::sha256_hex(text.as_bytes()) {
        return Err(review_again());
    }
    Ok(g.project.folder.clone())
}

/// A routing hint only. Admission still consumes the grant and reserves the actual actor.
pub fn routing_target(account: &str, message: &str, model: &str, token: &str, text: &str, inputs: bool) -> Option<PathBuf> {
    let grants = GRANTS.lock().unwrap_or_else(|e| e.into_inner());
    let g = grants.get(token).filter(|g| g.available(account, message, model))?;
    let project = Project::read(&g.project.folder).ok()?;
    g.covers(&project, inputs, text).then_some(project.folder)
}

pub fn cancel(account: &str, token: &str) -> bool {
    let mut grants = GRANTS.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(g) = grants.get_mut(token).filter(|g| g.account == account && !g.spent && g.expires > Instant::now()) {
        g.spent = true;
        return true;
    }
    false
}

/// Recheck at admission, before preparing a workspace. A failed reservation consumes the
/// permission and returns the engine's reason. The caller must not launch a local substitute.
#[allow(clippy::too_many_arguments)]
pub fn admit(
    account: &str,
    message: &str,
    path: &Path,
    model: &str,
    token: Option<&str>,
    has_inputs: bool,
    text: &str,
    turns: u64,
    hold: &dyn Fn(&Value) -> Result<Value, String>,
) -> Result<Decision, String> {
    let project = Project::read(path)?;
    project.check_owner(account, message, model)?;
    let persistent = if let Some(token) = token {
        let mut grants = GRANTS.lock().unwrap_or_else(|e| e.into_inner());
        let g = grants.get_mut(token).ok_or_else(grant_required)?;
        if !g.available(account, message, model) || g.project.folder != project.folder {
            return Err(review_again());
        }
        // Once the bound turn reaches admission, neither a changed folder nor a denied
        // engine reservation can turn a retry into an unreviewed job.
        g.spent = true;
        if !g.covers(&project, has_inputs, text) {
            return Err(review_again());
        }
        g.approved == Scope::Persistent
    } else {
        if super::consent(&project.folder).is_none() {
            return Err(grant_required());
        }
        true
    };
    reserve_checked(&project, path, model, persistent, turns, hold, &super::release_hold)
}

fn reserve_checked(
    project: &Project,
    path: &Path,
    model: &str,
    persistent: bool,
    turns: u64,
    hold: &dyn Fn(&Value) -> Result<Value, String>,
    release: &dyn Fn(&str),
) -> Result<Decision, String> {
    let mut decision = super::reserve_cloud(&project.folder, model, turns, hold)?;
    if decision.hold.trim().is_empty() {
        return Err(pick(
            "Il motore non ha confermato la prenotazione cloud per il lavoro.",
            "The engine did not confirm the cloud reservation for this job.",
        )
        .into());
    }
    // Reserving can block. Recheck the approved folder and persisted permission before returning
    // the reservation to the admission code that opens this project's workspace.
    if Project::read(path).as_ref() != Ok(project) || (persistent && super::consent(&project.folder).is_none()) {
        release(&decision.hold);
        return Err(review_again());
    }
    // A hold proves permission to send; it does not prove which files the model received.
    let action = pick("Modello cloud autorizzato per questo lavoro", "Cloud model authorized for this job");
    decision.note = format!("\n\n_{action}: {} · {}._", model, project.folder.display());
    Ok(decision)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::{fs, path::PathBuf};
    const ACCOUNT: &str = "0123456789abcdef01234567";
    const OTHER: &str = "1123456789abcdef01234567";
    const MODEL: &str = "cloud/chatgpt/gpt-test";
    fn project(test: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("cloud-turn-{test}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::canonicalize(dir).unwrap().join(ACCOUNT).join("progetto-0123456789ab")
    }
    fn hold(request: &Value) -> Result<Value, String> {
        assert_eq!(request, &json!({"model":MODEL, "turns":12}));
        Ok(json!({"id":"fixture-hold","plan":true}))
    }
    fn never(_: &Value) -> Result<Value, String> {
        panic!("cloud reached without consent")
    }

    #[test]
    fn project_routing_requires_the_same_scope_and_does_not_spend_the_grant() {
        let path = project("route-scope");
        let text = "organize reports";
        let token = issue(ACCOUNT, "route-scope", &path, MODEL, Scope::New, false, text).unwrap();
        let target = |model, inputs| routing_target(ACCOUNT, "route-scope", model, &token, text, inputs);
        assert_eq!(target(MODEL, false), Some(path.clone()));
        assert_eq!(target("cloud/chatgpt/other", false), None);
        assert_eq!(target(MODEL, true), None);
        fs::create_dir_all(&path).unwrap();
        assert_eq!(target(MODEL, false), None);
        assert!(admit(ACCOUNT, "route-scope", &path, MODEL, Some(&token), false, text, 12, &never).is_err());
        assert_eq!(target(MODEL, false), None);
        fs::remove_dir_all(path.parent().unwrap().parent().unwrap()).unwrap();
    }

    #[test]
    fn new_submit_is_scoped_consumed_once_and_creates_nothing() {
        let path = project("single");
        assert_eq!(scope(&path), Ok(Scope::New));
        let t = issue(ACCOUNT, "turn", &path, MODEL, Scope::New, false, "test request").unwrap();
        assert!(admit(OTHER, "turn", &path, MODEL, Some(&t), false, "test request", 12, &never).is_err());
        assert!(admit(ACCOUNT, "other-turn", &path, MODEL, Some(&t), false, "test request", 12, &never).is_err());
        assert!(admit(
            ACCOUNT,
            "turn",
            &path.with_file_name("progetto-1123456789ab"),
            MODEL,
            Some(&t),
            false,
            "test request",
            12,
            &never
        )
        .is_err());
        assert!(admit(ACCOUNT, "turn", &path, "cloud/chatgpt/other", Some(&t), false, "test request", 12, &never).is_err());
        assert_eq!(
            admit(ACCOUNT, "turn", &path, MODEL, Some(&t), false, "test request", 12, &hold).unwrap().model,
            MODEL
        );
        assert!(admit(ACCOUNT, "turn", &path, MODEL, Some(&t), false, "test request", 12, &never).is_err());
        assert!(!path.exists());
    }
    #[test]
    fn new_grant_rejects_late_project_or_inputs_and_cancel_revokes() {
        let path = project("change");
        assert!(issue(ACCOUNT, "change", &path, MODEL, Scope::New, true, "test request").is_err());
        let token = issue(ACCOUNT, "change", &path, MODEL, Scope::New, false, "test request").unwrap();
        assert!(admit(ACCOUNT, "change", &path, MODEL, Some(&token), true, "test request", 12, &never).is_err());
        let token = issue(ACCOUNT, "appeared", &path, MODEL, Scope::New, false, "test request").unwrap();
        fs::create_dir_all(&path).unwrap();
        fs::write(path.join("source.txt"), "existing project file").unwrap();
        assert!(admit(ACCOUNT, "appeared", &path, MODEL, Some(&token), false, "test request", 12, &never).is_err());
        assert!(issue(ACCOUNT, "change", &path, MODEL, Scope::New, false, "test request").is_err());
        let t = issue(ACCOUNT, "cancel", &path, MODEL, Scope::Existing, false, "test request").unwrap();
        assert!(!cancel(OTHER, &t));
        assert!(cancel(ACCOUNT, &t));
        assert!(admit(ACCOUNT, "cancel", &path, MODEL, Some(&t), false, "test request", 12, &never).is_err());
    }
    #[test]
    fn copied_or_revoked_persistent_permission_needs_review() {
        let path = project("revoked");
        fs::create_dir_all(&path).unwrap();
        assert!(issue(ACCOUNT, "persist", &path, MODEL, Scope::Persistent, false, "test request").is_err());
        super::super::set_consent(&path, true, 7).unwrap();
        let token = issue(ACCOUNT, "persist", &path, MODEL, Scope::Persistent, false, "test request").unwrap();
        assert_eq!(target(ACCOUNT, "persist", MODEL, &token, "test request").unwrap(), path);
        assert!(target(OTHER, "persist", MODEL, &token, "test request").is_err());
        assert!(target(ACCOUNT, "different", MODEL, &token, "test request").is_err());
        super::super::set_consent(&path, false, 8).unwrap();
        assert!(admit(ACCOUNT, "persist", &path, MODEL, Some(&token), false, "test request", 12, &never).is_err());
    }
    #[test]
    fn input_files_references_and_nontext_history_need_confirmation() {
        for body in [
            json!({"file_ids":["a"]}),
            json!({"user_message":{"content":"Migra il database SQLite al nuovo formato"}}),
            json!({"user_message":{"files":[{"id":"a"}]}}),
            json!({"messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"x"}}]}]}),
            json!({"messages":[{"role":"user","content":"read @manual.pdf"}]}),
            json!({ "earendel_references":{"paths":["a.txt"]}}),
        ] {
            assert!(has_inputs(&body), "{body}");
        }
        assert!(!has_inputs(
            &json!({"messages":[{"role":"user","content":[{"type":"text","text":"mail foo@bar.it"}]}]})
        ));
        assert!(model_ok("cloud/custom/open-model"));
        assert!(!model_ok("cloud/custom/../other"));
    }
    #[test]
    fn parallel_admission_of_one_token_holds_exactly_once() {
        let path = project("parallel");
        let token = issue(ACCOUNT, "parallel", &path, MODEL, Scope::New, false, "test request").unwrap();
        let started = std::sync::Barrier::new(4);
        let acquired = std::thread::scope(|s| {
            let callers = (0..4)
                .map(|_| {
                    s.spawn(|| {
                        started.wait();
                        admit(ACCOUNT, "parallel", &path, MODEL, Some(&token), false, "test request", 12, &hold).is_ok()
                    })
                })
                .collect::<Vec<_>>();
            callers.into_iter().map(|c| u32::from(c.join().unwrap())).sum::<u32>()
        });
        assert_eq!(acquired, 1);
        assert!(
            issue(ACCOUNT, "parallel", &path, MODEL, Scope::New, false, "test request").is_err(),
            "same submitted message cannot mint a fresh grant"
        );
    }
    #[test]
    fn persistent_and_single_consent_are_separate_and_cloud_errors_block() {
        let path = project("persistent");
        fs::create_dir_all(&path).unwrap();
        assert!(admit(ACCOUNT, "x", &path, MODEL, None, false, "test request", 12, &never).is_err());
        let t = issue(ACCOUNT, "x", &path, MODEL, Scope::Existing, false, "test request").unwrap();
        let err = admit(ACCOUNT, "x", &path, MODEL, Some(&t), false, "test request", 12, &|_| Err("budget".into())).unwrap_err();
        assert!(err.contains("budget"));
        assert!(admit(ACCOUNT, "x", &path, MODEL, Some(&t), false, "test request", 12, &never).is_err());
        assert!(super::super::consent(&path).is_none());
        super::super::set_consent(&path, true, 7).unwrap();
        assert_eq!(
            admit(ACCOUNT, "new-turn", &path, MODEL, None, false, "test request", 12, &hold).unwrap().model,
            MODEL
        );
        super::super::set_consent(&path, false, 8).unwrap();
        assert!(admit(ACCOUNT, "next-turn", &path, MODEL, None, false, "test request", 12, &never).is_err());
    }

    #[test]
    fn expired_cancelled_and_replaced_grants_never_admit() {
        let path = project("expiry");
        let expired = issue(ACCOUNT, "expiry", &path, MODEL, Scope::New, false, "test request").unwrap();
        GRANTS.lock().unwrap().get_mut(&expired).unwrap().expires = Instant::now();
        assert!(target(ACCOUNT, "expiry", MODEL, &expired, "test request").is_err());
        assert!(admit(ACCOUNT, "expiry", &path, MODEL, Some(&expired), false, "test request", 12, &never).is_err());
        let first = issue(ACCOUNT, "replace", &path, MODEL, Scope::New, false, "test request").unwrap();
        let second = issue(ACCOUNT, "replace", &path, MODEL, Scope::New, false, "test request").unwrap();
        assert_ne!(first, second);
        assert!(target(ACCOUNT, "replace", MODEL, &first, "test request").is_err());
        assert!(cancel(ACCOUNT, &second));
        assert!(target(ACCOUNT, "replace", MODEL, &second, "test request").is_err());
    }

    #[test]
    fn confirming_inputs_for_a_new_folder_requires_the_explicit_action() {
        let path = project("inputs");
        let token = issue(ACCOUNT, "files", &path, MODEL, Scope::Existing, true, "test request").unwrap();
        assert_eq!(
            admit(ACCOUNT, "files", &path, MODEL, Some(&token), true, "test request", 12, &hold)
                .unwrap()
                .hold,
            "fixture-hold"
        );
        let token = issue(ACCOUNT, "bad-reservation", &path, MODEL, Scope::New, false, "test request").unwrap();
        assert!(
            admit(ACCOUNT, "bad-reservation", &path, MODEL, Some(&token), false, "test request", 12, &|_| Ok(
                json!({})
            ))
            .is_err()
        );
    }

    #[test]
    fn changed_folder_or_revoked_consent_during_reservation_releases_that_hold() {
        let path = project("while-reserving");
        let empty = Project::read(&path).unwrap();
        let released = std::cell::RefCell::new(Vec::new());
        let release = |id: &str| released.borrow_mut().push(id.to_owned());
        let change_folder = |_: &Value| {
            fs::create_dir_all(&path).unwrap();
            Ok(json!({"id":"hold-for-new-project"}))
        };
        assert!(reserve_checked(&empty, &path, MODEL, false, 12, &change_folder, &release).is_err());
        let existing = Project::read(&path).unwrap();
        super::super::set_consent(&path, true, 7).unwrap();
        let revoke = |_: &Value| {
            super::super::set_consent(&path, false, 8).unwrap();
            Ok(json!({"id":"hold-for-revoked-consent"}))
        };
        assert!(reserve_checked(&existing, &path, MODEL, true, 12, &revoke, &release).is_err());
        assert_eq!(*released.borrow(), ["hold-for-new-project", "hold-for-revoked-consent"]);
    }

    #[test]
    fn changing_the_request_text_invalidates_the_same_turn() {
        let path = project("changed-text");
        let grant = issue(ACCOUNT, "text", &path, MODEL, Scope::New, false, "original").unwrap();
        assert!(target(ACCOUNT, "text", MODEL, &grant, "edited").is_err());
        assert_eq!(target(ACCOUNT, "text", MODEL, &grant, "original").unwrap(), path);
        assert!(admit(ACCOUNT, "text", &path, MODEL, Some(&grant), false, "edited", 12, &never).is_err());
        assert!(target(ACCOUNT, "text", MODEL, &grant, "original").is_err());
    }

    #[test]
    fn named_project_uses_the_same_slug_grammar_as_admission() {
        let path = project("explicit-slug").with_file_name("Demo_2026-12");
        let grant = issue(ACCOUNT, "named", &path, MODEL, Scope::New, false, "test request").unwrap();
        assert_eq!(target(ACCOUNT, "named", MODEL, &grant, "test request").unwrap(), path);
        for invalid in [path.with_file_name(".hidden"), path.with_file_name("due nomi"), path.join("../escape")] {
            assert!(scope(&invalid).is_err());
        }
    }

    #[test]
    fn directory_replacement_or_symlink_requires_new_consent() {
        let path = project("substitution");
        fs::create_dir_all(&path).unwrap();
        let token = issue(ACCOUNT, "directory", &path, MODEL, Scope::Existing, false, "test request").unwrap();
        let renamed = path.with_file_name("orig");
        fs::rename(&path, &renamed).unwrap();
        std::os::unix::fs::symlink(&renamed, &path).unwrap();
        assert!(scope(&path).is_err());
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(admit(ACCOUNT, "directory", &path, MODEL, Some(&token), false, "test request", 12, &never).is_err());
    }
}
