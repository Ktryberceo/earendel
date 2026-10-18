// Reference solution for ml-logreg-rust (proves verify_real.py passes correct code).
use std::env;
use std::fs;
use std::process;

struct Model {
    means: Vec<f64>,
    stds: Vec<f64>,
    weights: Vec<f64>,
    bias: f64,
}

fn die(message: &str) -> ! {
    eprintln!("error: {}", message);
    process::exit(2);
}

fn usage() -> ! {
    die("usage: main train <data.csv> <model-file> [--lr R] [--epochs N] [--l2 L] | main predict <model-file> <data.csv>");
}

/// Reads a CSV with a header; returns (header, rows).
fn read_csv(path: &str) -> (Vec<String>, Vec<Vec<f64>>) {
    let text = fs::read_to_string(path).unwrap_or_else(|e| die(&format!("cannot read {}: {}", path, e)));
    let mut lines = text.lines().enumerate().filter(|(_, l)| !l.trim().is_empty());
    let header: Vec<String> = match lines.next() {
        Some((_, h)) => h.split(',').map(|s| s.trim().to_string()).collect(),
        None => die(&format!("{} is empty", path)),
    };
    let mut rows = Vec::new();
    for (index, line) in lines {
        let values: Result<Vec<f64>, _> = line.split(',').map(|s| s.trim().parse::<f64>()).collect();
        let values = values.unwrap_or_else(|_| die(&format!("{} line {}: non-numeric value", path, index + 1)));
        if values.len() != header.len() {
            die(&format!("{} line {}: {} columns, expected {}", path, index + 1, values.len(), header.len()));
        }
        if values.iter().any(|v| !v.is_finite()) {
            die(&format!("{} line {}: value is not finite", path, index + 1));
        }
        rows.push(values);
    }
    if rows.is_empty() {
        die(&format!("{} has no data rows", path));
    }
    (header, rows)
}

fn sigmoid(z: f64) -> f64 {
    if z >= 0.0 {
        1.0 / (1.0 + (-z).exp())
    } else {
        let e = z.exp();
        e / (1.0 + e)
    }
}

/// log(1 + exp(-z)) for label 1 and log(1 + exp(z)) for label 0, computed stably.
fn log_loss(z: f64, y: f64) -> f64 {
    let softplus = |t: f64| if t > 0.0 { t + (-t).exp().ln_1p() } else { t.exp().ln_1p() };
    if y > 0.5 { softplus(-z) } else { softplus(z) }
}

fn clamp_probability(p: f64) -> f64 {
    p.max(1e-300).min(1.0 - 1e-16)
}

impl Model {
    fn standardize(&self, row: &[f64]) -> Vec<f64> {
        row.iter().enumerate().map(|(i, v)| (v - self.means[i]) / self.stds[i]).collect()
    }

    fn logit(&self, z: &[f64]) -> f64 {
        self.bias + z.iter().zip(&self.weights).map(|(a, b)| a * b).sum::<f64>()
    }

    fn save(&self, path: &str) {
        let join = |v: &[f64]| v.iter().map(|x| format!("{:e}", x)).collect::<Vec<_>>().join(" ");
        let text = format!("logreg {}\n{}\n{}\n{}\n{:e}\n", self.means.len(), join(&self.means), join(&self.stds),
                           join(&self.weights), self.bias);
        fs::write(path, text).unwrap_or_else(|e| die(&format!("cannot write {}: {}", path, e)));
    }

    fn load(path: &str) -> Model {
        let text = fs::read_to_string(path).unwrap_or_else(|e| die(&format!("cannot read {}: {}", path, e)));
        let lines: Vec<&str> = text.lines().collect();
        let bad = || -> ! { die(&format!("{} is not a model file", path)) };
        if lines.len() < 5 || !lines[0].starts_with("logreg ") {
            bad();
        }
        let n: usize = lines[0][7..].trim().parse().unwrap_or_else(|_| bad());
        let parse = |line: &str| -> Vec<f64> {
            let v: Vec<f64> = line.split_whitespace().map(|s| s.parse().unwrap_or_else(|_| bad())).collect();
            if v.len() != n { bad() }
            v
        };
        Model { means: parse(lines[1]), stds: parse(lines[2]), weights: parse(lines[3]),
                bias: lines[4].trim().parse().unwrap_or_else(|_| bad()) }
    }
}

fn train(args: &[String]) {
    if args.len() < 2 {
        usage();
    }
    let (mut lr, mut epochs, mut l2) = (0.1f64, 2000usize, 0.001f64);
    let mut i = 2;
    while i < args.len() {
        let value = args.get(i + 1).unwrap_or_else(|| usage());
        match args[i].as_str() {
            "--lr" => lr = value.parse().unwrap_or_else(|_| usage()),
            "--epochs" => epochs = value.parse().unwrap_or_else(|_| usage()),
            "--l2" => l2 = value.parse().unwrap_or_else(|_| usage()),
            _ => usage(),
        }
        i += 2;
    }
    let (header, rows) = read_csv(&args[0]);
    if header.len() < 2 || header[header.len() - 1] != "label" {
        die("the last column of the training file must be named label");
    }
    let d = header.len() - 1;
    let n = rows.len() as f64;
    let mut labels = Vec::new();
    for (index, row) in rows.iter().enumerate() {
        let y = row[d];
        if y != 0.0 && y != 1.0 {
            die(&format!("data row {}: label {} is not 0 or 1", index + 1, y));
        }
        labels.push(y);
    }
    let mut means = vec![0.0; d];
    let mut stds = vec![0.0; d];
    for j in 0..d {
        means[j] = rows.iter().map(|r| r[j]).sum::<f64>() / n;
        let var = rows.iter().map(|r| (r[j] - means[j]).powi(2)).sum::<f64>() / n;
        stds[j] = if var.sqrt() > 1e-12 { var.sqrt() } else { 1.0 };
    }
    let mut model = Model { means, stds, weights: vec![0.0; d], bias: 0.0 };
    let data: Vec<Vec<f64>> = rows.iter().map(|r| model.standardize(&r[..d])).collect();
    for _ in 0..epochs {
        let mut grad_w = vec![0.0; d];
        let mut grad_b = 0.0;
        for (z, y) in data.iter().zip(&labels) {
            let err = sigmoid(model.logit(z)) - y;
            for j in 0..d {
                grad_w[j] += err * z[j];
            }
            grad_b += err;
        }
        for j in 0..d {
            model.weights[j] -= lr * (grad_w[j] / n + l2 * model.weights[j]);
        }
        model.bias -= lr * grad_b / n;
    }
    let loss = data.iter().zip(&labels).map(|(z, y)| log_loss(model.logit(z), *y)).sum::<f64>() / n;
    model.save(&args[1]);
    println!("loss {:.6}", loss);
}

fn predict(args: &[String]) {
    if args.len() != 2 {
        usage();
    }
    let model = Model::load(&args[0]);
    let (header, rows) = read_csv(&args[1]);
    if header.len() != model.means.len() {
        die(&format!("{} has {} columns, the model expects {}", args[1], header.len(), model.means.len()));
    }
    let mut out = String::new();
    for row in &rows {
        let p = clamp_probability(sigmoid(model.logit(&model.standardize(row))));
        out.push_str(&format!("{:.9e}\n", p));
    }
    print!("{}", out);
}

fn main() {
    let args: Vec<String> = env::args().collect();
    match args.get(1).map(String::as_str) {
        Some("train") => train(&args[2..]),
        Some("predict") => predict(&args[2..]),
        _ => usage(),
    }
}
