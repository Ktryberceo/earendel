//! `earendel-setup`: Earendel's setup and operations code (seam S4), ported from the shipped
//! Python scripts. Each module keeps its script's name; [`cli`] dispatches the subcommands of the
//! `earendel-setup` binary, which replace the scripts' command lines with the same arguments,
//! outputs, exit codes and machine-readable progress lines.

pub mod argparse;
pub mod backup;
pub mod docker_chats;
pub mod http;
pub mod pin_chat_models;
pub mod py;
pub mod pyjson;
pub mod prepare_models;
pub mod installer_io;
pub mod mac_setup;
pub mod native_backup;
pub mod plist;
pub mod session;
pub mod setup_diagnostics;
pub mod setup_runner;
pub mod spawn;
pub mod tar;
pub mod zipfile;
pub mod zlib;

#[cfg(test)]
pub mod testing;

/// `earendel-setup <subcommand> [args…]`: the exit status of the script it replaces.
pub fn cli(args: &[String]) -> i32 {
    let rest = args.get(1..).unwrap_or(&[]);
    match args.first().map(String::as_str) {
        Some("pin-chat-models") => pin_chat_models::cli(),
        Some("plugin-source") => pin_chat_models::plugin_source_cli(rest),
        Some("prepare-models") => prepare_models::cli(rest),
        Some("model-roles") => match earendel_host::model_roles::main() {
            Ok(text) => {
                println!("{text}");
                0
            }
            Err(error) => py::exit_with(&error),
        },
        Some("installer-io") => installer_io::cli(rest),
        Some("setup-runner") => setup_runner::cli(rest),
        Some("backup") => native_backup::cli(rest),
        Some("backup-extract") => backup::extract_cli(rest),
        Some("backup-state") => backup::state_cli(rest),
        Some("check-backup") => backup::check_cli(rest),
        Some("backup-stage") => backup::stage_cli(rest),
        Some("mac-setup") => mac_setup::cli(rest),
        Some("redact") => setup_diagnostics::redact_cli(),
        Some("session-token") => session::cli(),
        Some("docker-chats") => docker_chats::cli(rest),
        _ => {
            eprintln!("usage: earendel-setup <subcommand> [args...]\n\n{}", USAGE);
            2
        }
    }
}

const USAGE: &str = "subcommands (each replaces the script named after it, same arguments):
  pin-chat-models                      scripts/pin-chat-models.py
  plugin-source budget|file-tool       pin-chat-models budget_source() / file_tool_source()
  prepare-models startup|heavy         scripts/prepare_models.py
  model-roles                          scripts/model_roles.py
  installer-io mount DMG | download URL DEST | mount-point < PLIST
                                       scripts/installer_io.py
  setup-runner SCRIPT [ARGS]           scripts/setup-runner.py
  backup native | verify ARCHIVE | extract ARCHIVE DEST
                                       the window's backup without Docker or gpg
  backup-extract check|extract|self-check ...
                                       scripts/backup-extract.py
  backup-state --output F --files-root D [...]
                                       scripts/backup-state.py
  check-backup --manifest M --chats C --restored R [--live L]
                                       scripts/check-backup.py
  backup-stage manifest WORK VERSION | contents DIR | format MANIFEST | compare MANIFEST LIVE
                                       the inline Python of backup.sh, restore.sh, check-backup.sh
  session-token                        the chat's session for .env's account, made on this Mac
  docker-chats [retire]                the one-time upgrade of a chat that ran in Docker: its
                                       conversations into the chat, then the old chat container off
  mac-setup stack-ready|revision-matches REV|spawn-resident HOST LOG|retire-monitors
  mac-setup spawn-detached LOG PIDFILE|- PROGRAM [ARGS]
                                       the python3 heredocs of scripts/mac-setup.sh";
