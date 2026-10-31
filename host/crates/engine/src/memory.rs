//! The memory macOS has available now (`vm_stat`): what a model may take when it loads, beside
//! Docker's VM and the person's apps, whose size nobody knows in advance (2026-10-31: Docker's VM
//! held 22 GB with an 8 GB setting).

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

/// [`available_gb_in`] of `/usr/bin/vm_stat` now; `None` when it cannot be read.
pub fn available_gb() -> Option<f64> {
    let out = std::process::Command::new("/usr/bin/vm_stat").output().ok()?;
    available_gb_in(&String::from_utf8(out.stdout).ok()?)
}
