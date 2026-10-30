//! The process: `earendel-host` replaces `python3 task_loop.py` (same arguments, environment,
//! port and startup), and `earendel-host check` replaces `python3 task_loop.py check`.
//!
//! Where the Python module reads `Path(__file__).parent`, the host reads the scripts folder:
//! `EARENDEL_SCRIPTS_DIR`, else the executable's folder when it holds `task_loop.py`, else
//! `../Resources` next to it (the app bundle).
//!
//! Two variables exist for differential runs only, never set by the app:
//! `EARENDEL_TEST_TASK_LOOP_PORT` (listen elsewhere than 47321) and
//! `EARENDEL_TEST_DIAGNOSTICS_OLLAMA` (where `diagnostics.sample` reads Ollama, instead of the
//! fixed `127.0.0.1:11434`).

use super::adapters::{NativeCommands, NativeSessions};
use super::pins::NativePins;
use super::services::{IdleVerification, NativeHeavy, NativeResident, NativeRouteModel, NativeSampler, NoRuntime, Services, Verification};
use super::state::{lock, Diagnostics, Host, TcpExchanger};
use super::{module_revision, LISTEN};
use crate::resident_model::io::{self, HttpRequest, PyResult};
use crate::runtime_diagnostics as rd;
use earendel_data::pyjson::Val;
use std::path::PathBuf;
use std::sync::Arc;

/// `diagnostics` I/O with the test redirection of Ollama's fixed address.
pub struct HostSeams;

impl rd::Seams for HostSeams {
    fn urlopen(&self, request: &HttpRequest) -> PyResult<Vec<u8>> {
        if let Some(rest) = request.url.strip_prefix("http://127.0.0.1:11434") {
            if let Ok(base) = std::env::var("EARENDEL_TEST_DIAGNOSTICS_OLLAMA") {
                let mut moved = request.clone();
                moved.url = format!("{}{rest}", base.trim_end_matches('/'));
                return io::native_urlopen(&moved);
            }
            if io::refuse_live_ollama(11434) {
                return Err(io::PyExc::new("URLError", "test isolation: 127.0.0.1:11434 is the live Ollama"));
            }
        }
        io::native_urlopen(request)
    }
}

/// The folder of the host's Python sources.
pub fn scripts_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("EARENDEL_SCRIPTS_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(dir);
    }
    let exe = std::env::current_exe().ok().and_then(|p| p.canonicalize().ok()).unwrap_or_default();
    let here = exe.parent().map(PathBuf::from).unwrap_or_default();
    if here.join("task_loop.py").is_file() {
        return here;
    }
    let resources = here.join("../Resources");
    if resources.join("task_loop.py").is_file() {
        return resources;
    }
    here
}

/// What this crate cannot provide itself (verification belongs to `earendel-verify`, which
/// depends on this crate; the developer runtime is being ported).
pub struct Extras {
    pub verification: Box<dyn Verification>,
    pub runtime: Box<dyn super::services::DeveloperRuntime>,
}

impl Extras {
    /// The production extras: the Rust developer runtime on the native env.
    pub fn native(scripts: &std::path::Path) -> Extras {
        Extras { verification: Box::new(IdleVerification), runtime: Box::new(super::runtime_env::NativeRuntime::new(native_sessions(scripts))) }
    }
    /// Without the developer runtime (project requests are refused before any effect).
    pub fn without_runtime() -> Extras {
        Extras { verification: Box::new(IdleVerification), runtime: Box::new(NoRuntime) }
    }
}

fn native_sessions(scripts: &std::path::Path) -> NativeSessions {
    let exe_dir = std::env::current_exe().ok().and_then(|p| p.parent().map(PathBuf::from)).unwrap_or_default();
    NativeSessions { python: super::state::host_python(), support_dir: scripts.join("developer-support"), runner: exe_dir.join("earendel-migrate") }
}

/// The diagnostics store of this process (`STORE`, `SESSION`, `identifiers()`).
pub fn diagnostics(scripts: &std::path::Path) -> Arc<Diagnostics> {
    let directory = std::env::var_os("EARENDEL_DIAGNOSTICS_DIR").filter(|d| !d.is_empty()).map(PathBuf::from);
    let context = crate::chat_context::Profile::from_env().map(|p| Val::Int(p.chat_num_ctx.into())).unwrap_or(Val::Int(262144.into()));
    Arc::new(Diagnostics {
        store: std::sync::Mutex::new(rd::Store::new(directory, Val::Int((rd::MAX_BYTES as i64).into()), rd::AGE)),
        session: io::uuid4_hex(),
        build: rd::Build { here: scripts.to_path_buf(), python_version: std::env::var("EARENDEL_PYTHON_VERSION").unwrap_or_default(), context_tokens: context },
        seams: Box::new(HostSeams),
    })
}

/// The services of the production process.
pub fn services(scripts: &std::path::Path, extras: Extras) -> Services {
    Services {
        runtime: extras.runtime,
        verification: extras.verification,
        pins: Box::new(NativePins { scripts: scripts.to_path_buf() }),
        commands: Box::new(NativeCommands),
        sessions: Box::new(native_sessions(scripts)),
        heavy: Box::new(NativeHeavy),
        route_model: Box::new(NativeRouteModel),
        sampler: Box::new(NativeSampler { seams: Box::new(HostSeams) }),
        resident: Box::new(NativeResident),
    }
}

/// `asyncio.run(serve())`, or `check()`.
pub fn main_with(args: &[String], extras: Option<Extras>) -> i32 {
    if args.get(1).map(String::as_str) == Some("check") {
        return match super::check::check() {
            Ok(()) => {
                println!("ok");
                0
            }
            Err(message) => {
                eprintln!("AssertionError: {message}");
                1
            }
        };
    }
    // First of all: the web search key must exist before anything starts the chat server, which
    // reads it (docs/architecture.md, web search).
    crate::web_search::prepare();
    let scripts = scripts_dir();
    let extras = extras.unwrap_or_else(|| Extras::native(&scripts));
    let revision = match module_revision(&scripts) {
        Ok(r) => r,
        Err(error) => {
            eprintln!("FileNotFoundError: {error} (sources in {})", scripts.display());
            return 1;
        }
    };
    let diagnostics = diagnostics(&scripts);
    let services = services(&scripts, extras);
    let host = Host::new(diagnostics, services, Box::new(TcpExchanger), revision, scripts);
    host.services.verification.attach(&host);
    let runtime = match tokio::runtime::Builder::new_current_thread().enable_all().build() {
        Ok(r) => r,
        Err(error) => {
            eprintln!("{error}");
            return 1;
        }
    };
    *lock(&host.runtime) = Some(runtime.handle().clone());
    let port = std::env::var("EARENDEL_TEST_TASK_LOOP_PORT").ok().and_then(|p| p.parse::<u16>().ok()).unwrap_or(LISTEN.1);
    // The chat without Docker (EARENDEL_OPENWEBUI_DIR): this host runs Open WebUI and stops it.
    let _chat = crate::chat_server::start_from_env();
    // Started by the app (EARENDEL_HOST_FOLLOW): Quit stops the host and, through it, the chat.
    crate::app_watch::follow_from_env();
    let local = tokio::task::LocalSet::new();
    match local.block_on(&runtime, super::handle::serve(host, (LISTEN.0, port))) {
        Ok(()) => 0,
        Err(message) => {
            eprintln!("{message}");
            1
        }
    }
}
