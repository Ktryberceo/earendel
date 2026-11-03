//! `POST /earendel/tables` (docs/design/big-tables.md): the chat's helpers ask the host for the
//! card of an attached table or for one query over it, so the chat and the developer job read
//! tables with the same engine (earendel-tables) and the same answers.
//!
//! Body `{"path", "sql"?, "limit"?}`: without `sql` the card (JSON) and its text for the model
//! (`card_text`); with `sql` the query's result. Only local programs (the web search's rule, no
//! browser page) with the host's local key (`web_search::local_key`, which the chat's child gets as
//! `EARENDEL_TABLES_KEY`), and only files under the chat's uploads folder.

use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const ROUTE: &str = "/earendel/tables";
pub const URL_ENV: &str = "EARENDEL_TABLES_URL";
pub const KEY_ENV: &str = "EARENDEL_TABLES_KEY";

/// Open WebUI's uploads folder: `EARENDEL_OPENWEBUI_DATA`/uploads, else the app's chat data.
pub fn uploads() -> PathBuf {
    std::env::var_os("EARENDEL_OPENWEBUI_DATA")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| crate::connectors::support_dir().join("open-webui"))
        .join("uploads")
}

/// One request. Blocking (a first card prepares the file): run it off the loop.
pub fn answer(method: &str, body: &[u8], caller: &crate::web_search::Caller, key: Option<&str>, uploads: &Path) -> (i64, String) {
    let reply = |code: i64, v: Value| (code, v.to_string());
    if let Some(reason) = crate::web_search::refusal(caller) {
        return reply(403, json!({"reason": reason}));
    }
    if method != "POST" {
        return reply(405, json!({"reason": "method"}));
    }
    let given = caller.authorization.strip_prefix("Bearer ").unwrap_or("").trim();
    if !key.is_some_and(|k| !given.is_empty() && k.len() == given.len() && k.bytes().zip(given.bytes()).fold(0u8, |a, (x, y)| a | (x ^ y)) == 0) {
        return reply(401, json!({"detail": "unauthorized"}));
    }
    let Ok(request) = serde_json::from_slice::<Value>(body) else { return reply(400, json!({"detail": "invalid JSON"})) };
    // The engine opens the checked, resolved path, never the one asked (security review: a link
    // swapped in between would otherwise be followed).
    let asked = PathBuf::from(request["path"].as_str().unwrap_or(""));
    let path = match (std::fs::canonicalize(&asked), std::fs::canonicalize(uploads)) {
        (Ok(file), Ok(root)) if file.starts_with(&root) => file,
        _ => return reply(403, json!({"ok": false, "reason": "outside_uploads", "detail": "Only files attached to the chat are read."})),
    };
    let tables = earendel_tables::Tables::shared();
    let sql = request["sql"].as_str().unwrap_or("").trim();
    if sql.is_empty() {
        let mut card = tables.card(&path);
        if let Some(name) = request["name"].as_str().filter(|n| !n.is_empty()) {
            // The upload's own name, not Open WebUI's storage name (an id before it).
            card["file"] = json!(name);
        }
        card["card_text"] = json!(earendel_tables::card_text(&card));
        if card["ok"] != json!(true) {
            // Every preparation failure leaves its reason in the host's log.
            eprintln!("[earendel-host] table not prepared: {} ({})", card["reason"].as_str().unwrap_or("?"), card["detail"].as_str().unwrap_or(""));
        }
        return reply(200, card);
    }
    let limit = request["limit"].as_u64().map(|n| n as usize).or_else(|| request["limit"].as_str().and_then(|n| n.trim().parse().ok()));
    let result = tables.query(&path, sql, limit);
    if result["ok"] != json!(true) && result["reason"] != json!("query_failed") {
        eprintln!("[earendel-host] table not prepared: {} ({})", result["reason"].as_str().unwrap_or("?"), result["detail"].as_str().unwrap_or(""));
    }
    reply(200, result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::web_search::Caller;

    fn local(key: &str) -> Caller {
        Caller { host: "127.0.0.1:47321".into(), authorization: format!("Bearer {key}"), ..Caller::default() }
    }

    #[test]
    fn the_chat_gets_a_card_and_a_query_of_an_uploaded_table_only() {
        let root = std::env::temp_dir().join(format!("earendel-tables-route-{}", std::process::id()));
        let uploads = root.join("uploads");
        std::fs::create_dir_all(&uploads).unwrap();
        std::env::set_var("EARENDEL_TABLES_CACHE", root.join("cache"));
        let file = uploads.join("0f3a-fatture.csv");
        std::fs::write(&file, "Cliente;Importo\nAlfa;1.200,50\nBeta;79,50\nAlfa;0,05\n").unwrap();
        let outside = root.join("altro.csv");
        std::fs::write(&outside, "a;b\n1;2\n3;4\n").unwrap();
        let key = "k".repeat(64);
        let ask = |body: Value, caller: &Caller| {
            let (code, text) = answer("POST", body.to_string().as_bytes(), caller, Some(&key), &uploads);
            (code, serde_json::from_str::<Value>(&text).unwrap())
        };
        let (code, card) = ask(json!({"path": file, "name": "fatture.csv"}), &local(&key));
        assert_eq!(code, 200, "{card}");
        assert_eq!(card["tables"][0]["rows"], 3);
        assert!(card["card_text"].as_str().unwrap().starts_with("File fatture.csv (CSV"), "{card}");
        let (_, sums) = ask(json!({"path": file, "sql": "SELECT Cliente, sum(Importo) FROM t GROUP BY 1 ORDER BY 1"}), &local(&key));
        assert_eq!(sums["rows"], json!([["Alfa", "1200.55"], ["Beta", "79.50"]]), "{sums}");
        assert_eq!(ask(json!({"path": outside}), &local(&key)).0, 403);
        assert_eq!(ask(json!({"path": uploads.join("../altro.csv")}), &local(&key)).0, 403);
        // A link inside the uploads folder to a file outside it is refused too.
        std::os::unix::fs::symlink(&outside, uploads.join("link.csv")).unwrap();
        assert_eq!(ask(json!({"path": uploads.join("link.csv")}), &local(&key)).0, 403);
        assert_eq!(ask(json!({"path": file}), &local("wrong")).0, 401);
        let page = Caller { origin: "http://evil.example".into(), ..local(&key) };
        assert_eq!(ask(json!({"path": file}), &page).0, 403);
        let _ = std::fs::remove_dir_all(&root);
    }
}
