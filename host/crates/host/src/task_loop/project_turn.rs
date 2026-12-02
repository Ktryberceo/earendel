use super::completion;
use super::state::Host;
use super::view::{from_another_page, header, messages_of, Headers};
use super::Res;
use crate::cloud_gate;
use crate::cloud_projects::{
    self,
    turn::{self, Scope},
};
use crate::language::pick;
use earendel_core::developer_contract::Field;
use earendel_core::developer_intent as di;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub(super) const ROUTE: &str = "/earendel/cloud/project-turn";

type Reply = (i64, Value);

fn refusal(code: i64, reason: &str, detail: &str) -> Reply {
    (code, json!({"reason":reason, "detail":detail}))
}

fn from_composer(headers: &Headers) -> bool {
    let authority = header(headers, "host");
    if authority.contains(['/', '?', '#', '@']) || from_another_page(headers) || super::learn_source::refusal(headers).is_some() {
        return false;
    }
    url::Url::parse(&format!("http://{authority}/")).is_ok_and(|url| matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]")))
}

pub(super) async fn answer(host: &Host, method: &str, headers: &Headers, raw: &[u8]) -> Res<Reply> {
    answer_in(host, method, headers, raw, &super::services::projects_dir()).await
}

async fn saved_chat(host: &Host, chat_id: &str, user_id: &str, auth: &Headers) -> Res<Result<Value, Reply>> {
    if chat_id.is_empty() {
        return Ok(Ok(Value::Null));
    }
    let response = host.exchange("GET", &format!("/api/v1/chats/{chat_id}"), auth, None, 3.0).await?;
    if response.status != 200 {
        return Ok(Err(refusal(
            404,
            "chat_not_found",
            pick("Questa chat non è disponibile per l’account corrente.", "This chat is unavailable to the current account."),
        )));
    }
    let Ok(payload) = serde_json::from_slice::<Value>(&response.payload) else {
        return Ok(Err(refusal(
            409,
            "chat_unavailable",
            pick("Impossibile verificare il ramo della chat.", "The chat branch could not be verified."),
        )));
    };
    if payload["user_id"].as_str() != Some(user_id) {
        return Ok(Err(refusal(
            404,
            "chat_not_found",
            pick("Questa chat non appartiene all’account corrente.", "This chat does not belong to the current account."),
        )));
    }
    if !payload["chat"]["history"]["messages"].is_object() {
        return Ok(Err(refusal(
            409,
            "chat_unavailable",
            pick("Impossibile verificare il ramo della chat.", "The chat branch could not be verified."),
        )));
    }
    Ok(Ok(payload))
}

