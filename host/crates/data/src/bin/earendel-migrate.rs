//! `earendel-migrate DATABASE SQL INPUT_SHA256 SQL_SHA256 VERSION`: the migration runner the
//! host runs inside the probed sandbox, replacing `python -I -B -c RUNNER_SOURCE ...`.
//! Same contract: one JSON line on stdout (sorted keys, compact), exit 0 when `ok`, else 1.
//! A missing argument or a non-integer VERSION is Python's uncaught IndexError/ValueError:
//! a message on stderr, nothing on stdout, exit 1.

use std::io::Write;

fn main() {
    let args: Vec<std::ffi::OsString> = std::env::args_os().collect();
    if args.len() < 6 {
        eprintln!("IndexError: list index out of range");
        std::process::exit(1);
    }
    let text = |i: usize| args[i].to_string_lossy().into_owned();
    let Some(version) = earendel_data::runner::parse_int(&text(5)) else {
        eprintln!("ValueError: invalid literal for int() with base 10");
        std::process::exit(1);
    };
    let result = earendel_data::run(&args[1], &args[2], &text(3), &text(4), &version, None, 30.0);
    let ok = matches!(result.get("ok"), Some(earendel_data::Val::Bool(true)));
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{}", earendel_data::pyjson::dumps(&result, true));
    let _ = out.flush();
    std::process::exit(if ok { 0 } else { 1 });
}
