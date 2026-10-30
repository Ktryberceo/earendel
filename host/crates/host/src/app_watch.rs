//! The host follows the app (`EARENDEL_HOST_FOLLOW=Earendel`, set by mac-setup): once the app has
//! been gone for two checks 5 s apart (Quit, a crash or Force Quit) the host sends itself SIGTERM.
//! With the chat without Docker, `chat_server::stop_with_host` then stops Open WebUI and the host
//! ends; so Quit leaves no host and no chat using memory or ports (live test 2026-10-30: five
//! processes were still running 40 s after Quit).

use std::time::Duration;

/// Two misses in a row stop the host; one is tolerated (the app restarting).
pub struct AppWatch {
    misses: u32,
    limit: u32,
}

impl AppWatch {
    pub fn new(limit: u32) -> AppWatch {
        AppWatch { misses: 0, limit: limit.max(1) }
    }

    /// `alive`: the app was seen at this check. True: stop now.
    pub fn observe(&mut self, alive: bool) -> bool {
        self.misses = if alive { 0 } else { self.misses + 1 };
        self.misses >= self.limit
    }
}

/// A process named exactly `name` runs (`pgrep -x`); a failed check counts as running.
pub fn app_running(name: &str) -> bool {
    match std::process::Command::new("/usr/bin/pgrep").args(["-x", name]).stdout(std::process::Stdio::null()).status() {
        Ok(s) => s.code() != Some(1),
        Err(_) => true,
    }
}

/// Starts the watch when `EARENDEL_HOST_FOLLOW` names the app.
pub fn follow_from_env() {
    let Some(app) = std::env::var("EARENDEL_HOST_FOLLOW").ok().filter(|n| !n.is_empty()) else { return };
    let _ = std::thread::Builder::new().name("follow the app".into()).spawn(move || {
        let mut watch = AppWatch::new(2);
        loop {
            std::thread::sleep(Duration::from_secs(5));
            if watch.observe(app_running(&app)) {
                eprintln!("{app} is no longer running: stopping the host");
                unsafe {
                    libc::raise(libc::SIGTERM);
                }
                return;
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_host_stops_two_checks_after_the_app_is_gone() {
        let mut w = AppWatch::new(2);
        assert!(!w.observe(true));
        assert!(!w.observe(false), "one miss is tolerated (the app restarting)");
        assert!(!w.observe(true), "back: the count starts again");
        assert!(!w.observe(false));
        assert!(w.observe(false));
    }

    #[test]
    fn a_process_that_does_not_exist_is_not_running() {
        assert!(!app_running("earendel-no-such-process-name"));
    }
}
