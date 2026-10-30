//! OAuth 2.1 as the MCP authorization spec (2025-06-18) asks of a client: protected-resource
//! metadata (RFC 9728) names the authorization server, whose metadata (RFC 8414) gives the
//! endpoints; Earendel registers itself where the server offers it (RFC 7591, a public client
//! with no secret), sends PKCE (S256) and the `resource` (RFC 8707) in both the authorization and
//! the token request, and refreshes only at the token endpoint that issued the credential.
//!
//! The redirect is the host's callback on loopback; the person's browser carries the code there.

use earendel_web::http::{send, Request};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::io::Read;
use std::time::Duration;

const TIMEOUT: Duration = Duration::from_secs(20);
const MAX_BODY: usize = 256 * 1024;
/// A credential this close to its expiry is refreshed before use.
const EXPIRY_MARGIN_S: f64 = 60.0;

#[derive(Debug, Clone, PartialEq)]
pub struct Endpoints {
    pub issuer: String,
    pub authorization: String,
    pub token: String,
    pub registration: Option<String>,
}

/// Base64url without padding (RFC 4648 §5), as PKCE and random tokens use it.
pub fn base64url(bytes: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut out = String::with_capacity(bytes.len() * 4 / 3 + 3);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (u32::from(b[0]) << 16) | (u32::from(b[1]) << 8) | u32::from(b[2]);
        let digits = chunk.len() + 1;
        for i in 0..digits {
            out.push(ALPHABET[((n >> (18 - 6 * i)) & 63) as usize] as char);
        }
    }
    out
}

fn random_bytes(count: usize) -> Vec<u8> {
    let mut bytes = vec![0u8; count];
    let read = std::fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut bytes));
    assert!(read.is_ok(), "/dev/urandom must be readable");
    bytes
}

/// `count` random bytes as base64url (state, pending ids).
pub fn random_token(count: usize) -> String {
    base64url(&random_bytes(count))
}

/// A PKCE code verifier: 32 random bytes, 43 characters.
pub fn verifier() -> String {
    random_token(32)
}

/// `S256(verifier)`.
pub fn challenge(verifier: &str) -> String {
    base64url(&Sha256::digest(verifier.as_bytes()))
}

fn get_json(url: &str, public_only: bool) -> Result<Value, String> {
    let request = Request::get(url).header("Accept", "application/json");
    let response = send(&request, TIMEOUT, MAX_BODY, public_only).map_err(|e| e.describe())?;
    if response.status != 200 {
        return Err(format!("HTTP {}", response.status));
    }
    serde_json::from_slice::<Value>(&response.body).map_err(|_| "not JSON".to_string())
}

fn origin_and_path(url: &str) -> Result<(String, String), String> {
    let parsed = url::Url::parse(url).map_err(|e| e.to_string())?;
    let host = parsed.host_str().ok_or("no host")?;
    let origin = match parsed.port() {
        Some(port) => format!("{}://{host}:{port}", parsed.scheme()),
        None => format!("{}://{host}", parsed.scheme()),
    };
    Ok((origin, parsed.path().trim_end_matches('/').to_string()))
}

/// The authorization server of an MCP server at `resource`, and its endpoints.
pub fn discover(resource: &str, public_only: bool) -> Result<Endpoints, String> {
    let (origin, path) = origin_and_path(resource)?;
    let mut issuer = origin.clone();
    for candidate in [format!("{origin}/.well-known/oauth-protected-resource{path}"), format!("{origin}/.well-known/oauth-protected-resource")] {
        if let Ok(metadata) = get_json(&candidate, public_only) {
            if let Some(server) = metadata.get("authorization_servers").and_then(Value::as_array).and_then(|a| a.first()).and_then(Value::as_str) {
                issuer = server.trim_end_matches('/').to_string();
            }
            break;
        }
    }
    let (as_origin, as_path) = origin_and_path(&issuer)?;
    let candidates = [
        format!("{as_origin}/.well-known/oauth-authorization-server{as_path}"),
        format!("{as_origin}/.well-known/openid-configuration{as_path}"),
        format!("{issuer}/.well-known/openid-configuration"),
    ];
    let mut last = String::new();
    for candidate in candidates {
        match get_json(&candidate, public_only) {
            Ok(metadata) => return endpoints_of(&issuer, &metadata, public_only),
            Err(e) => last = e,
        }
    }
    Err(format!("no authorization server metadata ({last})"))
}

