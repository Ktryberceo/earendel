use earendel_host::{cloud_gate::account_key, cloud_projects, developer_sessions::ProjectSessions};
use earendel_sandbox::HostConfig;
use serde_json::{json, Value};
use std::path::PathBuf;

#[test]
fn empty_project_can_be_selected_to_grant_and_withdraw_cloud_consent() {
    let dir = std::env::temp_dir().join(earendel_sandbox::exec::uuid4_hex());
    std::fs::create_dir(&dir).unwrap();
    let dir = dir.canonicalize().unwrap();
    struct Scratch(PathBuf);
    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }
    let _scratch = Scratch(dir.clone());
    let root = dir.join("Projects");
    let sessions = ProjectSessions::new(
        &root,
        &dir.join("access"),
        HostConfig {
            python: "/usr/bin/python3".into(),
            support_dir: None,
        },
        dir.join("unused-migrate"),
    );
    sessions.prepare().unwrap();
    let user = json!("fixture-owner");
    let account = account_key(user.as_str().unwrap());
    let id = "progetto-0123456789ab";
    let project = sessions.owner(&user).unwrap().join(id);
    std::fs::create_dir_all(&project).unwrap();

    let cloud = "cloud/openai/fixture";
    let local = "fixture-local";
    let never =
        |_: &Value| -> Result<Value, String> { panic!("no consent should reach the engine") };
    let before = cloud_projects::decide(&project, Some(cloud), local, 1, &never);
    assert_eq!(before.model, local);
    assert!(before.note.contains(project.to_str().unwrap()));

    let endpoint = |method, body: Value| cloud_projects::answer(&root, &account, method, &body, 1);
    let list = endpoint("GET", json!({}));
    assert_eq!(list.0, 200);
    assert_eq!(list.1["projects"][0]["project"], id);
    assert_eq!(list.1["projects"][0]["cloud_consent"], false);
    let projects = sessions.list_projects(&user).unwrap();
    let row = projects["projects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|row| row["project_id"] == id)
        .unwrap_or_else(|| {
            panic!("folder offered by consent endpoint is absent from Projects: {projects}")
        });
    assert_eq!(row["file_count"], 0);
    assert_eq!(
        sessions.list_projects(&json!("another-owner")).unwrap()["projects"],
        json!([])
    );

    assert_eq!(endpoint("POST", json!({"project":id,"allow":true})).0, 200);
    let approved = cloud_projects::decide(&project, Some(cloud), local, 1, &|r| {
        assert_eq!(r["model"], cloud);
        Ok(json!({"plan":true}))
    });
    assert_eq!(approved.model, cloud);
    let refused = cloud_projects::decide(&project, Some(cloud), local, 1, &|_| {
        Err("fixture budget".into())
    });
    assert_eq!(refused.model, local);
    assert!(refused.note.contains("fixture budget"));
    assert_eq!(endpoint("POST", json!({"project":id,"allow":false})).0, 200);
    assert_eq!(
        cloud_projects::decide(&project, Some(cloud), local, 1, &never).model,
        local
    );
}
