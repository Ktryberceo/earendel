use super::*;

const BRIEF: &str = "Make a small Python desktop game for my Mac called Signal Memory. Show three colored lamps in a window and briefly flash a three-lamp sequence when I press Space. I should be able to repeat the sequence with keys 1, 2 and 3. Show a clear win or miss, and let me press R to start over. Give me the game and tell me how to launch it.li";
const CLOUD: &str = "cloud/chatgpt/gpt-6.2-sol";

// Use the host router to bind the request to its text, as completion does before dispatch.
pub(super) fn routed_body(brief: &str, chat: &str, message: &str) -> Value {
    let user = json!({"role":"user","id":"u","parentId":null,"content":brief});
    let mut body = json!({"id":message,"assistant_message_id":message,"chat_id":chat,
        "model":CLOUD,crate::cloud_projects::JOB_KEY:CLOUD,
        "user_message":user,"messages":[user]});
    let mut classifier = |_: Value, project: bool| {
        assert!(project);
        Ok(json!({"route":"develop"}))
    };
    crate::chat_agent::route_request(&mut body, true, None, Some(&mut classifier),
        &mut earendel_core::developer_intent::Routes::new(), None, &mut Offline).unwrap();
    body
}

fn dispatch(env: &ChatFollowupEnv, token: Option<&str>, message: &str) -> (Value, Value) {
    let body = routed_body(BRIEF, "chat", message);
    let mut headers = json!({"authorization":"Bearer t","x-earendel-window":WINDOW,"x-earendel-expected-cloud-model":CLOUD});
    if let Some(token) = token { headers["x-earendel-project-grant"] = json!(token); }
    assert!(Rt::new(env).dispatch(&obj_ref("loop"), &obj_ref("writer"), &body, &headers, &obj_ref("trace")).unwrap());
    let replies = env.project_test_replies.borrow();
    (replies.last().unwrap()[0].clone(), env.turn.borrow().get("developer_job_model").cloned().unwrap_or(Value::Null))
}

#[test]
fn cloud_admission_uses_the_preflight_folder_and_holds_only_for_the_approved_turn() {
    use crate::cloud_projects::turn::{issue, Scope};
    let temp = std::fs::canonicalize(scratch("cloud-admission")).unwrap();
    let account = crate::cloud_gate::account_key("fixture-user");
    let owner = temp.join(&account);
    let path = owner.join("progetto-b0123456789a");
    let env = ChatFollowupEnv { projects: Some(temp.to_str().unwrap().into()), strict_cloud_fixture:true, ..Default::default() };
    env.chats.replace(json!({"chat":{"models":[CLOUD],"history":{"messages":{}}}}));
    let token = issue(&account, "game-turn", &path, CLOUD, Scope::New, false, BRIEF).unwrap();
    assert_eq!(dispatch(&env, Some(&token), "game-turn"), (json!(200), json!(CLOUD)));
    assert!(path.join("main.py").is_file());
    assert_eq!(env.turn.borrow()["developer_receipt"]["workspace_slug"], "progetto-b0123456789a");
    assert_eq!(env.project_hold_requests.borrow().len(), 1);
    std::fs::remove_dir_all(temp).unwrap();
}

#[test]
fn cloud_admission_cancellation_and_missing_grant_never_start_a_worker() {
    use crate::cloud_projects::turn::{cancel, issue, Scope};
    let temp = std::fs::canonicalize(scratch("cloud-refusal")).unwrap();
    let account = crate::cloud_gate::account_key("fixture-user");
    let owner = temp.join(&account);
    let path = owner.join("progetto-b0123456789a");
    let env = ChatFollowupEnv { projects: Some(temp.to_str().unwrap().into()), strict_cloud_fixture:true, ..Default::default() };
    env.chats.replace(json!({"chat":{"models":[CLOUD],"history":{"messages":{}}}}));
    let token = issue(&account, "cancelled", &path, CLOUD, Scope::New, false, BRIEF).unwrap();
    assert!(cancel(&account, &token));
    for (token, id) in [(Some(token.as_str()),"cancelled"),(None,"missing")] {
        assert_eq!(dispatch(&env, token, id), (json!(409), Value::Null));
        let reply = env.project_test_replies.borrow().last().unwrap()[1].clone();
        assert!(reply.as_str().unwrap().contains("cloud_project_not_admitted"));
        assert!(!path.exists());
        assert!(!owner.join(".earendel-jobs").join(format!("{}.json", pycompat::text::sha256_hex(id.as_bytes()))).exists());
    }
    assert!(env.project_hold_requests.borrow().is_empty());
    std::fs::remove_dir_all(temp).unwrap();
}

#[test]
fn cloud_admission_shows_a_denied_hold_and_does_not_restart_the_job() {
    use crate::cloud_projects::turn::{issue, Scope};
    let temp = std::fs::canonicalize(scratch("cloud-hold-denied")).unwrap();
    let account = crate::cloud_gate::account_key("fixture-user");
    let owner = temp.join(&account);
    let path = owner.join("progetto-b0123456789a");
    let env = ChatFollowupEnv { projects: Some(temp.to_str().unwrap().into()), strict_cloud_fixture:true, denied_hold:true, ..Default::default() };
    env.chats.replace(json!({"chat":{"models":[CLOUD],"history":{"messages":{}}}}));
    let token = issue(&account, "game-turn-denied", &path, CLOUD, Scope::New, false, BRIEF).unwrap();
    assert_eq!(dispatch(&env, Some(&token), "game-turn-denied"), (json!(409), Value::Null));
    assert!(env.project_test_replies.borrow().last().unwrap()[1].as_str().unwrap().contains("ChatGPT usage limit"));
    assert_eq!(dispatch(&env, Some(&token), "game-turn-denied"), (json!(409), Value::Null));
    assert_eq!(env.project_hold_requests.borrow().len(), 1);
    assert!(!path.exists());
    assert_eq!(std::fs::read_dir(owner.join(".earendel-jobs")).unwrap().count(), 0);
    std::fs::remove_dir_all(temp).unwrap();
}
