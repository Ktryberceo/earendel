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

/// GB (10^9) a model takes on the GPU at its native context with a q8_0 KV cache and its MTP head,
/// `slots` slots for Heavy (2026-11-25, the levels' Q8_0 models, output/classifica-modelli/RAPPORTO.md,
/// M2 Max, llama.cpp b12649): Heavy Qwen3.6 35B-A3B Q8_0 + MTP 42.11 measured (target and head), each
/// more slot 2.85 GB of KV (the engine's shape estimate, 2.85-2.9 measured); Medium Gemma 4 26B-A4B
/// Q8_0 + MTP 32.67 measured. Light Qwen3.5 4B Q8_0 + MTP at its [`LIGHT_CTX`] of 32K: 6.5 GB, the
/// engine's estimate of target and head checked on the receipts (docs/models/classifica-2026-11-25.md,
/// «Regola della RAM»). Vision and embedding: llama-server b11960's measure (2026-10-31).
pub fn memory_gb(role: Role, slots: u32) -> f64 {
    match role {
        Role::Light => 6.5,
        Role::Medium => 32.67,
        Role::Heavy => 42.11 + 2.85 * f64::from(slots.max(1) - 1),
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
/// Light's context (founder, 2026-11-25): Qwen3.5 4B Q8_0 + MTP is the fast chat and the router, measured
/// at 32K (34.4 tok/s, 6.5 GB). The chat keeps its history under 28K tokens (chat_context.rs `compact_cap`).
pub const LIGHT_CTX: u32 = 32_768;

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
    /// A GGUF on Hugging Face in place of a registry manifest: kept in `<models>/offers/<repo>/`, as
    /// the offers' downloads are, with its `.sha256` marker.
    pub hf: Option<HfFile>,
    /// The separate MTP head (`spec-draft-model`) of [`Self::hf`], from the same repository.
    pub draft: Option<HfFile>,
    /// The name a person reads, when the source names it otherwise («Gemma 4 26B-A4B»).
    pub display: Option<String>,
    /// Sampling defaults for a [`Self::hf`] level (a registry model has its Modelfile's params).
    pub defaults: Vec<(String, f64)>,
}

/// One pinned file of a Hugging Face repository at a commit.
#[derive(Debug, Clone, PartialEq)]
pub struct HfFile {
    pub repo: String,
    pub revision: String,
    pub file: String,
    pub size: u64,
    pub sha256: String,
}

impl HfFile {
    pub fn new(repo: &str, revision: &str, file: &str, size: u64, sha256: &str) -> HfFile {
        HfFile { repo: repo.into(), revision: revision.into(), file: file.into(), size, sha256: sha256.to_ascii_lowercase() }
    }

    /// `<base>/<repo>/resolve/<revision>/<file>`.
    pub fn url(&self, base: &str) -> String {
        format!("{}/{}/resolve/{}/{}", base.trim_end_matches('/'), self.repo, self.revision, self.file)
    }

    /// Where it is kept under the models folder: the offers' folder of its repository.
    pub fn path(&self, models: &std::path::Path) -> std::path::PathBuf {
        models.join("offers").join(self.repo.replace('/', "--")).join(&self.file)
    }

    /// On disk with its size and its SHA-256 marker (written once the hash matched).
    pub fn present(&self, models: &std::path::Path) -> Option<std::path::PathBuf> {
        let path = self.path(models);
        let size_ok = std::fs::metadata(&path).is_ok_and(|m| m.len() == self.size);
        let marker = path.with_extension("gguf.sha256");
        // The marker starts with the hash (`<sha256>  <file>  <url>` on the offers' older copies).
        (size_ok && std::fs::read_to_string(marker).is_ok_and(|s| s.split_whitespace().next() == Some(self.sha256.as_str()))).then_some(path)
    }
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
            hf: None,
            draft: None,
            display: None,
            defaults: Vec::new(),
        }
    }

    /// A level whose model is a Hugging Face GGUF with, optionally, its separate MTP head. `name` stays
    /// the level's name callers use; the source and the title come from the file.
    pub fn hugging_face(name: &str, role: Role, display: &str, model: HfFile, draft: Option<HfFile>) -> Entry {
        let mut e = Entry::new(name, role, &model.repo, &model.file, &model.sha256);
        e.mtp = draft.is_some();
        e.hf = Some(model);
        e.draft = draft;
        e.display = Some(display.into());
        // The producer's sampling as the measures used it (memoria-modelli/finestre/campagna.py):
        // Qwen temperature 0.6, top-k 20; Gemma temperature 1, top-k 64; top-p 0.95, min-p 0.
        let (t, k) = if display.starts_with("Gemma") { (1.0, 64.0) } else { (0.6, 20.0) };
        e.defaults = vec![("temperature".into(), t), ("top_k".into(), k), ("top_p".into(), 0.95), ("min_p".into(), 0.0)];
        // Memory measured at ubatch 128 (42.11, 32.67 GB): at 512 the compute buffers grow with the context.
        e.ubatch = Some(128);
        e
    }

    /// `repo:tag`, the name `prepare_models` pulls before copying it to [`Entry::name`].
    pub fn source(&self) -> String {
        format!("{}:{}", self.repo, self.tag)
    }

    /// The name a person reads on Impostazioni › Arc's cards, from the registry source:
    /// `qwen3.6` + `35b-a3b-coding-mtp-q4_K_M` → «Qwen3.6 35B-A3B coding». Sizes (`35b`, `a3b`)
    /// join with a hyphen, words follow; the quantization and `mtp` (how it decodes) stay out.
    pub fn title(&self) -> String {
        if let Some(d) = &self.display {
            return d.clone();
        }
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

    /// The levels (2026-11-25, founder, from the measures of output/classifica-modelli): three distinct
    /// models, each Q8_0 with MTP. The names callers use stay the levels' (`qwen3.5:9b` is Light), so
    /// every caller keeps working; titles name the models. Sources pinned by commit and SHA-256
    /// (output/memoria-modelli/finestre/catalogo.json and the MTP heads' inventory, checked on the
    /// files of this Mac's test).
    pub fn pinned() -> Catalog {
        Catalog::new(vec![
            // Qwen3.5 4B Q8_0 + its MTP head: routing 36/40 on new requests, 4.5 s median.
            // At 32K ([`LIGHT_CTX`]), where it was measured.
            {
                let mut light = Entry::hugging_face("qwen3.5:9b", Role::Light, "Qwen3.5 4B",
                    HfFile::new("ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c", "Qwen3.5-4B-Q8_0.gguf", 4_482_403_264, "1b19cef95f45262988c3a82319cc0018022ef4a930ee11182425023587cd2ca5"),
                    Some(HfFile::new("ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c", "mtp-Qwen3.5-4B-Q8_0.gguf", 814_560_704, "ef219b855a576bc0d591b1e842824f65cb96465f658b9666d58f8ec3bcf45d3e")));
                light.ctx = LIGHT_CTX;
                light
            },
            // Gemma 4 26B-A4B Q8_0 + its MTP head (an assistant sharing the target's cache): 6/8 Arc
            // Bench within 15 minutes; replaces Qwen3.8 27B (5-7 tok/s).
            Entry::hugging_face("qwen3.8:27b", Role::Medium, "Gemma 4 26B-A4B",
                HfFile::new("ggml-org/gemma-4-26B-A4B-it-GGUF", "1ca99aae748b4b01f609fa51eb23682ee5f00b85", "gemma-4-26B-A4B-it-Q8_0.gguf", 26_859_860_992, "b5108fd13147d1c866bb595295bc9d56f5fe744d7209f18421031d0cc47009c6"),
                Some(HfFile::new("ggml-org/gemma-4-26B-A4B-it-GGUF", "1ca99aae748b4b01f609fa51eb23682ee5f00b85", "mtp-gemma-4-26B-A4B-it-Q8_0.gguf", 461_766_784, "ea4f772ffb70e02127c5f142f9ed9af97add7ca0f2bcc7b277244a9771b436bd"))),
            // Qwen3.6 35B-A3B Q8_0 with its MTP layer (the registry's manifest, model layer e143bcc4…):
            // 6/8 Arc Bench, median 3 min 45 s, 55 tok/s; replaces the coding Q4_K_M.
            {
                let mut heavy = Entry::new("qwen3.6:35b-coding", Role::Heavy, "qwen3.6", "35b-a3b-mtp-q8_0", "c61138a79add459de71c9227941af0a2aaa89597e4c1e81a611043d43cd6d023");
                // 42.11 GB is measured at ubatch 128.
                heavy.ubatch = Some(128);
                heavy
            },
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
        // The levels' Q4_K_M sources before 2026-11-25: a copy or a chat that names one is that level.
        let name = LEGACY_SOURCES.iter().find(|(old, _)| *old == name).map_or(name, |(_, level)| *level);
        self.entries.iter().find(|e| e.name == name).or_else(|| self.entries.iter().find(|e| e.source() == name))
    }
}

/// The registry sources the levels pulled before the Q8_0 models, and the level each stands for.
pub const LEGACY_SOURCES: [(&str, &str); 3] =
    [("qwen3.5:9b-q4_K_M", "qwen3.5:9b"), ("qwen3.8:27b-q4_K_M", "qwen3.8:27b"), ("qwen3.6:35b-a3b-coding-mtp-q4_K_M", "qwen3.6:35b-coding")];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn titles_name_the_model_not_its_file() {
        let titles: Vec<String> = Catalog::pinned().entries.iter().map(Entry::title).collect();
        assert_eq!(titles, ["Qwen3.5 4B", "Gemma 4 26B-A4B", "Qwen3.6 35B-A3B", "Qwen3-vl 8B", "Qwen3-embedding 4B"]);
    }
}
