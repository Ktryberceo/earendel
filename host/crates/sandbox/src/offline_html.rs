//! Package pinned classic scripts when a page leaves the source workspace.
//! The authored bytes, source hashes and editing limits always apply to the compact original.
use std::sync::OnceLock;

use base64::{engine::general_purpose::STANDARD, Engine};
use lol_html::{element, html_content::ContentType, HtmlRewriter, Settings};
use sha2::{Digest, Sha256, Sha384, Sha512};

use crate::WorkspaceError;

pub const AUTHOR_NOTE: &str = "If useful for a 3D page, Earendel supplies the classic Three.js r128 and matching OrbitControls offline. Use <script src=\"earendel:three/r128/three.min.js\"></script>, then <script src=\"earendel:three/r128/OrbitControls.js\"></script> for THREE.OrbitControls.";
const LICENSE: &str = include_str!("../assets/three-r128/LICENSE");
const THREE: &[u8] = include_bytes!("../assets/three-r128/three.min.js");
const CONTROLS: &[u8] = include_bytes!("../assets/three-r128/OrbitControls.js");

struct Script {
    url: String,
    integrity: [String; 3],
}

impl Script {
    fn new(bytes: &[u8]) -> Self {
        Self {
            url: format!("data:text/javascript;base64,{}", STANDARD.encode(bytes)),
            integrity: [
                format!("sha256-{}", STANDARD.encode(Sha256::digest(bytes))),
                format!("sha384-{}", STANDARD.encode(Sha384::digest(bytes))),
                format!("sha512-{}", STANDARD.encode(Sha512::digest(bytes))),
            ],
        }
    }

    fn lookup(url: &str) -> Option<&'static Self> {
        static CORE: OnceLock<Script> = OnceLock::new();
        static ORBIT: OnceLock<Script> = OnceLock::new();
        match url.trim() {
            "earendel:three/r128/three.min.js"
            | "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"
            | "https://unpkg.com/three@0.128.0/build/three.min.js"
            | "https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js" => {
                Some(CORE.get_or_init(|| Self::new(THREE)))
            }
            "earendel:three/r128/OrbitControls.js"
            | "https://unpkg.com/three@0.128.0/examples/js/controls/OrbitControls.js"
            | "https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js" => {
                Some(ORBIT.get_or_init(|| Self::new(CONTROLS)))
            }
            _ => None,
        }
    }

    fn matches_integrity(&self, value: &str) -> bool {
        // SRI selects the strongest recognized algorithm and accepts any matching digest at that strength.
        if value.trim().is_empty() {
            return true;
        }
        for expected in self.integrity.iter().rev() {
            let Some((algo, _)) = expected.split_once('-') else {
                continue;
            };
            if value
                .split_ascii_whitespace()
                .any(|item| item.split_once('-').is_some_and(|(a, _)| a == algo))
            {
                return value.split_ascii_whitespace().any(|item| item == expected);
            }
        }
        false
    }
}

/// A bounded, standalone output, identical to the source if it has no supported dependencies.
pub fn package(path: &str, source: Vec<u8>, limit: usize) -> Result<Vec<u8>, WorkspaceError> {
    if source.len() > limit {
        return Err(WorkspaceError::FileTooLarge);
    }
    let html = path.rsplit_once('.').is_some_and(|(_, ext)| {
        ext.eq_ignore_ascii_case("html") || ext.eq_ignore_ascii_case("htm")
    });
    if !html || !source.windows(5).any(|s| s == b"three") {
        return Ok(source);
    }
    let mut size = source.len();
    let mut changed = false;
    let mut over_limit = false;
    let mut output = Vec::new();
    let settings = Settings::new().append_element_content_handler(element!("script[src]", |el| {
        if el.namespace_uri() != "http://www.w3.org/1999/xhtml" {
            return Ok(());
        }
        let kind = el.get_attribute("type").unwrap_or_default();
        if !matches!(
            kind.trim().to_ascii_lowercase().as_str(),
            "" | "text/javascript" | "application/javascript"
        ) {
            return Ok(());
        }
        let src = el.get_attribute("src").unwrap_or_default();
        let Some(script) = Script::lookup(&src) else {
            return Ok(());
        };
        if el
            .get_attribute("integrity")
            .is_some_and(|v| !script.matches_integrity(&v))
        {
            return Ok(());
        }
        size = size.saturating_add(script.url.len() - src.trim().len());
        if !changed {
            size = size.saturating_add(LICENSE.len() + 9);
        }
        if size > limit {
            over_limit = true;
            return Err("packaged HTML exceeds the delivery limit".into());
        }
        if !changed {
            el.before(&format!("<!-- {LICENSE} -->"), ContentType::Html);
        }
        changed = true;
        // A data URL retains the actual JS bytes (including for SRI), async/defer order,
        // nonce, and browser CSP enforcement. JS cannot escape into the enclosing markup.
        el.set_attribute("src", &script.url)?;
        Ok(())
    }));
    let mut sink_overflow = false;
    let mut rewriter = HtmlRewriter::new(settings, |chunk: &[u8]| {
        if output.len().saturating_add(chunk.len()) > limit {
            sink_overflow = true;
        } else if !sink_overflow {
            output.extend_from_slice(chunk);
        }
    });
    let result = rewriter.write(&source).and_then(|()| rewriter.end());
    if over_limit || sink_overflow {
        return Err(WorkspaceError::FileTooLarge);
    }
    if result.is_err() || !changed {
        return Ok(source);
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    const PIN: &str = "https://unpkg.com/three@0.128.0/build/three.min.js";

    #[test]
    fn matches_only_the_pinned_classic_script_element() {
        for html in [
            format!("<!-- <script src='{PIN}'></script> -->"),
            format!("<script>const x = '<script src=\"{PIN}\">';</script>"),
            format!("<textarea><script src='{PIN}'></script></textarea>"),
            format!("<script type=module src='{PIN}'></script>"),
            format!("<script integrity=sha512-incorrect src='{PIN}'></script>"),
            "<script src='https://unpkg.com/three@0.129.0/build/three.min.js'></script>".into(),
            "<script src='three.min.js'></script>".into(),
        ] {
            assert_eq!(
                package("a.html", html.as_bytes().to_vec(), 200).unwrap(),
                html.as_bytes()
            );
        }
        let integrity = format!("sha256-{}", STANDARD.encode(Sha256::digest(THREE)));
        let html =
            format!("<script defer nonce='abc' src='{PIN}' integrity='{integrity}'></script>");
        let output = package("nested/page.HTM", html.as_bytes().to_vec(), 2_000_000).unwrap();
        let page = std::str::from_utf8(&output).unwrap();
        assert!(
            page.contains(&integrity)
                && page.contains("defer")
                && page.contains("nonce=")
                && page.contains("data:text/javascript;base64,")
        );
        assert_eq!(package("a.htm", output.clone(), 2_000_000).unwrap(), output);
        assert!(matches!(
            package("a.html", html.into_bytes(), 2000),
            Err(WorkspaceError::FileTooLarge)
        ));
    }
}
