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

fn output(program: &str, args: &[&str]) -> Option<String> {
    let out = std::process::Command::new(program).args(args).output().ok()?;
    String::from_utf8(out.stdout).ok()
}

/// macOS's memory pressure level now (`kern.memorystatus_vm_pressure_level`: 1 normal, 2 warn,
/// 4 critical); `None` when it cannot be read.
pub fn pressure_level() -> Option<u32> {
    output("/usr/sbin/sysctl", &["-n", "kern.memorystatus_vm_pressure_level"])?.trim().parse().ok()
}

/// [`available_gb_from`] now; `None` when nothing can be read.
pub fn available_gb() -> Option<f64> {
    let memory = output("/usr/sbin/sysctl", &["-n", "hw.memsize"]).and_then(|s| s.trim().parse().ok()).unwrap_or(0);
    available_gb_from(output("/usr/sbin/sysctl", &["-n", "kern.memorystatus_level"]).as_deref(), memory, output("/usr/bin/vm_stat", &[]).as_deref())
}
