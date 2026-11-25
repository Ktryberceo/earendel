//! What the chat's model selector shows for each model: a short name, the provider's icon and the
//! groups it is found by (t3code-inspired selector, output/t3code-design/proposta.md).
//!
//! The icons are tiles drawn for Earendel (packaging/provider-icons/*.svg, made into PNG by
//! scripts/make-provider-icons.sh): OpenAI's (also ChatGPT's) and Anthropic's carry their official
//! logos, unmodified (founder decision 2026-11-25, packaging/provider-icons/SOURCES.md); xAI keeps a
//! monogram until an official file is recorded there. A cloud icon carries a small cloud: the
//! messages of that chat leave the Mac. Open WebUI 0.11.4 serves a model's `data:` image only as a
//! raster type (routers/models.py, `profile/image`), so they are PNG.

use crate::chat_commands::b64encode;

const ARC: &[u8] = include_bytes!("../assets/provider-icons/arc.png");
const ANTHROPIC: &[u8] = include_bytes!("../assets/provider-icons/anthropic.png");
const OPENAI: &[u8] = include_bytes!("../assets/provider-icons/openai.png");
const XAI: &[u8] = include_bytes!("../assets/provider-icons/xai.png");
const CUSTOM: &[u8] = include_bytes!("../assets/provider-icons/custom.png");

/// The selector group of Arc's own models.
pub const LOCAL_GROUP: &str = "Sul Mac";
/// The selector group of the cloud models.
pub const CLOUD_GROUP: &str = "Nel cloud";
/// The group of the models of the person's ChatGPT plan (ai/chatgpt-signin).
pub const CLOUD_PLAN_GROUP: &str = "Nel cloud · ChatGPT";

/// The provider family of a model name: `cloud/<family>/<id>` (engine cloud/mod.rs), else `arc`.
pub fn family_of(name: &str) -> &str {
    name.strip_prefix("cloud/").and_then(|rest| rest.split('/').next()).filter(|f| !f.is_empty()).unwrap_or("arc")
}

/// The provider's name as the selector writes it (its tag, the search of its icon in the rail).
pub fn provider_label(family: &str) -> &'static str {
    match family {
        "anthropic" => "Anthropic",
        "openai" => "OpenAI",
        "xai" => "xAI",
        "chatgpt" => "ChatGPT",
        "custom" => "Endpoint",
        "arc" => "Arc",
        // A provider the engine adds later: the generic name until it gets its own.
        _ => "Endpoint",
    }
}

/// The icon's PNG: the ChatGPT plan shares OpenAI's; an unknown provider gets the endpoint's.
pub fn icon_png(family: &str) -> &'static [u8] {
    match family {
        "arc" => ARC,
        "anthropic" => ANTHROPIC,
        "openai" | "chatgpt" => OPENAI,
        "xai" => XAI,
        _ => CUSTOM,
    }
}

/// The icon as a model's `meta.profile_image_url`.
pub fn icon_data_url(family: &str) -> String {
    format!("data:image/png;base64,{}", b64encode(icon_png(family)))
}

/// The selector's tags of a cloud model: its group, then its provider (the rail searches by it).
pub fn cloud_tags(family: &str) -> [&'static str; 2] {
    [if family == "chatgpt" { CLOUD_PLAN_GROUP } else { CLOUD_GROUP }, provider_label(family)]
}

#[cfg(test)]
mod tests {
    use super::*;

    const PNG: &[u8] = b"\x89PNG\r\n\x1a\n";

    #[test]
    fn every_provider_has_a_png_icon_of_its_own() {
        for family in ["arc", "anthropic", "openai", "xai", "custom"] {
            assert!(icon_png(family).starts_with(PNG), "{family}");
            assert!(icon_data_url(family).starts_with("data:image/png;base64,iVBORw0KGgo"), "{family}");
        }
        assert_eq!(icon_png("chatgpt"), icon_png("openai"), "the plan is OpenAI's");
        assert_eq!(icon_png("mistral"), icon_png("custom"), "an unknown provider: the generic one");
        let distinct: std::collections::HashSet<&[u8]> = ["arc", "anthropic", "openai", "xai", "custom"].iter().map(|f| icon_png(f)).collect();
        assert_eq!(distinct.len(), 5);
    }

    #[test]
    fn a_model_name_tells_its_family_and_group() {
        assert_eq!(family_of("cloud/anthropic/claude-opus-5-5"), "anthropic");
        assert_eq!(family_of("cloud/chatgpt/gpt-6.1-terra"), "chatgpt");
        assert_eq!(family_of("qwen3.8:27b"), "arc");
        assert_eq!(family_of("cloud//x"), "arc");
        assert_eq!(cloud_tags("anthropic"), ["Nel cloud", "Anthropic"]);
        assert_eq!(cloud_tags("chatgpt"), ["Nel cloud · ChatGPT", "ChatGPT"]);
        assert_eq!(cloud_tags("custom"), ["Nel cloud", "Endpoint"]);
    }
}