async fn answer_in(host: &Host, method: &str, headers: &Headers, raw: &[u8], base: &Path) -> Res<Reply> {
    if method != "POST" {
        return Ok(refusal(405, "method", pick("Usa il composer per confermare il lavoro.", "Use the chat composer to confirm this job.")));
    }
    if !from_composer(headers) {
        return Ok(refusal(403, "origin", pick("Conferma il lavoro dalla chat di Earendel.", "Confirm the job in the Earendel chat.")));
    }
    let bearer = header(headers, "authorization");
    if !bearer.strip_prefix("Bearer ").is_some_and(|s| !s.trim().is_empty()) {
        return Ok(refusal(403, "login", pick("Accedi a Earendel per scegliere un modello cloud.", "Sign in to Earendel to choose a cloud model.")));
    }
    let auth = json!({"authorization":bearer}).as_object().unwrap().clone();
    let user = host.exchange("GET", "/api/v1/auths/", &auth, None, 3.0).await?;
    let payload: Value = serde_json::from_slice(&user.payload).unwrap_or(Value::Null);
    let Some(user_id) = payload["id"].as_str().filter(|s| !s.is_empty() && user.status == 200) else {
        return Ok(refusal(403, "login", pick("La sessione è scaduta. Accedi nuovamente.", "Your session has expired. Sign in again.")));
    };
    let account = cloud_gate::account_key(user_id);
    let Some(body) = serde_json::from_slice::<Value>(raw).ok().filter(Value::is_object) else {
        return Ok(refusal(400, "invalid_request", pick("Anteprima del lavoro non valida.", "The project preview request is invalid.")));
    };
    let action = body["action"].as_str().unwrap_or("");
    if action == "cancel" {
        return Ok((200, json!({"cancelled":turn::cancel(&account, body["token"].as_str().unwrap_or(""))})));
    }
    if !matches!(action, "preview" | "authorize") {
        return Ok(refusal(400, "invalid_action", pick("Azione sconosciuta.", "Unknown action.")));
    }
    let message = body["message_id"].as_str().unwrap_or("");
    let chat_id = body["chat_id"].as_str().unwrap_or("");
    if ["message_id", "chat_id", "model", "parent_id"].iter().any(|key| body.get(key).is_some_and(|v| !v.is_null() && !v.is_string()))
        || !body["text"].is_string()
        || !body["project_mode"].is_boolean()
        || body.get("has_files").is_some_and(|v| !v.is_boolean())
    {
        return Ok(refusal(400, "invalid_request", pick("Anteprima del lavoro non valida.", "The project preview request is invalid.")));
    }
    if (!message.is_empty() && !cloud_gate::chat_id_ok(message))
        || (action == "authorize" && message.is_empty())
        || (!chat_id.is_empty() && (chat_id == cloud_gate::NEW_CHAT || !cloud_gate::chat_id_ok(chat_id)))
    {
        return Ok(refusal(
            400,
            "invalid_turn",
            pick("Impossibile identificare la chat o il messaggio da inviare.", "The chat or outgoing message could not be identified."),
        ));
    }
    let Some(model) = completion::cloud_model(host, &body, &auth).await? else {
        return Ok(if action == "authorize" {
            refusal(
                409,
                "changed",
                pick("La scelta del modello cloud è cambiata. Controlla il composer.", "The cloud model has changed. Check the composer again."),
            )
        } else {
            (200, json!({"mode":"local"}))
        });
    };
    if !turn::model_ok(&model) {
        return Ok(refusal(
            400,
            "unknown_model",
            pick("Il modello cloud selezionato non è disponibile per questo lavoro.", "The selected cloud model is unavailable for this job."),
        ));
    }
    let text = body["text"].as_str().unwrap_or("");
    let owner = base.join(&account);
    let current = crate::developer_runtime::project_request(&json!({"user_message":text}), &host.routes());
    let named = crate::chat_agent::names_existing_project(text, &|id| owner.join(id).is_dir());
    let mut preview = json!({"model":model,"provider":crate::provider_icons::provider_label(crate::provider_icons::family_of(&model))});
    // A creation request can also ask how to launch the result in a later sentence.
    let first = text.split(['.', '!', '?', '\n']).next().unwrap_or("").trim();
    let starts_project = di::asks_for_new_program(first) && di::explicit(&json!(first)) && !di::ends_project(text);
    let requested = body["project_mode"] == true || named || !current.is_null() || starts_project;
    let may_continue = !chat_id.is_empty()
        && !di::ends_project(text)
        && (crate::developer_runtime::project_continuation(&body["text"])
            || crate::chat_agent::asks_to_change_files(text)
            || crate::chat_agent::asks_to_run_in_project(text));
    let copy = (body["supports_local_handover"] == true && body["current_inputs"] != true && !chat_id.is_empty())
        .then(|| crate::chat_agent::requested_copy(text)).flatten();
    let project = if requested || may_continue || copy.is_some() {
        let saved = match saved_chat(host, chat_id, user_id, &auth).await? {
            Ok(saved) => saved,
            Err(reply) => return Ok(reply),
        };
        match project_path(host, &owner, chat_id, &saved, &body, &current) {
            Ok(path) => path,
            Err(msg) => return Ok(refusal(409, "project_unavailable", msg)),
        }
    } else {
        None
    };
    let local_copy = match (copy, &project) {
        (Some(copy @ crate::chat_agent::RequestedCopy::Clarify(_)), Some(path)) => {
            let path = path.clone();
            tokio::task::spawn_blocking(move || copy.applies_in(&path, None)).await
                .map_err(|e| super::Fail::new("RuntimeError", e.to_string()))?
        }
        (Some(_), Some(_)) => true,
        _ => false,
    };
    if local_copy {
        if action == "authorize" { return Ok(refusal(409, "changed", pick("La consegna locale non richiede un permesso cloud.", "Local delivery does not require cloud permission."))); }
        preview["mode"] = json!("handover");
        return Ok((200, preview));
    }
    if !requested && project.is_none() {
        if action == "authorize" {
            return Ok(refusal(
                409,
                "changed",
                pick("La richiesta corrente è una chat normale.", "The current request is an ordinary chat message."),
            ));
        }
        preview["mode"] = json!("chat");
        return Ok((200, preview));
    }
    let project =
        project.or_else(|| (!message.is_empty()).then(|| owner.join(format!("progetto-{}", &pycompat::text::sha256_hex(message.as_bytes())[..12]))));
    let has_inputs = body["has_files"] == true || turn::has_inputs(&json!({"user_message":{"content":text}}));
    let scope = match &project {
        Some(path) => match turn::scope(path) {
            Ok(scope) => scope,
            Err(e) => return Ok(refusal(409, "project_unavailable", &e)),
        },
        None => Scope::New, // A draft before Open WebUI allocates its reply ID.
    };
    let persistent = project.as_ref().is_some_and(|p| scope == Scope::Existing && cloud_projects::consent(p).is_some());
    let mode = if persistent {
        "persistent"
    } else if scope == Scope::Existing || has_inputs {
        "existing"
    } else {
        "new"
    };
    let path = project.as_deref().and_then(Path::to_str).unwrap_or("");
    preview["mode"] = json!(mode);
    preview["path"] = json!(path);
    if action == "preview" {
        return Ok((200, preview));
    }
    if body["expected_mode"] != mode
        || body["expected_model"] != model
        || (mode != "new" && body["path"] != path)
        || (mode == "new" && body["path"].as_str().is_some_and(|p| !p.is_empty() && p != path))
    {
        return Ok(refusal(
            409,
            "changed",
            pick(
                "Il progetto o il modello è cambiato. Controlla la nuova anteprima prima di inviare.",
                "The project or model has changed. Review the new preview before sending.",
            ),
        ));
    }
    if mode == "existing" && body["confirmed"] != true {
        return Ok(refusal(
            403,
            "confirmation_required",
            pick(
                "Conferma in chat l’invio di questo progetto al provider indicato.",
                "Confirm in the chat that this project may be sent to the displayed provider.",
            ),
        ));
    }
    let approved = match mode {
        "persistent" => Scope::Persistent,
        "existing" => Scope::Existing,
        _ => Scope::New,
    };
    let Some(project) = project else {
        return Ok(refusal(400, "invalid_turn", pick("Manca l’identificativo del messaggio.", "The message ID is missing.")));
    };
    match turn::issue(&account, message, &project, &model, approved, has_inputs, text) {
        Ok(token) => preview["token"] = json!(token),
        Err(reason) => return Ok(refusal(409, "grant_unavailable", &reason)),
    }
    Ok((200, preview))
}

