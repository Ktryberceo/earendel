//! A reader for a GGUF file's metadata (the header only, never the tensors): the chat template
//! and the attention shape, for `/api/show` capabilities and the KV-cache estimate.

use serde_json::{json, Map, Value};
use std::io::{BufReader, Read};
use std::path::Path;

fn read<const N: usize>(r: &mut impl Read) -> std::io::Result<[u8; N]> {
    let mut b = [0u8; N];
    r.read_exact(&mut b)?;
    Ok(b)
}

fn u32_(r: &mut impl Read) -> std::io::Result<u32> {
    Ok(u32::from_le_bytes(read::<4>(r)?))
}

fn u64_(r: &mut impl Read) -> std::io::Result<u64> {
    Ok(u64::from_le_bytes(read::<8>(r)?))
}

fn string(r: &mut impl Read) -> std::io::Result<String> {
    let n = u64_(r)?;
    if n > 1 << 26 {
        return Err(std::io::Error::other("GGUF string too long"));
    }
    let mut b = vec![0u8; n as usize];
    r.read_exact(&mut b)?;
    Ok(String::from_utf8_lossy(&b).into_owned())
}

/// One value; arrays are skipped (`Null`) except their length.
fn value(r: &mut impl Read, t: u32) -> std::io::Result<Value> {
    Ok(match t {
        0 => json!(read::<1>(r)?[0]),
        1 => json!(read::<1>(r)?[0] as i8),
        2 => json!(u16::from_le_bytes(read::<2>(r)?)),
        3 => json!(i16::from_le_bytes(read::<2>(r)?)),
        4 => json!(u32_(r)?),
        5 => json!(i32::from_le_bytes(read::<4>(r)?)),
        6 => json!(f32::from_le_bytes(read::<4>(r)?)),
        7 => json!(read::<1>(r)?[0] != 0),
        8 => json!(string(r)?),
        9 => {
            let et = u32_(r)?;
            let n = u64_(r)?;
            for _ in 0..n {
                value(r, et)?;
            }
            Value::Null
        }
        10 => json!(u64_(r)?),
        11 => json!(i64::from_le_bytes(read::<8>(r)?)),
        12 => json!(f64::from_le_bytes(read::<8>(r)?)),
        _ => return Err(std::io::Error::other(format!("unknown GGUF type {t}"))),
    })
}

/// The scalar metadata of a GGUF file.
pub fn metadata(path: &Path) -> std::io::Result<Map<String, Value>> {
    let mut r = BufReader::with_capacity(1 << 20, std::fs::File::open(path)?);
    if &read::<4>(&mut r)? != b"GGUF" {
        return Err(std::io::Error::other("not a GGUF file"));
    }
    let _version = u32_(&mut r)?;
    let _tensors = u64_(&mut r)?;
    let keys = u64_(&mut r)?;
    let mut out = Map::new();
    for _ in 0..keys {
        let k = string(&mut r)?;
        let t = u32_(&mut r)?;
        let v = value(&mut r, t)?;
        if !v.is_null() {
            out.insert(k, v);
        }
    }
    Ok(out)
}

/// KV cache bytes per token at f16, from the attention shape (hybrid models count only their
/// full-attention layers: one in `full_attention_interval`).
pub fn kv_bytes_per_token(meta: &Map<String, Value>) -> Option<u64> {
    let arch = meta.get("general.architecture")?.as_str()?;
    let g = |k: &str| meta.get(&format!("{arch}.{k}")).and_then(Value::as_u64);
    let layers = g("block_count")?;
    let heads = g("attention.head_count_kv")?;
    let k = g("attention.key_length")?;
    let v = g("attention.value_length").unwrap_or(k);
    let full = match g("full_attention_interval") {
        Some(i) if i > 0 => layers / i,
        _ => layers,
    };
    Some(full * heads * (k + v) * 2)
}

/// Bytes of one KV value of `cache_type` as a fraction (llama-server's `--cache-type-k/v`).
fn type_size(cache_type: &str) -> Option<(u64, u64)> {
    Some(match cache_type {
        "f32" => (4, 1),
        "f16" | "bf16" => (2, 1),
        "q8_0" => (34, 32),
        "q5_0" | "q5_1" => (if cache_type == "q5_0" { 22 } else { 24 }, 32),
        "q4_0" | "iq4_nl" => (18, 32),
        "q4_1" => (20, 32),
        _ => return None,
    })
}

/// The KV cache at `ctx` tokens with keys and values of `cache_type`.
pub fn kv_bytes(meta: &Map<String, Value>, ctx: u32, cache_type: &str) -> Option<u64> {
    let (num, den) = type_size(cache_type)?;
    Some(kv_bytes_per_token(meta)? / 2 * ctx as u64 * num / den)
}
