//! Earendel's language for the texts the host writes for the person (docs/i18n.md); the language,
//! `tr`/`trf!` and the English table live in `earendel-i18n`, shared by every crate. The app writes
//! "it" or "en" to `language` in the support folder at launch and when Impostazioni › Generale ›
//! Lingua changes; anything else, or no file, is Italian. Only the running server reads the file
//! (`install`, called by `earendel-host`), so tests and the other binaries keep the Italian they
//! assert; `EARENDEL_LANGUAGE` decides when set.
pub use earendel_i18n::{english, install, parse, pick, tr, trf, FORCED};

/// The file the app writes: `EARENDEL_SUPPORT_DIR/language`, else the home's support folder.
pub fn file() -> std::path::PathBuf {
    crate::cloud_gate::support_dir().join("language")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_it_and_en_count() {
        assert_eq!(parse("en\n"), Some(true));
        assert_eq!(parse("it"), Some(false));
        assert_eq!(parse("de"), None);
        assert_eq!(parse(""), None);
    }

    #[test]
    fn the_status_lines_follow_the_language() {
        use crate::task_loop::handle::{file_phase_label, phase_label};
        FORCED.with(|f| f.set(Some(true)));
        assert_eq!(phase_label("instradamento"), "Arc reads the request and chooses what to do.");
        assert_eq!(file_phase_label("attesa"), Some("File: the model is writing the attachment’s content."));
        assert_eq!(phase_label("annullata"), "Request cancelled.");
        let live = serde_json::json!({"elapsed_ms": 9000, "route": "develop", "route_source": "project", "label": "Thinking.",
            "developer_progress": {"phase": "check", "round": 1, "round_limit": 3}});
        assert_eq!(crate::task_loop::handle::status_line(&live),
                   "Project: running build and tests · attempt 1 of 3 · Time elapsed 0:09 · Path: project (Project mode)");
        FORCED.with(|f| f.set(Some(false)));
        let italian = crate::task_loop::handle::status_line(&live);
        assert!(italian.starts_with("Progetto: eseguo build e test · tentativo 1 di 3 · Tempo trascorso 0:09"), "{italian}");
        assert_eq!(phase_label("instradamento"), "Arc legge la richiesta e sceglie cosa fare.");
        assert_eq!(phase_label("annullata"), earendel_core::reasoning::CANCELLED);
        FORCED.with(|f| f.set(None));
    }

    #[test]
    fn a_process_that_did_not_install_it_stays_italian() {
        if std::env::var("EARENDEL_LANGUAGE").is_err() {
            assert!(!english());
            assert_eq!(pick("Richiesta annullata.", "Request cancelled."), "Richiesta annullata.");
        }
    }
}
