//! The memory macOS has available now: what a model may take when it loads, beside Docker's VM
//! and the person's apps, whose size nobody knows in advance (2026-10-31: Docker's VM held 22 GB
//! with an 8 GB setting). macOS's own estimate (`kern.memorystatus_level`, the per cent
//! `memory_pressure` prints as free) counts the file cache; `vm_stat`'s free and inactive pages do
//! not count all of it (2026-11-01: an rsync's cache made 10 GB of 17 and kept Heavy waiting 280 s).

/// GB available in `vm_stat`'s output: free, inactive, speculative and purgeable pages.
pub fn available_gb_in(text: &str) -> Option<f64> {
    let page: f64 = text.split("page size of ").nth(1)?.split_whitespace().next()?.parse().ok()?;
    let count = |label: &str| -> Option<f64> {
        let line = text.lines().find(|l| l.trim_start().starts_with(label))?;
        line.rsplit(':').next()?.trim().trim_end_matches('.').parse().ok()
    };
    let pages: f64 = ["Pages free:", "Pages inactive:", "Pages speculative:", "Pages purgeable:"].iter().map(|l| count(l)).sum::<Option<f64>>()?;
    Some(pages * page / 1e9)
}

/// GB that can be taken back without swap, from `vm_stat`'s output: free, file-backed (dropped, not
/// swapped, whatever list they sit on) and purgeable pages. `None` without a «File-backed pages» line.
/// final27g: free + inactive said 22.1 GB with 37.5 GB of file pages, a good part Heavy's own GGUF
/// from its previous load, and Heavy waited for good.
pub fn reclaimable_gb_in(text: &str) -> Option<f64> {
    let page: f64 = text.split("page size of ").nth(1)?.split_whitespace().next()?.parse().ok()?;
    let count = |label: &str| -> Option<f64> {
        let line = text.lines().find(|l| l.trim_start().starts_with(label))?;
        line.rsplit(':').next()?.trim().trim_end_matches('.').parse().ok()
    };
    let pages: f64 = ["Pages free:", "File-backed pages:", "Pages purgeable:"].iter().map(|l| count(l)).sum::<Option<f64>>()?;
    Some(pages * page / 1e9)
}

/// What is free once the loaded models' own weights (`weights_gb`, file-backed and in use) are not
/// counted as reclaimable.
pub fn beside_loaded_weights(available_gb: f64, weights_gb: f64) -> f64 {
    (available_gb - weights_gb).max(0.0)
}

/// GB available from macOS's level (per cent of `memory_bytes`) and `vm_stat`'s output, the larger
/// of the two (the level is coarse: one per cent of 64 GiB is 0.69 GB); either may be missing.
pub fn available_gb_from(level: Option<&str>, memory_bytes: u64, vm_stat: Option<&str>) -> Option<f64> {
    let by_level = level.and_then(|l| l.trim().parse::<f64>().ok()).filter(|p| (0.0..=100.0).contains(p) && memory_bytes > 0).map(|p| p / 100.0 * memory_bytes as f64 / 1e9);
    let by_pages = vm_stat.and_then(available_gb_in);
    match (by_level, by_pages) {
        (Some(a), Some(b)) => Some(a.max(b)),
        (a, b) => a.or(b),
    }
}

/// Swap used at or past this share of the swap files is "almost full" (final26: 35 993 of 36 864
/// MiB, the Mac slow, nothing said).
pub const SWAP_ALMOST_FULL: f64 = 0.9;

/// Swap (used, total) in GB from `sysctl vm.swapusage` ("total = 36864.00M  used = 35993.25M ...";
/// M and G are binary units).
pub fn swap_gb_in(text: &str) -> Option<(f64, f64)> {
    let value = |label: &str| -> Option<f64> {
        let rest = text.split(&format!("{label} = ")).nth(1)?.split_whitespace().next()?;
        let (number, unit) = rest.split_at(rest.find(|c: char| c.is_ascii_alphabetic()).unwrap_or(rest.len()));
        let scale = match unit {
            "K" => 1024.0,
            "M" => 1024.0 * 1024.0,
            "G" => 1024.0 * 1024.0 * 1024.0,
            "" | "B" => 1.0,
            _ => return None,
        };
        Some(number.parse::<f64>().ok()? * scale / 1e9)
    };
    Some((value("used")?, value("total")?))
}

/// Whether swap is almost full ([`SWAP_ALMOST_FULL`]); no swap files yet is not.
pub fn swap_almost_full(swap: Option<(f64, f64)>) -> bool {
    swap.is_some_and(|(used, total)| total > 0.0 && used >= SWAP_ALMOST_FULL * total)
}

/// [`available_gb_from`], except with swap almost full: then macOS cannot move more anonymous memory
/// out, and its level is not free; what counts is free, file-backed and purgeable pages
/// ([`reclaimable_gb_in`]), else `vm_stat`'s free and inactive pages (final26: the level said 8.2 GB,
/// the pages 3.9, swap full). The loaded models' own weights are file-backed too: the engine takes
/// them off ([`beside_loaded_weights`]).
pub fn available_gb_with(level: Option<&str>, memory_bytes: u64, vm_stat: Option<&str>, swap: Option<(f64, f64)>) -> Option<f64> {
    if swap_almost_full(swap) {
        if let Some(reclaimable) = vm_stat.and_then(reclaimable_gb_in) {
            return Some(reclaimable);
        }
        if let Some(pages) = vm_stat.and_then(available_gb_in) {
            return Some(pages);
        }
    }
    available_gb_from(level, memory_bytes, vm_stat)
}

