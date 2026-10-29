//! `_inspect_database`: schema/counts metadata of a private, closed SQLite copy. Never row
//! values or paths.

use pycompat::pyre;

use crate::db::{Db, Value};
use crate::fsx::{self, Identity};
use crate::pyjson::{self, Val};
use crate::pypath::PyPath;
use crate::{hash, DataError, MAX_DB_BYTES};

/// `_NAME`.
pub(crate) fn is_name(text: &str) -> bool {
    pyre!(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z").is_fullmatch(text)
}

fn text_of(value: &Value) -> Result<&str, DataError> {
    // A non-text name/type: Python's re raises TypeError, which nothing catches.
    value.as_text().ok_or(DataError("TypeError"))
}

/// The value as `json.dumps` writes it inside the schema hash input.
fn json_of(value: &Value) -> Result<Val, DataError> {
    Ok(match value {
        Value::Null => Val::Null,
        Value::Int(i) => Val::int(*i),
        Value::Real(f) => Val::Float(*f),
        Value::Text(s) => Val::Str(s.clone()),
        Value::Blob(_) => return Err(DataError("TypeError")), // bytes is not JSON serializable
    })
}

fn invalid(_: crate::db::SqlError) -> DataError {
    DataError("invalid_sqlite")
}

/// `_inspect_database(path)` → (metadata, identity).
pub fn inspect_database(path: &PyPath) -> Result<(Val, Identity), DataError> {
    #[cfg(test)]
    {
        let result = inspect_real(path);
        if let Ok((metadata, _)) = &result {
            crate::hooks::after_inspect(path, metadata);
        }
        result
    }
    #[cfg(not(test))]
    inspect_real(path)
}

fn inspect_real(path: &PyPath) -> Result<(Val, Identity), DataError> {
    let (raw, identity) = fsx::read(path, MAX_DB_BYTES, true, true, None)?;
    if !raw.starts_with(b"SQLite format 3\x00") {
        return Err(DataError("invalid_sqlite"));
    }
    let (version, tables, schema_hash) = {
        let uri = format!("{}?mode=ro&immutable=1", path.as_uri());
        let connection = Db::connect(uri.as_bytes(), true, 5000).map_err(invalid)?;
        connection.disable_load_extension();
        let check = connection.fetchall("PRAGMA integrity_check").map_err(invalid)?;
        if !(check.len() == 1 && check[0].len() == 1 && check[0][0].as_text() == Some("ok")) {
            return Err(DataError("invalid_sqlite"));
        }
        let version = connection
            .fetchone("PRAGMA user_version")
            .map_err(invalid)?
            .and_then(|row| row[0].as_int())
            .ok_or(DataError("invalid_sqlite"))?;
        if !(0..2147483647).contains(&version) {
            return Err(DataError("version_limit"));
        }
        let objects = connection
            .fetchall("SELECT type,name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name")
            .map_err(invalid)?;
        if objects.len() > 64 {
            return Err(DataError("schema_limit"));
        }
        let mut tables = Vec::new();
        for object in &objects {
            let (kind, name, sql) = (&object[0], &object[1], &object[2]);
            let name = text_of(name)?;
            if !is_name(name) {
                return Err(DataError("schema_identifier"));
            }
            let is_trigger = kind.as_text() == Some("trigger");
            let is_virtual = || -> Result<bool, DataError> {
                Ok(match sql {
                    Value::Null => false,
                    Value::Text(s) if s.is_empty() => false,
                    Value::Text(s) => pyre!(r"\s*CREATE\s+VIRTUAL\s+TABLE\b", pycompat::re::I).is_match(s),
                    Value::Int(0) => false,
                    Value::Real(f) if *f == 0.0 => false,
                    Value::Blob(b) if b.is_empty() => false,
                    _ => return Err(DataError("TypeError")),
                })
            };
            if is_trigger || is_virtual()? {
                return Err(DataError("unsupported_schema"));
            }
            if !matches!(kind.as_text(), Some("table" | "index" | "view")) {
                return Err(DataError("unsupported_schema"));
            }
            if kind.as_text() != Some("table") {
                continue;
            }
            let mut columns = Vec::new();
            for row in connection.fetchall(&format!("PRAGMA table_info(\"{name}\")")).map_err(invalid)? {
                let column = text_of(&row[1])?;
                let declared = text_of(&row[2])?;
                if !is_name(column)
                    || pycompat::text::len(declared) > 64
                    || !pyre!(r"[A-Za-z0-9_ (),]*").is_fullmatch(declared)
                {
                    return Err(DataError("schema_identifier"));
                }
                let not_null = row[3].as_int().ok_or(DataError("invalid_sqlite"))?;
                let primary = row[5].as_int().ok_or(DataError("invalid_sqlite"))?;
                columns.push(Val::dict(vec![
                    ("name", Val::str(column)),
                    ("type", Val::str(declared.to_ascii_uppercase())),
                    ("not_null", Val::Bool(not_null != 0)),
                    ("primary_key", Val::int(primary)),
                ]));
            }
            if columns.is_empty() || columns.len() > 64 {
                return Err(DataError("schema_limit"));
            }
            let count = connection
                .fetchone(&format!("SELECT COUNT(*) FROM \"{name}\""))
                .map_err(invalid)?
                .and_then(|row| row[0].as_int())
                .ok_or(DataError("invalid_sqlite"))?;
            tables.push(Val::dict(vec![
                ("name", Val::str(name)),
                ("columns", Val::List(columns)),
                ("row_count", Val::int(count)),
            ]));
        }
        let mut triples = Vec::new();
        for object in &objects {
            triples.push(Val::List(vec![json_of(&object[0])?, json_of(&object[1])?, json_of(&object[2])?]));
        }
        let schema_hash = hash(pyjson::dumps(&Val::List(triples), false).as_bytes());
        (version, tables, schema_hash)
    };
    let (again, current_identity) = fsx::read(path, MAX_DB_BYTES, true, true, None)?;
    if identity != current_identity || raw != again {
        return Err(DataError("file_changed"));
    }
    Ok((
        Val::dict(vec![
            ("sha256", Val::str(hash(&raw))),
            ("size", Val::int(raw.len() as i64)),
            ("user_version", Val::int(version)),
            ("schema_sha256", Val::str(schema_hash)),
            ("tables", Val::List(tables)),
        ]),
        identity,
    ))
}
