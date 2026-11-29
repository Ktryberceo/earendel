//! «Trova altri modelli» and «Aggiungi file modello» (Impostazioni › Fornitori › Arc, final26 point
//! 46). The search asks Hugging Face's public API for GGUF repositories; a repository's files come
//! with the size and SHA-256 Hugging Face records for them at a commit, so a download from here is
//! checked like one from the catalog. These models are not tried by Earendel: the page says so.
//! A file already on the Mac is read as GGUF and measured for each level before it can be used.

use crate::catalog::Role;
use serde_json::{json, Value};

fn get(url: &str) -> Result<Value, String> {
    let request = earendel_setup::http::Request {
        url: url.to_string(),
        method: Some("GET".into()),
        data: None,
        headers: vec![("User-Agent".into(), format!("Earendel/{}", env!("CARGO_PKG_VERSION")))],
        timeout: Some(20.0),
    };
    let mut response = earendel_setup::http::urlopen(&request).map_err(|e| earendel_i18n::trf!("Hugging Face non ha risposto: {}", e.message))?;
    let body = response.read_all().map_err(|e| earendel_i18n::trf!("risposta interrotta: {}", e.message))?;
    serde_json::from_slice(&body).map_err(|_| earendel_i18n::tr("Hugging Face ha risposto qualcosa che non è JSON").into())
}

/// A query reaches Hugging Face as plain words only.
pub fn query_ok(q: &str) -> bool {
    !q.trim().is_empty() && q.len() <= 80 && q.chars().all(|c| c.is_alphanumeric() || " .-_".contains(c))
}

/// A repository name as Hugging Face writes it (`org/name`).
pub fn repo_ok(repo: &str) -> bool {
    let parts: Vec<&str> = repo.split('/').collect();
    parts.len() == 2 && parts.iter().all(|p| !p.is_empty() && p.len() <= 96 && p.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c)) && !p.starts_with('.'))
}

/// `GET /earendel/models/search?q=`: GGUF repositories for the words, most downloaded first.
pub fn search(base: &str, q: &str) -> Result<Value, String> {
    if !query_ok(q) {
        return Err("scrivi qualche parola, lettere e numeri".into());
    }
    let words: String = q.split_whitespace().collect::<Vec<_>>().join("%20");
    let v = get(&format!("{base}/api/models?search={words}&filter=gguf&sort=downloads&direction=-1&limit=20"))?;
    Ok(json!({"repos": rows_of_search(&v), "tried_by_earendel": false}))
}

pub fn rows_of_search(v: &Value) -> Vec<Value> {
    v.as_array().map(|a| a.iter().filter_map(|m| {
        let repo = m["id"].as_str().or_else(|| m["modelId"].as_str())?;
        if !repo_ok(repo) {
            return None;
        }
        let license = m["tags"].as_array().and_then(|t| t.iter().filter_map(Value::as_str).find_map(|t| t.strip_prefix("license:"))).unwrap_or("").to_string();
        let license_ok = ["apache-2.0", "mit"].contains(&license.as_str());
        Some(json!({"repo": repo, "downloads": m["downloads"], "license": license, "license_ok": license_ok}))
    }).collect()).unwrap_or_default()
}

/// `GET /earendel/models/files?repo=`: the repository's GGUF files at its current commit, each with
/// the size and SHA-256 Hugging Face records (Git LFS), and its projectors apart.
pub fn files(base: &str, repo: &str) -> Result<Value, String> {
    if !repo_ok(repo) {
        return Err(earendel_i18n::tr("nome di repository non valido").into());
    }
    let info = get(&format!("{base}/api/models/{repo}"))?;
    let revision = info["sha"].as_str().filter(|s| s.len() == 40 && s.chars().all(|c| c.is_ascii_hexdigit())).ok_or(earendel_i18n::tr("Hugging Face non ha detto il commit"))?.to_string();
    let tree = get(&format!("{base}/api/models/{repo}/tree/{revision}?recursive=1"))?;
    Ok(files_of_tree(repo, &revision, &tree))
}