/// Resolve an explicit project name or the receipt on the authenticated branch. A new unnamed job
/// gets its own folder after Open WebUI assigns the assistant ID.
fn project_path(host: &Host, owner: &Path, chat_id: &str, saved: &Value, body: &Value, current: &Value) -> Result<Option<PathBuf>, &'static str> {
    let text = body["text"].as_str().unwrap_or("");
    let records = owner.join(".earendel-jobs");
    if records.ancestors().any(Path::is_symlink) {
        return Err(pick("Percorso del progetto non sicuro.", "The project path could not be verified."));
    }
    let typed = di::contract(text);
    let explicit = current[Field::ProjectSlug.name()].as_str().or_else(|| typed[Field::ProjectSlug.name()].as_str());
    let mut slug = explicit.map(String::from);
    if slug.is_none() && !saved.is_null() && !di::asks_for_new_program(text) {
        let history = &saved["chat"]["history"];
        let parent = body.get("parent_id").unwrap_or(&history["currentId"]).as_str();
        if let Some(parent) = parent {
            let messages = messages_of(saved);
            let direct = json!({"id":"earendel-cloud-composer","parentId":parent});
            let receipt = crate::developer_runtime::ancestor_project(
                &crate::developer_runtime::py::path_value(&records.to_string_lossy()),
                &json!(chat_id),
                &messages,
                &direct,
                &host.routes(),
                &|v| Ok(crate::developer_runtime::support_receipt(v)),
            )
            .map_err(|_| pick("Impossibile verificare il progetto sul ramo della chat.", "The project on this chat branch could not be verified."))?;
            slug = receipt["workspace_slug"].as_str().map(String::from);
        }
    }
    if slug.as_deref().is_some_and(|s| !crate::developer_runtime::py::slug_ok(&json!(s))) {
        return Err(pick("Il nome del progetto non è valido.", "The project name is invalid."));
    }
    Ok(slug.map(|s| owner.join(s)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::task_loop::testing::{host_with, ok, quiet_services, run, scratch};

    fn headers() -> Headers {
        json!({"host":"127.0.0.1:47321","content-type":"application/json","origin":"http://127.0.0.1:47321","authorization":"Bearer alice"})
            .as_object()
            .unwrap()
            .clone()
    }

    #[test]
    fn project_turn_requires_owner_and_same_origin_before_reading_any_project() {
        let dir = scratch("project-turn-origin");
        let (host, calls) = host_with(
            &dir,
            quiet_services(),
            Box::new(|c| match c.path.as_str() {
                "/api/v1/auths/" => ok(200, br#"{"id":"alice"}"#),
                "/api/v1/chats/somebody-elses-chat" => ok(200, br#"{"user_id":"bob","chat":{"history":{"messages":{}}}}"#),
                _ => ok(404, b"{}"),
            }),
        );
        let body = json!({"action":"preview","chat_id":"somebody-elses-chat","model":"cloud/chatgpt/gpt-test","text":"update","project_mode":true})
            .to_string();
        let mut foreign = headers();
        foreign.insert("origin".into(), json!("http://127.0.0.1:5173"));
        assert_eq!(run(&host, answer_in(&host, "POST", &foreign, body.as_bytes(), &dir)).unwrap().0, 403);
        assert!(calls.lock().unwrap().is_empty());
        assert_eq!(run(&host, answer_in(&host, "POST", &headers(), body.as_bytes(), &dir)).unwrap().0, 404);
        std::fs::remove_dir_all(dir).unwrap();
    }
    #[test]
    fn project_turn_shows_consent_before_issuing_and_does_not_change_defaults() {
        let dir = scratch("project-turn-confirm").canonicalize().unwrap();
        let owner = dir.join(cloud_gate::account_key("alice"));
        std::fs::create_dir_all(&owner).unwrap();
        let (host, _) = host_with(
            &dir,
            quiet_services(),
            Box::new(|c| match c.path.as_str() {
                "/api/v1/auths/" => ok(200, br#"{"id":"alice"}"#),
                _ => ok(404, b"{}"),
            }),
        );
        let send = |body: &Value| run(&host, answer_in(&host, "POST", &headers(), &serde_json::to_vec(body).unwrap(), &dir)).unwrap();
        let cloud = "cloud/chatgpt/gpt-test";
        let mut b = json!({"action":"preview","text":"Ciao","model":cloud,"message_id":"answer-1","project_mode":false});
        assert_eq!(send(&b).1["mode"], "chat");
        b["project_mode"] = json!(true);
        let fresh = send(&b);
        assert_eq!(fresh.0, 200);
        assert_eq!(fresh.1["mode"], "new");
        let project = PathBuf::from(fresh.1["path"].as_str().unwrap());
        assert_eq!(project.parent(), Some(owner.as_path()));
        assert!(!project.exists());
        b["action"] = json!("authorize");
        b["expected_mode"] = json!("new");
        b["expected_model"] = json!(cloud);
        let grant = send(&b);
        assert_eq!(grant.0, 200, "{grant:?}");
        let token = grant.1["token"].as_str().unwrap();
        assert_eq!(send(&json!({"action":"cancel","token":token})).1["cancelled"], true);
        assert!(!project.exists(), "cancelling never starts or creates the project");
        b["has_files"] = json!(true);
        assert_eq!(send(&b).0, 409, "new project with imported inputs cannot use send alone");
        b["has_files"] = json!(false);
        std::fs::create_dir(&project).unwrap();
        assert_eq!(send(&b).0, 409, "a project appeared since the new preview");
        // A cancelled turn is closed. A new send explicitly names the existing folder.
        b["message_id"] = json!("answer-2");
        b["text"] = json!(format!("Modifica il progetto {}", project.file_name().unwrap().to_str().unwrap()));
        b["expected_mode"] = json!("existing");
        b["path"] = json!(project);
        assert_eq!(send(&b).0, 403, "a folder requires explicit confirmation");
        b["confirmed"] = json!(true);
        b["path"] = json!(dir.join(cloud_gate::account_key("bob")).join(project.file_name().unwrap()));
        assert_eq!(send(&b).0, 409, "the submitted path cannot select another account");
        b["path"] = json!(project);
        b["expected_model"] = json!("cloud/chatgpt/other");
        assert_eq!(send(&b).0, 409);
        b["expected_model"] = json!(cloud);
        let confirmed = send(&b);
        assert_eq!(confirmed.0, 200, "{confirmed:?}");
        assert!(confirmed.1["token"].is_string());
        assert!(cloud_projects::consent(&project).is_none());
        cloud_projects::set_consent(&project, true, 1).unwrap();
        b["action"] = json!("preview");
        assert_eq!(send(&b).1["mode"], "persistent");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn new_game_in_old_chat_gets_fresh_target_and_does_not_inherit_the_old_consent() {
        let dir = scratch("project-turn-new-game").canonicalize().unwrap();
        let owner = dir.join(cloud_gate::account_key("alice"));
        let previous = owner.join("progetto-0123456789ab");
        std::fs::create_dir_all(&previous).unwrap();
        std::fs::create_dir(owner.join(".earendel-jobs")).unwrap();
        let sha = pycompat::text::sha256_hex;
        let receipt = json!({"workspace_slug":"progetto-0123456789ab","state":"verified_build","chat_id":"old-chat",
            "user_parent_id":null,"user_message_id":"u1","assistant_message_id":"a1","user_message_sha256":sha(b"Vecchio progetto")});
        std::fs::write(owner.join(".earendel-jobs").join(format!("{}.json", sha(b"a1"))), receipt.to_string()).unwrap();
        cloud_projects::set_consent(&previous, true, 1).unwrap();
        let saved = json!({"user_id":"alice","chat":{"history":{"currentId":"a1","messages":{
            "u1":{"id":"u1","role":"user","content":"Vecchio progetto","parentId":null},
            "a1":{"id":"a1","role":"assistant","parentId":"u1"}
        }}}});
        let (host, _) = host_with(
            &dir,
            quiet_services(),
            Box::new(move |c| match c.path.as_str() {
                "/api/v1/auths/" => ok(200, br#"{"id":"alice"}"#),
                "/api/v1/chats/old-chat" => ok(200, &serde_json::to_vec(&saved).unwrap()),
                _ => ok(404, b"{}"),
            }),
        );
        let send = |body: &Value| run(&host, answer_in(&host, "POST", &headers(), &serde_json::to_vec(body).unwrap(), &dir)).unwrap();
        let mut b =
            json!({"action":"preview","text":"Modifica il progetto","model":"cloud/chatgpt/gpt-test","chat_id":"old-chat","project_mode":true});
        assert_eq!(send(&b).1["mode"], "persistent", "the branch receipt resolves the previous project");
        b["supports_local_handover"] = json!(true);
        b["text"] = json!("I want to inspect src/lib.rs. Please attach it unchanged.");
        assert_eq!(send(&b).1["mode"], "handover");
        // A clearly requested copy reports a missing file locally. Only an uncertain
        // transfer consults the branch before it offers clarification.
        b["text"] = json!("Attach the existing missing.rs.");
        assert_eq!(send(&b).1["mode"], "handover");
        b["text"] = json!("I need src/lib.rs after the instrumentation pass. Please attach it.");
        assert_eq!(send(&b).1["mode"], "persistent");
        std::fs::create_dir(previous.join("src")).unwrap();
        std::fs::write(previous.join("src/lib.rs"), "pub const A: u8 = 1;").unwrap();
        assert_eq!(send(&b).1["mode"], "handover");
        b["text"] = json!("Create a new src/lib.rs, then attach it.");
        assert_eq!(send(&b).1["mode"], "persistent");
        b["text"] = json!("Edit src/lib.rs and attach it.");
        assert_eq!(send(&b).1["mode"], "persistent");
        b["project_mode"] = json!(false);
        b["text"] = json!("Aggiungi un pulsante");
        assert_eq!(send(&b).1["mode"], "persistent", "an edit on this branch continues its project");
        b["text"] = json!("Run the tests");
        assert_eq!(send(&b).1["mode"], "persistent");
        b["text"] = json!("Ciao, come stai?");
        assert_eq!(send(&b).1["mode"], "chat", "an ordinary question in the same chat stays a chat turn");
        b["text"] = json!("Make a small Python desktop game for my Mac called Signal Memory. Show three colored lamps in a window and briefly flash a three-lamp sequence when I press Space. I should be able to repeat the sequence with keys 1, 2 and 3. Show a clear win or miss, and let me press R to start over. Give me the game and tell me how to launch it.li");
        let preview = send(&b);
        assert_eq!((preview.1["mode"].as_str(), preview.1["path"].as_str()), (Some("new"), Some("")));
        b["action"] = json!("authorize");
        b["message_id"] = json!("answer-new-game");
        b["expected_mode"] = json!("new");
        b["expected_model"] = b["model"].clone();
        let authorized = send(&b);
        assert_eq!(authorized.0, 200, "{authorized:?}");
        assert!(authorized.1["token"].is_string());
        assert_eq!(Path::new(authorized.1["path"].as_str().unwrap()), owner.join(format!("progetto-{}", &sha(b"answer-new-game")[..12])));
        assert!(cloud_projects::consent(&previous).is_some());
        assert!(!Path::new(authorized.1["path"].as_str().unwrap()).exists());
        std::fs::remove_dir_all(dir).unwrap();
    }
}
