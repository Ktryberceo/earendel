//! The pinned models: the names callers use, their role, the registry source and the manifest
//! digest that pins every layer (weights, projector, params) by SHA-256.
//!
//! The digests are those of Ollama's registry manifests that `prepare_models` pulls today
//! (checked 2026-10-29 against `registry.ollama.ai` and the founder's `~/.ollama/models`), so the
//! files already on this Mac are reused as they are.

/// What a model is for. Light, Medium and Heavy are the chat models (all three carry a vision
/// projector too); Vision reads photos; Embedding serves documents.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Role {
    Light,
    Medium,
    Heavy,
    Vision,
    Embedding,
}

/// Slots per chat model from `EARENDEL_ENGINE_SLOTS` (`heavy=2,light=3`): the measurement's and the
/// founder's override. Without it every model has one slot, until the memory measured on the Mac
/// for 256K per slot says more fit (docs/LEARNINGS.md).
pub fn slots_from(spec: &str, role: Role) -> Option<u32> {
    spec.split(',').filter_map(|pair| pair.split_once('=')).find(|(r, _)| r.trim() == role.as_str()).and_then(|(_, n)| n.trim().parse().ok()).filter(|n| (1..=4).contains(n))
}

/// Slots a model gets from the Mac's memory (measured 2026-10-30 on the M2 Max 64 GB, llama-server
/// b11960, q8_0 KV, 262144 per slot, docs/LEARNINGS.md): Heavy 25.0 GB with one slot and 3.6 GB more
/// per slot (its hybrid layers keep a KV cache only in attention), 69.9 tok/s alone, 58.4 aggregate
/// with three at once. The model with all its slots stays under 55 % of the memory, leaving room for
/// another model and the system; at most three. Other models keep one slot (Medium gained little:
/// 7.9 tok/s aggregate for two at once against 12.7 alone).
pub fn slots_for_memory(role: Role, memory_bytes: u64) -> u32 {
    let (base_gb, per_slot_gb) = match role {
        Role::Heavy => (25.0, 3.6),
        _ => return 1,
    };
    let budget_gb = memory_bytes as f64 / 1e9 * 0.55;
    (1..=3).rev().find(|n| base_gb + per_slot_gb * f64::from(n - 1) <= budget_gb).unwrap_or(1)
}

impl Role {
    pub fn as_str(self) -> &'static str {
        match self {
            Role::Light => "light",
            Role::Medium => "medium",
            Role::Heavy => "heavy",
            Role::Vision => "vision",
            Role::Embedding => "embedding",
        }
    }

    /// The name a person reads (the setup window's labels).
    pub fn label(self) -> &'static str {
        match self {
            Role::Light => "Arc Light",
            Role::Medium => "Arc Medium",
            Role::Heavy => "Arc Heavy",
            Role::Vision => "Immagini",
            Role::Embedding => "Documenti",
        }
    }

    pub fn chat(self) -> bool {
        matches!(self, Role::Light | Role::Medium | Role::Heavy)
    }
}

/// Native context of the chat and vision GGUFs (`<arch>.context_length`); the brief serves all
/// four at it. KV at f16: Light 8 GiB, Medium 16 GiB, Heavy 5 GiB (hybrid attention, one full
/// layer in four), Vision 36 GiB (36 full layers): see docs/research/embedded-engine.md.
pub const NATIVE_CTX: u32 = 262_144;
/// qwen3-embedding:4b's native context.
pub const EMBEDDING_CTX: u32 = 40_960;

#[derive(Debug, Clone, PartialEq)]
pub struct Entry {
    /// The name callers use (`qwen3.6:35b-coding`), also the router's preset section.
    pub name: String,
    pub role: Role,
    /// Registry repository and tag (`qwen3.6`, `35b-a3b-coding-mtp-q4_K_M`): the source name
    /// `prepare_models` pulls is `repo:tag`.
    pub repo: String,
    pub tag: String,
    /// SHA-256 (hex) of the registry manifest's bytes.
    pub manifest_digest: String,
    pub ctx: u32,
    /// Multi-token prediction from the model's own MTP head (Heavy: Ollama runs it with
    /// `--spec-type draft-mtp`, depth from the Modelfile's `draft_num_predict`).
    pub mtp: bool,
    pub needs_projector: bool,
    pub embedding: bool,
    /// `--cache-type-k/v` (`q8_0`, …); `None` is llama-server's f16.
    pub kv_cache: Option<String>,
    /// Requests the model serves at the same time (`parallel`), each with the full `ctx`
    /// (builder subagents, 2026-10-30). 1 unless memory measured on the Mac allows more.
    pub slots: u32,
}

impl Entry {
    pub fn new(name: &str, role: Role, repo: &str, tag: &str, manifest_digest: &str) -> Entry {
        Entry {
            name: name.into(),
            role,
            repo: repo.into(),
            tag: tag.into(),
            manifest_digest: manifest_digest.to_ascii_lowercase(),
            ctx: if role == Role::Embedding { EMBEDDING_CTX } else { NATIVE_CTX },
            mtp: role == Role::Heavy,
            needs_projector: role == Role::Vision,
            embedding: role == Role::Embedding,
            kv_cache: None,
            slots: 1,
        }
    }

    /// `repo:tag`, the name `prepare_models` pulls before copying it to [`Entry::name`].
    pub fn source(&self) -> String {
        format!("{}:{}", self.repo, self.tag)
    }

    /// The router's preset section and model id. llama.cpp canonicalizes the tag after the last
    /// colon of a preset name (`qwen3.5:9b` becomes `qwen3.5:9B`, `…:35b-coding` becomes
    /// `…:CODING`; common/preset.cpp `canonical_tag`), so the id has no colon.
    pub fn router_id(&self) -> String {
        self.name.replace(':', "-")
    }
}

#[derive(Debug, Clone)]
pub struct Catalog {
    pub entries: Vec<Entry>,
}

impl Catalog {
    pub fn new(entries: Vec<Entry>) -> Catalog {
        Catalog { entries }
    }

    pub fn pinned() -> Catalog {
        Catalog::new(vec![
            Entry::new("qwen3.5:9b", Role::Light, "qwen3.5", "9b-q4_K_M", "56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90"),
            Entry::new("qwen3.8:27b", Role::Medium, "qwen3.8", "27b-q4_K_M", "25b843619e944cd0ae6069f94ff4e5e26a16e109ccbc0a66a0f05979ed70098e"),
            Entry::new("qwen3.6:35b-coding", Role::Heavy, "qwen3.6", "35b-a3b-coding-mtp-q4_K_M", "6f7983cafbe272cbdd2d3e88a55bc1ff2e7677cd304e4cecbdb05584d7a69649"),
            // The registry's current qwen3-vl:8b keeps the projector apart (llama.cpp needs it as
            // a file); the older local tag (901cae73…) has vision tensors inside the weights.
            Entry::new("qwen3-vl:8b", Role::Vision, "qwen3-vl", "8b", "9cf69da2b16d097f7def535917c4b55a95d6c7ee5700eb69ab86b01b3cfca487"),
            Entry::new("qwen3-embedding:4b", Role::Embedding, "qwen3-embedding", "4b", "df5bd2e3c74cd8d069d21dc038f1b359fcdc9458fce1c99bd43c9eb1518ff907"),
        ])
    }

    /// The entry for a caller's name: its own name, its source name, or the name without
    /// `:latest`.
    pub fn find(&self, name: &str) -> Option<&Entry> {
        let name = name.strip_suffix(":latest").unwrap_or(name);
        self.entries.iter().find(|e| e.name == name).or_else(|| self.entries.iter().find(|e| e.source() == name))
    }
}