pub fn files_of_tree(repo: &str, revision: &str, tree: &Value) -> Value {
    let mut models = Vec::new();
    let mut projectors = Vec::new();
    for f in tree.as_array().into_iter().flatten() {
        let (Some(path), Some(size), Some(sha)) = (f["path"].as_str(), f["lfs"]["size"].as_u64().or_else(|| f["size"].as_u64()), f["lfs"]["oid"].as_str()) else { continue };
        if !path.ends_with(".gguf") || path.contains("..") || sha.len() != 64 {
            continue;
        }
        let row = json!({"file": path, "size_bytes": size, "sha256": sha});
        if path.to_ascii_lowercase().contains("mmproj") { projectors.push(row) } else { models.push(row) }
    }
    json!({"repo": repo, "revision": revision, "files": models, "projectors": projectors, "tried_by_earendel": false})
}

/// `POST /earendel/models/inspect {gguf, mmproj?}`: a GGUF on this Mac, measured for each level.
/// With llama-server's measure, the context is the largest that fits Medium and Heavy's room.
pub fn inspect(body: &Value, kv_cache: &str, memory_bytes: Option<u64>, measure: Option<&crate::role_files::Measure>) -> Result<Value, String> {
    inspect_for(body, kv_cache, memory_bytes.map(crate::catalog::models_budget_gb), false, measure)
}

/// [`inspect`] within the engine's models' budget (`budget_gb`, with `memory_reserve_gb`) and the memory
/// mode in use: with one model, Medium and Heavy have the whole budget.
pub fn inspect_for(body: &Value, kv_cache: &str, budget_gb: Option<f64>, one_model: bool, measure: Option<&crate::role_files::Measure>) -> Result<Value, String> {
    let file = crate::role_files::read(&json!({"roles": {"heavy": {"gguf": body["gguf"], "mmproj": body["mmproj"]}}}))
        .into_iter().next().map(|(_, f)| f).ok_or("serve il percorso completo di un file .gguf")?;
    let room = budget_gb.map(|b| crate::role_files::room_gb_in(Role::Heavy, b, one_model));
    let checked = crate::role_files::check_measured(&file, kv_cache, crate::catalog::NATIVE_CTX, room, measure)?;
    let fit = |r: Role| budget_gb.map(|b| crate::role_files::fits_in(r, checked.gb, b, one_model));
    Ok(json!({"gguf": file.gguf, "mmproj": file.mmproj, "architecture": checked.architecture, "ctx": checked.ctx, "gb": (checked.gb * 10.0).round() / 10.0,
              "fits": {"light": fit(Role::Light), "medium": fit(Role::Medium), "heavy": fit(Role::Heavy)}}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_plain_words_and_repository_names_reach_hugging_face() {
        assert!(query_ok("qwen coder 30b") && !query_ok("") && !query_ok("a&b=c") && !query_ok("../x"));
        assert!(repo_ok("ggml-org/Qwen3.6-27B-GGUF") && !repo_ok("a/b/c") && !repo_ok("../x") && !repo_ok("a/.hidden") && !repo_ok("a b/c"));
    }

    #[test]
    fn search_rows_carry_the_licence_and_say_whether_it_fits_ours() {
        let rows = rows_of_search(&json!([{"id": "org/m-GGUF", "downloads": 10, "tags": ["gguf", "license:apache-2.0"]},
                                          {"id": "org/other-GGUF", "tags": ["license:llama3"]}, {"id": "bad name"}]));
        assert_eq!(rows.len(), 2);
        assert_eq!((rows[0]["license"].clone(), rows[0]["license_ok"].clone()), (json!("apache-2.0"), json!(true)));
        assert_eq!(rows[1]["license_ok"], json!(false));
    }

    #[test]
    fn a_repositorys_files_come_with_size_and_sha256_and_projectors_apart() {
        let tree = json!([{"path": "m-Q4_K_M.gguf", "size": 1, "lfs": {"oid": "a".repeat(64), "size": 5_000}},
                          {"path": "mmproj-m-f16.gguf", "lfs": {"oid": "b".repeat(64), "size": 700}},
                          {"path": "README.md", "size": 10}, {"path": "../evil.gguf", "lfs": {"oid": "c".repeat(64), "size": 1}},
                          {"path": "nosha.gguf", "size": 9}]);
        let v = files_of_tree("org/m", &"d".repeat(40), &tree);
        assert_eq!(v["files"], json!([{"file": "m-Q4_K_M.gguf", "size_bytes": 5000, "sha256": "a".repeat(64)}]));
        assert_eq!(v["projectors"][0]["file"], "mmproj-m-f16.gguf");
    }
}
