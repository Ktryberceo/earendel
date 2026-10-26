//! `earendel-verify`: the EAR-003/004 portable verification runner, ported from
//! `scripts/portable_verification.py` (seam S4). Synthetic inputs only; no automatic remote transfer.
//!
//! * [`report`]: suites (the shared `scripts/verification-fixtures/*.json`, embedded unchanged),
//!   the report allowlist, timing groups, the readable summary.
//! * [`export`]: `export_run` and the command line the native VerificationWindow launches.
//! * [`runner`] / [`backend`]: the runner and its production backend, written against small
//!   traits (attributes, task loop, diagnostics) so the unchanged Python tests drive them.
//! * [`socket`]: the hand-written WebSocket / Engine.IO / Socket.IO client.
//! * [`native`]: the runner and backend on the native task loop (`earendel-host`'s service).
//!
//! `scripts/verify-delivery.py` is a development harness on `output/delivery/probe_live.py` (not
//! shipped, not in the repository): see `delivery` for its ported logic.

pub mod backend;
pub mod bridge;
pub mod delivery;
pub mod export;
pub mod html;
mod html_entities;
pub mod native;
pub mod pdf;
pub mod report;
pub mod rt;
pub mod runner;
pub mod socket;
pub mod stats;
pub mod val;
pub mod zlib;