/// Endpoints from RFC 8414 metadata; PKCE S256 must be offered when methods are listed. For a real
/// service (`secure`) every endpoint is https: the person's browser is sent to the first, the code
/// and the tokens travel to the others.
pub fn endpoints_of(issuer: &str, metadata: &Value, secure: bool) -> Result<Endpoints, String> {
    let field = |k: &str| metadata.get(k).and_then(Value::as_str).map(str::to_string);
    if secure {
        for key in ["authorization_endpoint", "token_endpoint", "registration_endpoint"] {
            if field(key).is_some_and(|url| !url.starts_with("https://")) {
                return Err(format!("{key} is not https"));
            }
        }
    }
    if let Some(methods) = metadata.get("code_challenge_methods_supported").and_then(Value::as_array) {
        if !methods.iter().any(|m| m.as_str() == Some("S256")) {
            return Err("the server does not offer PKCE S256".into());
        }
    }
    Ok(Endpoints {
        issuer: field("issuer").unwrap_or_else(|| issuer.to_string()),
        authorization: field("authorization_endpoint").ok_or("no authorization_endpoint")?,
        token: field("token_endpoint").ok_or("no token_endpoint")?,
        registration: field("registration_endpoint"),
    })
}

/// Dynamic client registration: Earendel as a public client (PKCE, no secret).
pub fn register(endpoints: &Endpoints, redirect: &str, public_only: bool) -> Result<String, String> {
    let url = endpoints.registration.as_deref().ok_or("the server offers no client registration")?;
    let request = Request {
        method: "POST",
        url: url.to_string(),
        headers: vec![("Accept".into(), "application/json".into())],
        form: None,
        json: Some(json!({
            "client_name": "Earendel",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        })),
    };
    let response = send(&request, TIMEOUT, MAX_BODY, public_only).map_err(|e| e.describe())?;
    if !(200..300).contains(&response.status) {
        return Err(format!("HTTP {}", response.status));
    }
    let value: Value = serde_json::from_slice(&response.body).map_err(|_| "not JSON".to_string())?;
    value.get("client_id").and_then(Value::as_str).map(str::to_string).ok_or_else(|| "no client_id".to_string())
}

/// The page the person's browser opens.
pub fn authorize_url(endpoints: &Endpoints, client_id: &str, redirect: &str, challenge: &str, state: &str, resource: &str) -> String {
    let query: String = url::form_urlencoded::Serializer::new(String::new())
        .append_pair("response_type", "code")
        .append_pair("client_id", client_id)
        .append_pair("redirect_uri", redirect)
        .append_pair("code_challenge", challenge)
        .append_pair("code_challenge_method", "S256")
        .append_pair("state", state)
        .append_pair("resource", resource)
        .finish();
    let separator = if endpoints.authorization.contains('?') { '&' } else { '?' };
    format!("{}{separator}{query}", endpoints.authorization)
}

fn token_request(token_endpoint: &str, form: Vec<(String, String)>, public_only: bool) -> Result<Value, String> {
    let request = Request {
        method: "POST",
        url: token_endpoint.to_string(),
        headers: vec![("Accept".into(), "application/json".into())],
        form: Some(form),
        json: None,
    };
    let response = send(&request, TIMEOUT, MAX_BODY, public_only).map_err(|e| e.describe())?;
    let value: Value = serde_json::from_slice(&response.body).unwrap_or(Value::Null);
    if response.status != 200 {
        let error = value.get("error").and_then(Value::as_str).unwrap_or("");
        return Err(format!("HTTP {} {error}", response.status).trim().to_string());
    }
    if value.get("access_token").and_then(Value::as_str).is_none_or(str::is_empty) {
        return Err("no access_token".into());
    }
    Ok(value)
}

/// What the Keychain keeps: the tokens and where to refresh them.
fn credential_of(answer: &Value, token_endpoint: &str, client_id: &str, resource: &str, previous_refresh: Option<&str>, now: f64) -> Value {
    let mut credential = json!({
        "access_token": answer.get("access_token"),
        "token_endpoint": token_endpoint,
        "client_id": client_id,
        "resource": resource,
    });
    let refresh = answer.get("refresh_token").and_then(Value::as_str).or(previous_refresh);
    if let Some(refresh) = refresh {
        credential["refresh_token"] = json!(refresh);
    }
    if let Some(seconds) = answer.get("expires_in").and_then(Value::as_f64) {
        credential["expires_at"] = json!(now + seconds);
    }
    credential
}

/// The authorization code for a credential.
pub fn exchange_code(token_endpoint: &str, client_id: &str, code: &str, verifier: &str, redirect: &str, resource: &str, public_only: bool) -> Result<Value, String> {
    let form = vec![
        ("grant_type".to_string(), "authorization_code".to_string()),
        ("code".into(), code.into()),
        ("redirect_uri".into(), redirect.into()),
        ("client_id".into(), client_id.into()),
        ("code_verifier".into(), verifier.into()),
        ("resource".into(), resource.into()),
    ];
    let answer = token_request(token_endpoint, form, public_only)?;
    Ok(credential_of(&answer, token_endpoint, client_id, resource, None, super::now_s()))
}

