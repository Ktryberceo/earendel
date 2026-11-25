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

/// GB (10^9) a model takes on the GPU at its native context with a q8_0 KV cache, `slots` slots
/// for Heavy: llama-server b11960's own measure (the router's `handle_measure`, 2026-10-31, M2 Max,
/// docs/LEARNINGS.md). Each Heavy slot adds 3.61 GB (its hybrid layers keep a KV cache only in
/// attention); with q4_0 it would add 2.26 GB. Embedding at [`EMBEDDING_CTX`].
pub fn memory_gb(role: Role, slots: u32) -> f64 {
    match role {
        Role::Light => 11.09,
        Role::Medium => 26.56,
        Role::Heavy => 25.35 + 3.61 * f64::from(slots.max(1) - 1),
        Role::Vision => 26.73,
        Role::Embedding => 3.77,
    }
}

/// GB `e` takes at `slots`: its own file's measure when it uses one («Usa per»), else the measure
/// of Arc's model for its role.
pub fn entry_memory_gb(e: &Entry, slots: u32) -> f64 {
    match e.memory_gb {
        Some((one, per_slot)) => one + per_slot * f64::from(slots.max(1) - 1),
        None => memory_gb(e.role, slots),
    }
}

/// What all the models loaded at the same time may take together: 60 % of the Mac's memory and
/// at least 16 GB left over, for macOS, Docker's VM (8 GB) and the person's apps. On 2026-10-31
/// Light beside Heavy with three slots (43.65 GB, 64 % of 64 GiB) swapped 39 GB with Docker and
/// Claude open, Heavy down to 8-19 tok/s.
pub fn models_budget_gb(memory_bytes: u64) -> f64 {
    crate::plan::budget_gb(memory_bytes, None)
}

/// Slots a model gets from the Mac's memory: Heavy as many as fit (at most three, each with the
/// full context) in [`models_budget_gb`] once Light, kept loaded beside it, is counted; at least
/// one. Other models keep one slot (Medium gained little: 7.9 tok/s aggregate for two at once
/// against 12.7 alone).
pub fn slots_for_memory(role: Role, memory_bytes: u64) -> u32 {
    if role != Role::Heavy {
        return 1;
    }
    let room = models_budget_gb(memory_bytes) - memory_gb(Role::Light, 1);
    (1..=3).rev().find(|n| memory_gb(Role::Heavy, *n) <= room).unwrap_or(1)
}

/// GB left free beside the models when Heavy's slots are chosen from the memory macOS has now.
pub const AVAILABLE_MARGIN_GB: f64 = 5.0;

/// Heavy's slots for the load about to happen, at most `cap` ([`slots_for_memory`]): as many as fit
/// in the memory macOS has available now ([`crate::memory`], beside the models already loaded),
/// less what kept models still to load need (`pending_gb`) and [`AVAILABLE_MARGIN_GB`]. At least
/// one, always with the full context: with one, helpers wait in turn instead of swapping.
pub fn heavy_slots_available(cap: u32, available_gb: f64, pending_gb: f64) -> u32 {
    heavy_slots_sized(|n| memory_gb(Role::Heavy, n), cap, available_gb, pending_gb)
}

/// [`heavy_slots_available`] for a Heavy of `gb_at(slots)` GB: a file «Usa per» has its own size
/// ([`entry_memory_gb`]). 2026-11-24: Inkling 2 Mini Q8_0 got two slots by Arc's Heavy's 29.0 GB,
/// then took 43.5 GB at two, past the 41.2 GB budget, and its preload waited for good.
pub fn heavy_slots_sized(gb_at: impl Fn(u32) -> f64, cap: u32, available_gb: f64, pending_gb: f64) -> u32 {
    let room = available_gb - pending_gb - AVAILABLE_MARGIN_GB;
    (1..=cap.max(1)).rev().find(|n| gb_at(*n) <= room).unwrap_or(1)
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
/// The context qwen3-embedding:4b is served at (its native one is 40960). Its batch equals its
/// context (one input per batch), so 40960 took 18.35 GB; 4096 takes 3.77. The chat's chunks are
/// at most 1000 characters (Open WebUI's `CHUNK_SIZE`): 261 tokens at most on a real 68 KB
/// Italian report, 1000 even at one token per character (2026-10-31).
pub const EMBEDDING_CTX: u32 = 4_096;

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
    /// Runs on the CPU (`n-gpu-layers = 0`): the documents model, whose short pieces it embeds in
    /// tenths of a second there (2026-11-01: 0.2-0.4 s per query warm). Its memory is pageable, so
    /// it stays out of the GPU budget and never makes another model unload.
    pub on_cpu: bool,
    /// A GGUF file on this Mac in place of Arc's own model («Usa per», role_files.rs).
    pub file: Option<crate::role_files::RoleFile>,
    /// With [`Self::file`]: GB at one slot and per more slot, from the file (role_files::check).
    pub memory_gb: Option<(f64, f64)>,
    /// Weights locked in memory (`load-mode = mmap+mlock`): Light, so macOS never pages it out.
    pub mlock: bool,
    /// `ubatch-size` when not the preset's 512: a file whose compute buffers at the full context need
    /// a smaller one to fit («Usa per», role_files::check_measured).
    pub ubatch: Option<u32>,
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
            on_cpu: role == Role::Embedding,
            file: None,
            memory_gb: None,
            mlock: false,
            ubatch: None,
        }
    }

    /// `repo:tag`, the name `prepare_models` pulls before copying it to [`Entry::name`].
    pub fn source(&self) -> String {
        format!("{}:{}", self.repo, self.tag)
    }

    /// The name a person reads on Impostazioni › Arc's cards, from the registry source:
    /// `qwen3.6` + `35b-a3b-coding-mtp-q4_K_M` → «Qwen3.6 35B-A3B coding». Sizes (`35b`, `a3b`)
    /// join with a hyphen, words follow; the quantization and `mtp` (how it decodes) stay out.
    pub fn title(&self) -> String {
        let mut family = self.repo.clone();
        if let Some(first) = family.get(..1) {
            family = first.to_ascii_uppercase() + &family[1..];
        }
        let quant = crate::facade::quantization(&self.tag).to_ascii_lowercase();
        let parts: Vec<&str> = self.tag.split('-').filter(|p| *p != "mtp" && (quant.is_empty() || p.to_ascii_lowercase() != quant)).collect();
        let size = |p: &str| {
            let core = p.strip_prefix('a').unwrap_or(p);
            core.len() > 1 && core.ends_with('b') && core[..core.len() - 1].chars().all(|c| c.is_ascii_digit() || c == '.')
        };
        let sizes: Vec<String> = parts.iter().filter(|p| size(p)).map(|p| p.to_ascii_uppercase()).collect();
        let words: Vec<&str> = parts.iter().copied().filter(|p| !size(p)).collect();
        [family, sizes.join("-"), words.join(" ")].into_iter().filter(|s| !s.is_empty()).collect::<Vec<_>>().join(" ")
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn titles_name_the_model_not_its_file() {
        let titles: Vec<String> = Catalog::pinned().entries.iter().map(Entry::title).collect();
        assert_eq!(titles, ["Qwen3.5 9B", "Qwen3.8 27B", "Qwen3.6 35B-A3B coding", "Qwen3-vl 8B", "Qwen3-embedding 4B"]);
    }
}
