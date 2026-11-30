//! The chat's session made on this Mac, without the password: `earendel-setup session-token`.
//!
//! Open WebUI (0.11.4, `utils/auth.py` `create_token`/`decode_token`) signs its sessions with
//! HS256 and `WEBUI_SECRET_KEY`, the payload `{"id": <user id>, "exp", "jti", "iat"}`; with no
//! Redis (the chat Earendel runs) every such token is valid until `exp`. The native chat reads that
//! key from Application Support/Earendel/.env and keeps its accounts in `open-webui/webui.db`,
//! both this Mac's own files: the app and setup make the session of the account `.env` names
//! from them. A password changed in the chat no longer locks the app out of its own chat (the
//! sign-in with `.env`'s first-run password is still tried first).

use ring::hmac;
use std::path::Path;

/// Open WebUI's own default (`JWT_EXPIRES_IN`, 4 weeks).
pub const LIFETIME_S: i64 = 28 * 86_400;

fn base64url(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let n = (u32::from(chunk[0]) << 16) | (u32::from(*chunk.get(1).unwrap_or(&0)) << 8) | u32::from(*chunk.get(2).unwrap_or(&0));
        for i in 0..=chunk.len() {
            out.push(TABLE[((n >> (18 - 6 * i)) & 63) as usize] as char);
        }
    }
    out
}

/// An HS256 JWT of `header` and `payload` (their JSON bytes as given).
pub fn sign(header: &[u8], payload: &[u8], secret: &[u8]) -> String {
    let unsigned = format!("{}.{}", base64url(header), base64url(payload));
    let key = hmac::Key::new(hmac::HMAC_SHA256, secret);
    format!("{unsigned}.{}", base64url(hmac::sign(&key, unsigned.as_bytes()).as_ref()))
}

fn dotenv(path: &Path) -> Result<Vec<(String, String)>, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
    Ok(text
        .lines()
        .filter(|l| !l.trim().is_empty() && !l.trim_start().starts_with('#'))
        .filter_map(|l| l.split_once('=').map(|(k, v)| (k.trim().to_string(), v.to_string())))
        .collect())
}

/// The id of the account `email` names in the chat's database, else its first admin.
fn account(chat_db: &Path, email: &str) -> Result<String, String> {
    let db = rusqlite::Connection::open_with_flags(chat_db, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|e| format!("{}: {e}", chat_db.display()))?;
    db.busy_timeout(std::time::Duration::from_secs(10)).map_err(|e| e.to_string())?;
    let by_email = db.query_row("SELECT id FROM user WHERE lower(email) = lower(?1)", [email], |r| r.get::<_, String>(0));
    match by_email {
        Ok(id) => Ok(id),
        Err(rusqlite::Error::QueryReturnedNoRows) => db
            .query_row("SELECT id FROM user WHERE role = 'admin' ORDER BY created_at LIMIT 1", [], |r| r.get::<_, String>(0))
            .map_err(|_| "la chat non ha ancora un account".to_string()),
        Err(e) => Err(format!("{}: {e}", chat_db.display())),
    }
}

