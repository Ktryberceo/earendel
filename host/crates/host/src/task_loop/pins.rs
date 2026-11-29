//! What `skill_readiness` reads from `pin-chat-models.py`: the installed plug-in sources it
//! compares and the Arc model settings.
//!
//! `earendel_setup::pin_chat_models` is the port of that script, but `earendel-setup` depends on
//! this crate, so the three readings are written here again, line for line; the test
//! `pins_match_the_setup_port` compares them with the setup crate's (a dev-dependency).

use super::services::SkillPins;
use super::{fail_of_exc, Fail, Res};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

/// `Path.read_text(encoding="utf-8")`: strict UTF-8, universal newlines.
fn read_text(path: &Path) -> Res<String> {
    let data = std::fs::read(path).map_err(|e| Fail::from_io(&e))?;
    let text = std::str::from_utf8(&data).map_err(|e| Fail::new("UnicodeDecodeError", e.to_string()))?;
    Ok(crate::resident_model::io::universal_newlines(text))
}

/// `'\n'.join(line for line in text.split('\n') if not line.startswith(prefixes))`
fn drop_lines(text: &str, prefixes: &[&str]) -> String {
    text.split('\n').filter(|line| !prefixes.iter().any(|p| line.starts_with(p))).collect::<Vec<_>>().join("\n")
}

/// `file_tool_source()`: the `write_file` Open WebUI tool.
pub fn file_tool_source(scripts: &Path) -> Res<String> {
    let developer = read_text(&scripts.join("developer_intent.py"))?;
    let frontend = read_text(&scripts.join("frontend_prototype.py"))?;
    let contract = read_text(&scripts.join("file_contract.py"))?;
    let contract = drop_lines(&contract, &["from frontend_prototype import ", "from developer_intent import "]);
    let writer = read_text(&scripts.join("write_file_tool.py"))?;
    let writer = drop_lines(&writer, &["from file_contract import ", "from frontend_prototype import "]);
    Ok(format!("{developer}\n{frontend}\n{contract}\n{writer}"))
}

/// `budget_source()`: the chat runs this filter by itself. The choice and the calculator go with it.
pub fn budget_source(scripts: &Path, chat_num_ctx: i128) -> Res<String> {
    let developer = read_text(&scripts.join("developer_intent.py"))?;
    let frontend = read_text(&scripts.join("frontend_prototype.py"))?;
    let contract = read_text(&scripts.join("file_contract.py"))?;
    let contract = drop_lines(&contract, &["from frontend_prototype import ", "from developer_intent import "]);
    let calculator = read_text(&scripts.join("calculator.py"))?;
    let rea = read_text(&scripts.join("rea_intent.py"))?;
    let reasoning = read_text(&scripts.join("reasoning.py"))?;
    let budget = read_text(&scripts.join("context_budget.py"))?;
    let budget = budget.replacen("CHAT_NUM_CTX = 262144", &format!("CHAT_NUM_CTX = {chat_num_ctx}"), 1);
    let budget = budget.replacen("ARC_SYSTEM = \"\"", &format!("ARC_SYSTEM = {}", serde_json::to_string(crate::chat_context::ARC_SYSTEM).unwrap_or_default()), 1);
    let budget = budget.replacen("ARC_SYSTEM_EN = \"\"", &format!("ARC_SYSTEM_EN = {}", serde_json::to_string(crate::chat_context::ARC_SYSTEM_EN).unwrap_or_default()), 1);
    let reasoning = reasoning.replacen("from calculator import answer_matches, extract\n", "", 1);
    let reasoning = reasoning.replacen("from file_contract import requested_file, file_instruction, FILE_FAILURE, restrict_text_export\n", "", 1);
    let reasoning = drop_lines(&reasoning, &["from developer_intent import ", "from rea_intent import ", "from file_contract import "]);
    let budget = budget.replacen("from reasoning import _text_of, apply_request, choose\n", "", 1);
    let budget = budget.replacen("from file_contract import requested_file, SKILL_INPUT_ERROR, SKILL_UNAVAILABLE\n", "", 1);
    let budget = drop_lines(&budget, &["from file_contract import ", "from frontend_prototype import ", "from developer_intent import "]);
    Ok(format!("{developer}\n{rea}\n{frontend}\n{contract}\n{calculator}\n{reasoning}\n{budget}"))
}

/// `model_body(model, True, True)['meta']['builtinTools']`
pub fn builtin_tools() -> Value {
    json!({
        "web_search": true, "memory": true, "files": true, "time": true, "user_input": false,
        "knowledge": false, "chats": false, "subagents": false, "image_generation": false,
        "code_interpreter": false, "notes": false, "channels": false, "tasks": false,
        "automations": false, "calendar": false, "notifications": false,
    })
}

/// The pins of the installed scripts folder.
pub struct NativePins {
    pub scripts: PathBuf,
}

impl SkillPins for NativePins {
    fn chat_models(&self) -> Vec<String> {
        crate::chat_agent::CHAT_MODELS.iter().map(|m| m.to_string()).collect()
    }
    fn file_tool_source(&self) -> Res<String> {
        file_tool_source(&self.scripts)
    }
    fn budget_source(&self) -> Res<String> {
        let profile = crate::chat_context::Profile::from_env().map_err(fail_of_exc)?;
        budget_source(&self.scripts, profile.chat_num_ctx)
    }
    fn builtin_tools(&self, _model: &str) -> Res<Value> {
        Ok(builtin_tools())
    }
}
