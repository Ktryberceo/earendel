// Reference solution for ml-pca-rust (proves verify_real.py passes correct code).
use std::env;
use std::fs;
use std::process;

fn die(message: &str) -> ! {
    eprintln!("errore: {}", message);
    process::exit(2);
}

fn read_matrix(path: &str) -> Vec<Vec<f64>> {
    let text = fs::read_to_string(path).unwrap_or_else(|e| die(&format!("impossibile leggere {}: {}", path, e)));
    let mut rows: Vec<Vec<f64>> = Vec::new();
    for (index, line) in text.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let row: Result<Vec<f64>, _> = line.split(',').map(|s| s.trim().parse::<f64>()).collect();
        let row = row.unwrap_or_else(|_| die(&format!("riga {}: valore non numerico", index + 1)));
        if row.iter().any(|v| !v.is_finite()) {
            die(&format!("riga {}: valore non finito", index + 1));
        }
        if let Some(first) = rows.first() {
            if first.len() != row.len() {
                die(&format!("riga {}: {} colonne invece di {}", index + 1, row.len(), first.len()));
            }
        }
        rows.push(row);
    }
    if rows.len() < 2 {
        die("servono almeno 2 righe");
    }
    rows
}

fn covariance(rows: &[Vec<f64>]) -> Vec<Vec<f64>> {
    let n = rows.len();
    let d = rows[0].len();
    let means: Vec<f64> = (0..d).map(|j| rows.iter().map(|r| r[j]).sum::<f64>() / n as f64).collect();
    let centred: Vec<Vec<f64>> = rows.iter().map(|r| r.iter().zip(&means).map(|(v, m)| v - m).collect()).collect();
    let mut c = vec![vec![0.0; d]; d];
    for r in &centred {
        for i in 0..d {
            for j in 0..d {
                c[i][j] += r[i] * r[j];
            }
        }
    }
    for row in c.iter_mut() {
        for v in row.iter_mut() {
            *v /= (n - 1) as f64;
        }
    }
    c
}

fn mat_vec(c: &[Vec<f64>], v: &[f64]) -> Vec<f64> {
    c.iter().map(|row| row.iter().zip(v).map(|(a, b)| a * b).sum()).collect()
}

fn norm(v: &[f64]) -> f64 {
    v.iter().map(|x| x * x).sum::<f64>().sqrt()
}

fn dominant(c: &[Vec<f64>]) -> Vec<f64> {
    let d = c.len();
    let mut v: Vec<f64> = (0..d).map(|i| 1.0 + 0.1 * i as f64).collect();
    let n0 = norm(&v);
    v.iter_mut().for_each(|x| *x /= n0);
    for _ in 0..10000 {
        let w = mat_vec(c, &v);
        let length = norm(&w);
        if length < 1e-300 {
            break;
        }
        let w: Vec<f64> = w.iter().map(|x| x / length).collect();
        let change = w.iter().zip(&v).map(|(a, b)| (a - b).abs()).fold(0.0, f64::max);
        v = w;
        if change < 1e-12 {
            break;
        }
    }
    v
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 {
        die("uso: main <dati.csv> <k>");
    }
    let rows = read_matrix(&args[1]);
    let d = rows[0].len();
    let k: usize = args[2].parse().unwrap_or_else(|_| die("k deve essere un intero"));
    if k < 1 || k > d {
        die(&format!("k deve essere tra 1 e {}", d));
    }
    let mut c = covariance(&rows);
    let trace: f64 = (0..d).map(|i| c[i][i]).sum();
    let mut out = String::new();
    for i in 0..k {
        let mut v = dominant(&c);
        let lambda: f64 = v.iter().zip(mat_vec(&c, &v)).map(|(a, b)| a * b).sum();
        for a in 0..d {
            for b in 0..d {
                c[a][b] -= lambda * v[a] * v[b];
            }
        }
        let mut biggest = 0;
        for j in 1..d {
            if v[j].abs() > v[biggest].abs() + 1e-12 {
                biggest = j;
            }
        }
        if v[biggest] < 0.0 {
            v.iter_mut().for_each(|x| *x = -*x);
        }
        let ratio = if trace > 0.0 { lambda / trace } else { 0.0 };
        let coords: Vec<String> = v.iter().map(|x| format!("{:.6}", x)).collect();
        out.push_str(&format!("PC{} {:.6} {}\n", i + 1, ratio, coords.join(",")));
    }
    print!("{}", out);
}
