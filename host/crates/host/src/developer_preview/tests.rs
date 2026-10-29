//! Unit checks of the pure parts; the behaviour is proven by the unchanged Python tests through
//! `earendel-preview-helper` and the byte differential (`tests/rust_port/preview/`).

use super::*;

#[test]
fn paths_like_python() {
    let ok = |target: &str| preview_path(target).unwrap();
    assert_eq!(ok("/"), ("index.html".into(), "/index.html".into()));
    assert_eq!(ok("/?a=1"), ("index.html".into(), "/index.html?a=1".into()));
    assert_eq!(ok("/api/items?limit=2"), ("api/items".into(), "/api/items?limit=2".into()));
    assert_eq!(ok("/%61pp.js#"), ("app.js".into(), "/app.js".into()));
    for bad in ["/../index.html", "/%2e%2e/index.html", "/%252e%252e/index.html", "/a%5cb", "/%00.html", "/x#frag", "relative", "/%ff", "/.env"] {
        assert!(preview_path(bad).is_err(), "{bad}");
    }
    assert!(preview_path(&format!("/{}", "a".repeat(2048))).is_err());
}

#[test]
fn content_types_like_python() {
    assert!(valid_content_type("application/json; charset=utf-8"));
    assert!(!valid_content_type(""));
    assert!(!valid_content_type("text/html\r\nX: y"));
    assert!(!valid_content_type(&"a".repeat(257)));
    assert_eq!(content_type_of("dir/A.HTML"), Some("text/html; charset=utf-8"));
    assert_eq!(content_type_of("a."), None);
}
