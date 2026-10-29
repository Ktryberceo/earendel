//! The local cache of searches and pages (SQLite, one file, readable only by the person).
//!
//! A fresh entry answers at once; an older one answers only when the network is missing, with
//! its date. Only successful answers are stored. Rows beyond the caps are evicted oldest first.

use crate::providers::Hit;
use rusqlite::{params, Connection, OptionalExtension};
use std::path::Path;
use std::sync::Mutex;

pub const MAX_SEARCHES: i64 = 5000;
pub const MAX_PAGES: i64 = 2000;
/// Longest page text kept, in characters (a reader asks for parts of it).
pub const MAX_PAGE_CHARS: usize = 400_000;

pub struct Cache {
    db: Mutex<Connection>,
}

pub struct CachedSearch {
    pub provider: String,
    pub results: Vec<Hit>,
    pub fetched_at: i64,
}

#[derive(Clone)]
pub struct CachedPage {
    pub final_url: String,
    pub content_type: String,
    pub title: String,
    pub text: String,
    pub fetched_at: i64,
}

pub fn now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

impl Cache {
    pub fn open(path: &Path) -> Result<Cache, String> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        }
        let db = Connection::open(path).map_err(|e| e.to_string())?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600));
        }
        db.busy_timeout(std::time::Duration::from_secs(2)).map_err(|e| e.to_string())?;
        db.execute_batch(
            "PRAGMA journal_mode=WAL;
             CREATE TABLE IF NOT EXISTS searches (key TEXT PRIMARY KEY, query TEXT NOT NULL, provider TEXT NOT NULL,
                 results TEXT NOT NULL, fetched_at INTEGER NOT NULL);
             CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, final_url TEXT NOT NULL, content_type TEXT NOT NULL,
                 title TEXT NOT NULL, text TEXT NOT NULL, fetched_at INTEGER NOT NULL);",
        )
        .map_err(|e| e.to_string())?;
        Ok(Cache { db: Mutex::new(db) })
    }

    pub fn search(&self, key: &str) -> Option<CachedSearch> {
        let db = self.db.lock().ok()?;
        let row: Option<(String, String, i64)> = db
            .query_row("SELECT provider, results, fetched_at FROM searches WHERE key = ?1", params![key], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
            .optional()
            .ok()?;
        let (provider, results, fetched_at) = row?;
        let rows: Vec<serde_json::Value> = serde_json::from_str(&results).ok()?;
        let results = rows
            .iter()
            .map(|r| Hit {
                title: r["title"].as_str().unwrap_or("").into(),
                url: r["url"].as_str().unwrap_or("").into(),
                snippet: r["snippet"].as_str().unwrap_or("").into(),
            })
            .collect();
        Some(CachedSearch { provider, results, fetched_at })
    }

    pub fn put_search(&self, key: &str, query: &str, provider: &str, results: &[Hit]) {
        let Ok(db) = self.db.lock() else { return };
        let Ok(json) = serde_json::to_string(results) else { return };
        let _ = db.execute(
            "INSERT OR REPLACE INTO searches (key, query, provider, results, fetched_at) VALUES (?1, ?2, ?3, ?4, ?5)",
            params![key, query, provider, json, now()],
        );
        let _ = db.execute(
            "DELETE FROM searches WHERE key NOT IN (SELECT key FROM searches ORDER BY fetched_at DESC LIMIT ?1)",
            params![MAX_SEARCHES],
        );
    }

    pub fn page(&self, url: &str) -> Option<CachedPage> {
        let db = self.db.lock().ok()?;
        db.query_row("SELECT final_url, content_type, title, text, fetched_at FROM pages WHERE url = ?1", params![url], |r| {
            Ok(CachedPage { final_url: r.get(0)?, content_type: r.get(1)?, title: r.get(2)?, text: r.get(3)?, fetched_at: r.get(4)? })
        })
        .optional()
        .ok()?
    }

    pub fn put_page(&self, url: &str, page: &CachedPage) {
        let Ok(db) = self.db.lock() else { return };
        let text: String = page.text.chars().take(MAX_PAGE_CHARS).collect();
        for key in [url, page.final_url.as_str()] {
            let _ = db.execute(
                "INSERT OR REPLACE INTO pages (url, final_url, content_type, title, text, fetched_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
                params![key, page.final_url, page.content_type, page.title, text, page.fetched_at],
            );
        }
        let _ = db.execute("DELETE FROM pages WHERE url NOT IN (SELECT url FROM pages ORDER BY fetched_at DESC LIMIT ?1)", params![MAX_PAGES]);
    }
}
