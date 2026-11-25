//! clap + serde/serde_json + regex + chrono + rand + csv + rayon + anyhow in one small CLI.
use anyhow::{Context, Result};
use clap::Parser;
use rand::RngExt; // rand 0.10: random_range lives in RngExt (0.8: Rng::gen_range)
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

#[derive(Parser)]
struct Args {
    /// How many random rows to generate.
    #[arg(long, default_value_t = 5)]
    rows: usize,
}

#[derive(Serialize, Deserialize, Debug)]
struct Row {
    name: String,
    score: u32,
}

fn main() -> Result<()> {
    let args = Args::parse();
    let mut rng = rand::rng();
    let mut w = csv::Writer::from_writer(vec![]);
    for i in 0..args.rows {
        w.serialize(Row { name: format!("p{i}"), score: rng.random_range(0..100) })?;
    }
    let data = String::from_utf8(w.into_inner()?)?;
    let rows: Vec<Row> = csv::Reader::from_reader(data.as_bytes()).deserialize().collect::<Result<_, _>>()?;
    let total: u32 = rows.par_iter().map(|r| r.score).sum();
    let re = regex::Regex::new(r"^p\d+$")?;
    anyhow::ensure!(rows.iter().all(|r| re.is_match(&r.name)), "bad names");
    let json = serde_json::to_string(&rows).context("json")?;
    let back: Vec<Row> = serde_json::from_str(&json)?;
    println!("smoke-cli: rows={} total={} json_ok={} at {}", rows.len(), total, back.len() == rows.len(), chrono::Utc::now().format("%Y-%m-%d"));
    Ok(())
}