/// Whether the access token expires within the margin.
pub fn expired(credential: &Value, now: f64) -> bool {
    credential.get("expires_at").and_then(Value::as_f64).is_some_and(|at| at - EXPIRY_MARGIN_S <= now)
}

/// A new credential from the refresh token. A server may rotate the refresh token; when it does
/// not send one, the old one is kept.
pub fn refresh(credential: &Value, public_only: bool) -> Result<Value, String> {
    let field = |k: &str| credential.get(k).and_then(Value::as_str).unwrap_or("").to_string();
    let (refresh_token, token_endpoint, client_id, resource) = (field("refresh_token"), field("token_endpoint"), field("client_id"), field("resource"));
    if refresh_token.is_empty() || token_endpoint.is_empty() {
        return Err("no refresh token".into());
    }
    let form = vec![
        ("grant_type".to_string(), "refresh_token".to_string()),
        ("refresh_token".into(), refresh_token.clone()),
        ("client_id".into(), client_id.clone()),
        ("resource".into(), resource.clone()),
    ];
    let answer = token_request(&token_endpoint, form, public_only)?;
    Ok(credential_of(&answer, &token_endpoint, &client_id, &resource, Some(&refresh_token), super::now_s()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64url_matches_rfc_4648() {
        assert_eq!(base64url(b""), "");
        assert_eq!(base64url(b"f"), "Zg");
        assert_eq!(base64url(b"fo"), "Zm8");
        assert_eq!(base64url(b"foo"), "Zm9v");
        assert_eq!(base64url(b"foob"), "Zm9vYg");
        assert_eq!(base64url(&[0xfb, 0xff]), "-_8");
    }

    /// RFC 7636 appendix B.
    #[test]
    fn the_pkce_challenge_is_rfc_7636s() {
        assert_eq!(challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"), "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
        let v = verifier();
        assert_eq!(v.len(), 43);
        assert_ne!(v, verifier());
    }

    #[test]
    fn the_authorization_url_carries_pkce_state_and_resource() {
        let endpoints = Endpoints { issuer: "https://a".into(), authorization: "https://a/authorize".into(), token: "https://a/token".into(), registration: None };
        let link = authorize_url(&endpoints, "c1", "http://127.0.0.1:47321/earendel/connectors/callback", "ch", "st", "https://mcp.example/mcp");
        let parsed = url::Url::parse(&link).unwrap();
        let pairs: Vec<(String, String)> = parsed.query_pairs().into_owned().collect();
        let get = |k: &str| pairs.iter().find(|(n, _)| n == k).map(|(_, v)| v.as_str());
        assert_eq!(get("code_challenge_method"), Some("S256"));
        assert_eq!(get("code_challenge"), Some("ch"));
        assert_eq!(get("state"), Some("st"));
        assert_eq!(get("resource"), Some("https://mcp.example/mcp"));
        assert_eq!(get("redirect_uri"), Some("http://127.0.0.1:47321/earendel/connectors/callback"));
    }

    #[test]
    fn metadata_without_s256_is_refused() {
        let plain = json!({"authorization_endpoint": "https://a/auth", "token_endpoint": "https://a/token", "code_challenge_methods_supported": ["plain"]});
        assert!(endpoints_of("https://a", &plain, true).is_err());
        let good = json!({"issuer": "https://a", "authorization_endpoint": "https://a/auth", "token_endpoint": "https://a/token"});
        assert_eq!(endpoints_of("https://a", &good, true).unwrap().token, "https://a/token");
        let downgraded = json!({"authorization_endpoint": "http://a/auth", "token_endpoint": "https://a/token"});
        assert_eq!(endpoints_of("https://a", &downgraded, true).unwrap_err(), "authorization_endpoint is not https");
        let file = json!({"authorization_endpoint": "https://a/auth", "token_endpoint": "https://a/token", "registration_endpoint": "file:///etc"});
        assert!(endpoints_of("https://a", &file, true).is_err());
    }

    #[test]
    fn expiry_has_a_margin_and_a_credential_without_one_never_expires() {
        assert!(expired(&json!({"expires_at": 1000.0}), 950.0));
        assert!(!expired(&json!({"expires_at": 1000.0}), 900.0));
        assert!(!expired(&json!({"access_token": "t"}), 1e12));
    }

    #[test]
    fn a_refresh_without_a_new_refresh_token_keeps_the_old_one() {
        let credential = credential_of(&json!({"access_token": "a2", "expires_in": 3600}), "https://a/token", "c1", "https://r", Some("r1"), 100.0);
        assert_eq!(credential["refresh_token"], json!("r1"));
        assert_eq!(credential["expires_at"], json!(3700.0));
        let rotated = credential_of(&json!({"access_token": "a3", "refresh_token": "r2"}), "https://a/token", "c1", "https://r", Some("r1"), 100.0);
        assert_eq!(rotated["refresh_token"], json!("r2"));
    }
}
