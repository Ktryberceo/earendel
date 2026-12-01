//! The developer job contract crosses HTTP, journals and plugin boundaries. Keep the original
//! ordered JSON so extension fields, missing fields and legacy value types survive a round trip.

use crate::developer_context::pyobj;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Value;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Runtime {
    Rust,
    Node,
    Python,
    Shell,
    Other,
}

impl Runtime {
    pub fn from_name(name: &str) -> Self {
        match name {
            "rust" => Self::Rust,
            "node" => Self::Node,
            "python" => Self::Python,
            "shell" => Self::Shell,
            _ => Self::Other,
        }
    }
}

/// A snapshot of the immutable job inputs. The runtime is decoded once; its original spelling
/// remains in the wire value, including names a newer client introduces.
#[derive(Clone, Debug, Serialize)]
#[serde(transparent)]
pub struct Contract {
    wire: Value,
    #[serde(skip)]
    runtime: Option<Runtime>,
    #[serde(skip)]
    continues: bool,
    #[serde(skip)]
    needs_launch: bool,
    #[serde(skip)]
    clarified: bool,
}

impl From<Value> for Contract {
    fn from(wire: Value) -> Self {
        let fields = wire.as_object().filter(|_| pyobj::kind(&wire).is_none());
        let field = |key: Field| fields.and_then(|m| m.get(key.name()));
        let runtime = field(Field::Runtime).and_then(Value::as_str).map(Runtime::from_name);
        let continues = field(Field::Continues).is_some_and(pyobj::truthy);
        let needs_launch = field(Field::NeedsLaunch).is_some_and(pyobj::truthy);
        let clarified = field(Field::Clarified).is_some_and(pyobj::truthy);
        Self { wire, runtime, continues, needs_launch, clarified }
    }
}

impl<'de> Deserialize<'de> for Contract {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        Value::deserialize(deserializer).map(Self::from)
    }
}

impl Contract {
    pub fn runtime(&self) -> Option<Runtime> {
        self.runtime
    }

    pub fn continues(&self) -> bool {
        self.continues
    }

    pub fn needs_launch(&self) -> bool {
        self.needs_launch
    }

    pub fn clarified(&self) -> bool {
        self.clarified
    }

    pub fn as_value(&self) -> &Value {
        &self.wire
    }

    pub fn into_value(self) -> Value {
        self.wire
    }

    pub fn request(&self) -> Option<&str> {
        self.field(Field::Request).as_str()
    }

    pub fn static_format(&self) -> Option<&str> {
        self.field(Field::StaticFormat).as_str()
    }

    pub fn needs_migration(&self) -> bool {
        self.field(Field::NeedsMigration).as_bool() == Some(true)
    }

    pub fn source_readonly(&self) -> bool {
        self.field(Field::SourceReadonly).as_bool() == Some(true)
    }

    /// Missing and tagged non-dictionary inputs have no field, as in the job's dictionary lookup.
    pub fn optional(&self, field: Field) -> Option<&Value> {
        if pyobj::kind(&self.wire).is_some() {
            return None;
        }
        self.wire.get(field.name())
    }

    pub fn field(&self, field: Field) -> &Value {
        self.optional(field).unwrap_or(&Value::Null)
    }
}

macro_rules! contract_fields {
    ($($field:ident => $name:literal),+ $(,)?) => {
        /// Known keys shared by the job and the lower-level wire adapters. Each adapter retains
        /// its own missing-key, reference-resolution and dictionary error behaviour.
        #[derive(Clone, Copy, Debug, Eq, PartialEq)]
        pub enum Field { $($field),+ }

        impl Field {
            pub const fn name(self) -> &'static str {
                match self { $(Self::$field => $name),+ }
            }
        }
    };
}

impl Field {
    pub(crate) fn insert(self, object: &mut serde_json::Map<String, Value>, value: Value) {
        object.insert(self.name().into(), value);
    }
}