/// The session token of the account `.env` (`env_file`) names in `chat_db`, valid from `now` for
/// [`LIFETIME_S`]; `jti` is its own id.
pub fn mint(env_file: &Path, chat_db: &Path, now: i64, jti: &str) -> Result<String, String> {
    let values = dotenv(env_file)?;
    let get = |k: &str| values.iter().rev().find(|(key, _)| key == k).map(|(_, v)| v.clone()).unwrap_or_default();
    let secret = get("WEBUI_SECRET_KEY");
    if secret.is_empty() {
        return Err(format!("{}: WEBUI_SECRET_KEY missing", env_file.display()));
    }
    let id = account(chat_db, &get("WEBUI_ADMIN_EMAIL"))?;
    let payload = serde_json::json!({"id": id, "exp": now + LIFETIME_S, "jti": jti, "iat": now});
    Ok(sign(br#"{"alg":"HS256","typ":"JWT"}"#, payload.to_string().as_bytes(), secret.as_bytes()))
}

/// [`mint`] now, with a fresh id.
pub fn mint_now(env_file: &Path, chat_db: &Path) -> Result<String, String> {
    let now = unsafe { libc::time(std::ptr::null_mut()) };
    mint(env_file, chat_db, now, &earendel_host::resident_model::io::uuid4_hex())
}

/// `earendel-setup session-token`: the token on stdout, from `$EARENDEL_ROOT` (else Application
/// Support/Earendel) `.env` and `open-webui/webui.db`; exit 1 with the reason when it cannot.
pub fn cli() -> i32 {
    let root = std::env::var_os("EARENDEL_ROOT")
        .filter(|r| !r.is_empty())
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join("Library/Application Support/Earendel"));
    match mint_now(&root.join(".env"), &root.join("open-webui/webui.db")) {
        Ok(token) => {
            println!("{token}");
            0
        }
        Err(message) => {
            eprintln!("{message}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The HS256 example every JWT library checks against (jwt.io).
    #[test]
    fn signs_the_reference_token() {
        let token = sign(br#"{"alg":"HS256","typ":"JWT"}"#, br#"{"sub":"1234567890","name":"John Doe","iat":1516239022}"#, b"your-256-bit-secret");
        assert_eq!(token, "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c");
        assert_eq!(base64url(b"a"), "YQ");
        assert_eq!(base64url(b"ab"), "YWI");
        assert_eq!(base64url(b"\xfb\xff"), "-_8");
    }

    fn chat(temp: &Path, env: &str, users: &[(&str, &str, &str, i64)]) -> (std::path::PathBuf, std::path::PathBuf) {
        std::fs::create_dir_all(temp.join("open-webui")).unwrap();
        std::fs::write(temp.join(".env"), env).unwrap();
        let db_path = temp.join("open-webui/webui.db");
        let db = rusqlite::Connection::open(&db_path).unwrap();
        db.execute_batch("CREATE TABLE user (id TEXT PRIMARY KEY, email TEXT, role TEXT, name TEXT, created_at INTEGER);").unwrap();
        for (id, email, role, at) in users {
            db.execute("INSERT INTO user VALUES (?1, ?2, ?3, 'x', ?4)", rusqlite::params![id, email, role, at]).unwrap();
        }
        (temp.join(".env"), db_path)
    }

    fn payload(token: &str) -> serde_json::Value {
        let middle = token.split('.').nth(1).unwrap();
        let mut bits = 0u32;
        let mut count = 0;
        let mut bytes = Vec::new();
        for c in middle.bytes() {
            let v = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".iter().position(|x| *x == c).unwrap() as u32;
            bits = (bits << 6) | v;
            count += 6;
            if count >= 8 {
                count -= 8;
                bytes.push((bits >> count) as u8);
                bits &= (1 << count) - 1;
            }
        }
        serde_json::from_slice(&bytes).unwrap()
    }

    /// The session of the account .env names, signed with .env's key, as Open WebUI's own sign-in
    /// would make it; another key's signature differs.
    #[test]
    fn mints_the_session_of_the_account_env_names() {
        let temp = crate::testing::TempDir::new("session");
        let (env, db) = chat(temp.path(), "WEBUI_SECRET_KEY=k3y=x\nWEBUI_ADMIN_EMAIL=Alias@earendel.local\nWEBUI_ADMIN_PASSWORD=changed-in-the-chat\n",
                             &[("u-admin", "first@earendel.local", "admin", 1), ("u-alias", "alias@earendel.local", "admin", 2)]);
        let token = mint(&env, &db, 1_700_000_000, "j1").unwrap();
        assert_eq!(payload(&token), serde_json::json!({"id": "u-alias", "exp": 1_700_000_000 + LIFETIME_S, "jti": "j1", "iat": 1_700_000_000}));
        let unsigned = token.rsplit_once('.').unwrap().0;
        let expected = sign(br#"{"alg":"HS256","typ":"JWT"}"#, payload(&token).to_string().as_bytes(), b"k3y=x");
        assert_eq!(token, expected);
        assert!(token.starts_with(unsigned));
        assert_ne!(token, sign(br#"{"alg":"HS256","typ":"JWT"}"#, payload(&token).to_string().as_bytes(), b"other"));
    }

    #[test]
    fn an_email_the_chat_does_not_know_takes_its_first_admin_and_no_account_is_said() {
        let temp = crate::testing::TempDir::new("session-admin");
        let (env, db) = chat(temp.path(), "WEBUI_SECRET_KEY=k\nWEBUI_ADMIN_EMAIL=renamed@earendel.local\n",
                             &[("u-user", "a@x", "user", 0), ("u-old", "b@x", "admin", 1), ("u-new", "c@x", "admin", 5)]);
        assert_eq!(payload(&mint(&env, &db, 10, "j").unwrap())["id"], "u-old");
        let empty = crate::testing::TempDir::new("session-empty");
        let (env, db) = chat(empty.path(), "WEBUI_SECRET_KEY=k\nWEBUI_ADMIN_EMAIL=a@x\n", &[]);
        assert_eq!(mint(&env, &db, 10, "j").unwrap_err(), "la chat non ha ancora un account");
        let no_key = crate::testing::TempDir::new("session-no-key");
        let (env, db) = chat(no_key.path(), "WEBUI_ADMIN_EMAIL=a@x\n", &[]);
        assert!(mint(&env, &db, 10, "j").unwrap_err().contains("WEBUI_SECRET_KEY missing"));
    }
}
