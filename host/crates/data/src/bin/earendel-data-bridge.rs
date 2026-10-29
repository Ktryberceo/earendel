//! Test tooling for `tests/rust_port/data/differential.py`: one JSON request per stdin line,
//! one JSON reply per stdout line (sorted keys, compact, ensure_ascii, like the Python side).
//! Never part of the product.

use std::io::{BufRead, Write};
use std::sync::atomic::AtomicBool;

use earendel_data::pyjson::{self, Val};
use earendel_data::{DataError, DataStore, Migration};
use num_traits::ToPrimitive;

fn err(e: DataError) -> Val {
    Val::dict(vec![("error", Val::str(e.0))])
}

fn s(req: &Val, key: &str) -> String {
    req.get(key).and_then(Val::as_str).unwrap_or_default().to_string()
}

fn i(req: &Val, key: &str) -> i64 {
    match req.get(key) {
        Some(Val::Int(v)) => v.to_i64().unwrap_or(i64::MAX),
        _ => 0,
    }
}

fn f(req: &Val, key: &str) -> f64 {
    match req.get(key) {
        Some(Val::Int(v)) => v.to_f64().unwrap_or(0.0),
        Some(Val::Float(v)) => *v,
        _ => 30.0,
    }
}

fn b(req: &Val, key: &str) -> bool {
    req.get(key).is_some_and(Val::truthy)
}

fn wrap(result: Result<Val, DataError>) -> Val {
    match result {
        Ok(v) => Val::dict(vec![("ok", v)]),
        Err(e) => err(e),
    }
}

fn main() {
    let mut stores: Vec<DataStore> = Vec::new();
    let mut migrations: Vec<Option<Migration>> = Vec::new();
    let stdin = std::io::stdin();
    let mut out = std::io::stdout().lock();
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        let req = pyjson::loads_str(&line).expect("request");
        let cancel = AtomicBool::new(b(&req, "cancel"));
        let store = || &stores[i(&req, "store") as usize];
        let mig = |migrations: &Vec<Option<Migration>>| -> Option<usize> {
            let n = i(&req, "migration") as usize;
            migrations.get(n).and_then(|m| m.as_ref()).map(|_| n)
        };
        let reply = match s(&req, "op").as_str() {
            "store" => match DataStore::new(s(&req, "root")) {
                Ok(st) => {
                    stores.push(st);
                    Val::dict(vec![("ok", Val::int(stores.len() as i64 - 1))])
                }
                Err(e) => err(e),
            },
            "inspect" => wrap(store().inspect(&s(&req, "data_id"))),
            "import" => wrap(store().import_selected(s(&req, "source"), b(&req, "closed"), Some(&cancel))),
            "prepare" => {
                let sql = req.get("sql").and_then(Val::as_str).map(str::to_string);
                match store().prepare_migration(&s(&req, "data_id"), sql.as_deref(), s(&req, "private"), i(&req, "expected"), Some(&cancel)) {
                    Ok(m) => {
                        let fields = Val::dict(vec![
                            ("migration", Val::int(migrations.len() as i64)),
                            ("directory", Val::str(m.directory().to_string_lossy())),
                            ("database", Val::str(m.database().to_string_lossy())),
                            ("sql", Val::str(m.sql().to_string_lossy())),
                            ("data_id", Val::str(m.data_id())),
                            ("base_version", Val::int(m.base_version())),
                            ("input_sha256", Val::str(m.input_sha256())),
                            ("sql_sha256", Val::str(m.sql_sha256())),
                        ]);
                        migrations.push(Some(m));
                        Val::dict(vec![("ok", fields)])
                    }
                    Err(e) => err(e),
                }
            }
            op @ ("run_stage" | "verify" | "promote" | "recover" | "discard") => match mig(&migrations) {
                None => err(DataError("no_migration")),
                Some(n) => {
                    let m = migrations[n].as_ref().unwrap();
                    let execution = req.get("execution").cloned().unwrap_or(Val::Null);
                    match op {
                        "run_stage" => Val::dict(vec![("ok", earendel_data::run_stage_for_test(m, Some(&cancel), f(&req, "seconds")))]),
                        "verify" => wrap(store().verify_stage(m, &execution, Some(&cancel))),
                        "promote" => wrap(store().promote(m, &execution, Some(&cancel))),
                        "recover" => wrap(store().recover_promotion(m)),
                        _ => wrap(store().discard(m).map(|_| Val::Null)),
                    }
                }
            },
            "rollback" => wrap(store().rollback(&s(&req, "data_id"), Some(&cancel))),
            "read" => {
                let path = earendel_data::pypath::PyPath::new(s(&req, "path"));
                wrap(earendel_data::fsx::read(&path, i(&req, "limit") as u64, b(&req, "private"), b(&req, "sidecars"), None).map(|(raw, _)| {
                    Val::dict(vec![("sha256", Val::str(earendel_data::hash(&raw))), ("size", Val::int(raw.len() as i64))])
                }))
            }
            "directory" => {
                let path = earendel_data::pypath::PyPath::new(s(&req, "path"));
                wrap(earendel_data::fsx::directory(&path, b(&req, "create")).map(|p| Val::str(p.to_path_buf().to_string_lossy())))
            }
            "inspect_database" => {
                let path = earendel_data::pypath::PyPath::new(s(&req, "path"));
                wrap(earendel_data::inspect_database(&path).map(|(m, _)| m))
            }
            "diagnostic" => {
                let code = req.get("code").cloned().unwrap_or(Val::Null);
                let name = req.get("name").cloned().unwrap_or(Val::Null);
                Val::dict(vec![("ok", earendel_data::sqlite_diagnostic(&code, &name, &s(&req, "message")))])
            }
            "facts" => Val::dict(vec![(
                "ok",
                Val::dict(vec![
                    ("runner_sha256", Val::str(earendel_data::RUNNER_SHA256)),
                    ("sqlite_version", Val::str(earendel_data::db::sqlite_version())),
                    (
                        "compile_options",
                        Val::List(
                            earendel_data::sqlite_build::compile_options()
                                .into_iter()
                                .filter(|o| !o.starts_with("COMPILER=") && !earendel_data::sqlite_build::API_ONLY_OPTIONS.contains(&o.as_str()))
                                .map(Val::Str)
                                .collect(),
                        ),
                    ),
                ]),
            )]),
            other => err(DataError(if other.is_empty() { "no_op" } else { "unknown_op" })),
        };
        writeln!(out, "{}", pyjson::dumps(&reply, true)).expect("stdout");
        out.flush().expect("stdout");
    }
}