/// What is free beside the loaded models: the reading, but never more than the Mac less what the
/// loaded models take (final26: macOS had paged them out, their files counted as free, and «Libera
/// adesso 48,8 GB» stood beside «In uso dai modelli 36,4 GB» on a 68.7 GB Mac; they take it back at
/// their next request).
pub fn free_beside_models(available_gb: Option<f64>, memory_gb: Option<f64>, models_gb: f64) -> Option<f64> {
    let available = available_gb?;
    Some(match memory_gb {
        Some(memory) => available.min((memory - models_gb).max(0.0)),
        None => available,
    })
}

/// Whether `need_gb` fits in what is free now, and why not, in the person's words: the one
/// criterion for anything that asks before it starts (Verifica Earendel).
#[derive(Debug, Clone, PartialEq)]
pub struct Room {
    pub allowed: bool,
    pub free_gb: Option<f64>,
    pub need_gb: f64,
    pub swap_almost_full: bool,
    /// Empty when allowed.
    pub reason: String,
}

/// [`Room`] from the engine's reading (`free_gb`, [`free_beside_models`]: file pages less the loaded
/// weights when swap is almost full), macOS's own estimate (`macos_gb`, [`macos_available_gb`]),
/// the larger of the two, and how much swap grew in the last minute (`swap_growth_gb`, the engine's
/// stop signal; `None` while steady). final27m: Verifica refused at «libera adesso 0,0 GB; lo swap è
/// quasi pieno» with Heavy answering, macOS at 65 % free and 15.5 of 16.4 GB of old swap not growing.
/// Swap's level is said (`swap_almost_full`), never a reason to refuse.
pub fn room_for(need_gb: f64, free_gb: Option<f64>, macos_gb: Option<f64>, swap: Option<(f64, f64)>, swap_growth_gb: Option<f64>) -> Room {
    let gb = |v: f64| format!("{v:.1}").replace('.', ",");
    let free = match (free_gb, macos_gb) {
        (Some(a), Some(b)) => Some(a.max(b)),
        (a, b) => a.or(b),
    };
    let (allowed, reason) = match (free, swap_growth_gb) {
        (None, _) => (false, earendel_i18n::tr("macOS non ha detto quanta memoria è libera").to_string()),
        (_, Some(g)) => (false, earendel_i18n::trf!("lo swap è cresciuto di {} GB nell'ultimo minuto: il Mac sta già spostando memoria su disco", gb(g))),
        (Some(f), None) if f < need_gb => (false, format!("libera adesso {} GB, ne servono {}", gb(f), gb(need_gb))),
        _ => (true, String::new()),
    };
    Room { allowed, free_gb: free, need_gb, swap_almost_full: swap_almost_full(swap), reason }
}

fn output(program: &str, args: &[&str]) -> Option<String> {
    let out = std::process::Command::new(program).args(args).output().ok()?;
    String::from_utf8(out.stdout).ok()
}

/// macOS's memory pressure level now (`kern.memorystatus_vm_pressure_level`: 1 normal, 2 warn,
/// 4 critical); `None` when it cannot be read.
pub fn pressure_level() -> Option<u32> {
    output("/usr/sbin/sysctl", &["-n", "kern.memorystatus_vm_pressure_level"])?.trim().parse().ok()
}

/// Swap (used, total) in GB now; `None` when it cannot be read.
pub fn swap_gb() -> Option<(f64, f64)> {
    swap_gb_in(&output("/usr/sbin/sysctl", &["-n", "vm.swapusage"])?)
}

/// The Mac's memory in bytes (`hw.memsize`); `None` when it cannot be read.
pub fn memory_bytes() -> Option<u64> {
    output("/usr/sbin/sysctl", &["-n", "hw.memsize"]).and_then(|s| s.trim().parse().ok())
}

/// macOS's own estimate now ([`available_gb_from`]: its level, what `memory_pressure` prints as
/// free, or vm_stat's free and inactive pages), whatever swap holds; `None` when nothing can be read.
pub fn macos_available_gb() -> Option<f64> {
    available_gb_from(output("/usr/sbin/sysctl", &["-n", "kern.memorystatus_level"]).as_deref(), memory_bytes().unwrap_or(0), output("/usr/bin/vm_stat", &[]).as_deref())
}

/// [`available_gb_with`] now; `None` when nothing can be read.
/// GB this Mac can give back now without swap ([`reclaimable_gb_in`] of `vm_stat`).
pub fn reclaimable_gb() -> Option<f64> {
    output("/usr/bin/vm_stat", &[]).as_deref().and_then(reclaimable_gb_in)
}

pub fn available_gb() -> Option<f64> {
    let memory = memory_bytes().unwrap_or(0);
    available_gb_with(output("/usr/sbin/sysctl", &["-n", "kern.memorystatus_level"]).as_deref(), memory, output("/usr/bin/vm_stat", &[]).as_deref(), swap_gb())
}