contract_fields! {
    AssistantMessageId => "assistant_message_id",
    CargoRun => "cargo_run",
    Clarified => "clarified",
    Continues => "continues",
    ExportDesktop => "export_desktop",
    Help => "help",
    LimitS => "limit_s",
    NeedsBuild => "needs_build",
    NeedsLaunch => "needs_launch",
    NeedsMigration => "needs_migration",
    OpenTerminal => "open_terminal",
    Prerequisites => "prerequisites",
    ProjectSlug => "project_slug",
    Request => "request",
    RequestSha256 => "request_sha256",
    ResumeContext => "resume_context",
    Role => "role",
    RunOnly => "run_only",
    Runtime => "runtime",
    SkillError => "skill_error",
    SkillId => "skill_id",
    SkillVersion => "skill_version",
    SourceReadonly => "source_readonly",
    StaticFormat => "static_format",
    Thinking => "thinking",
    WindowApp => "window_app",
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn flags_decode_once_and_keep_legacy_truth_values() {
        for (value, expected) in [
            (Value::Null, false), (json!(false), false), (json!(0.0), false),
            (json!("0"), true), (json!(""), false), (json!([]), false),
            (json!([false]), true), (json!({}), false),
            (json!({(pyobj::PY): "tuple", "items": []}), false),
            (json!({(pyobj::PY): "bytes", "hex": "00"}), true),
        ] {
            let wire = json!({"continues": value, "needs_launch": value, "clarified": value});
            let input = Contract::from(wire.clone());
            assert_eq!([input.continues(), input.needs_launch(), input.clarified()], [expected; 3]);
            assert_eq!(input.into_value().to_string(), wire.to_string());
        }
        let tagged = Contract::from(json!({(pyobj::PY): "dict", "needs_launch": true}));
        assert!(!tagged.needs_launch());
    }

    #[test]
    fn wire_bytes_preserve_order_extensions_numbers_and_legacy_shapes() {
        for original in [
            r#"{"x-first":7,"runtime":"future","skill_id":null,"x-last":{"b":2,"a":1}}"#,
            r#"{"request":"caffè","runtime":"python","number":123456789012345678901234567890}"#,
            r#"{"needs_launch":"yes","runtime":42}"#,
            r#"{"runtime":null}"#,
            "{}",
            "[]",
            "false",
            "null",
        ] {
            let contract: Contract = serde_json::from_str(original).unwrap();
            assert_eq!(serde_json::to_string(&contract).unwrap(), original);
        }
    }

    #[test]
    fn typed_reads_keep_missing_null_and_malformed_fields_distinct() {
        let contract = Contract::from(
            json!({"request": null, "needs_migration": 1, "source_readonly": true, "static_format": []}),
        );
        assert_eq!(contract.optional(Field::Request), Some(&Value::Null));
        assert_eq!(contract.optional(Field::Role), None);
        assert!(contract.request().is_none());
        assert!(contract.static_format().is_none());
        assert!(!contract.needs_migration());
        assert!(contract.source_readonly());
    }

    #[test]
    fn runtime_recognizes_known_and_unknown_names_and_keeps_non_string_values() {
        for (raw, expected) in [
            (json!("shell"), Some(Runtime::Shell)),
            (json!("python"), Some(Runtime::Python)),
            (json!("node"), Some(Runtime::Node)),
            (json!("rust"), Some(Runtime::Rust)),
            (json!("future"), Some(Runtime::Other)),
            (json!(23), None),
            (Value::Null, None),
        ] {
            let contract = Contract::from(json!({"runtime": raw}));
            assert_eq!(contract.runtime, expected);
            assert_eq!(contract.field(Field::Runtime), &raw);
        }
        let tagged = Contract::from(json!({(pyobj::PY): "tuple", "runtime":"rust"}));
        assert_eq!(tagged.runtime, None);
        assert!(tagged.field(Field::Runtime).is_null());
    }
}
