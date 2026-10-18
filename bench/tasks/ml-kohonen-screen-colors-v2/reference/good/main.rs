// Reference for ml-kohonen-screen-colors-v2: the Medium tool-loop app of 2026-10-18, fixed where it
// failed on the real screen. Its ring neighbours were pulled at half the winner's rate and the rate
// stayed near 0.5 for minutes, so a neuron winning a small colour (the app's own dark window, 6 %)
// was dragged back to its big neighbour and merged with it. Here neighbours move at a tenth of the
// winner's rate, the rate settles at 0.05 within a minute, and pixels are visited in a scrambled
// order. Proves verify_real.py can pass.
mod earendel_macos;
use earendel_macos::{Application, Canvas, Color, Key, ScreenSampler};

/// Number of Kohonen neurons (color prototypes).
const NEURONS: usize = 16;
/// Initial learning rate.
const LR_START: f64 = 0.3;
/// Minimum learning rate (floor).
const LR_MIN: f64 = 0.05;
/// Learning rate decays by this factor per sample.
const LR_DECAY: f64 = 0.95;
/// A neuron counts as a perceived color if it wins at least this share of pixels.
const MIN_SHARE: f64 = 0.03;
/// Neurons whose weights are closer than this (Euclidean RGB distance) are merged.
const MERGE_DIST: f64 = 24.0;

/// One neuron of the Kohonen map: an RGB weight in 0..=255.
#[derive(Debug, Clone, Copy, PartialEq)]
struct Neuron {
    r: f64,
    g: f64,
    b: f64,
}

/// A 1-D Kohonen map of `NEURONS` neurons.
#[derive(Debug, Clone)]
struct KohonenMap {
    weights: Vec<Neuron>,
    learning_rate: f64,
    samples: u64,
}

impl KohonenMap {
    /// Initial weights: evenly spread across the RGB cube.
    fn new() -> Self {
        // A 2 x 4 x 2 grid over the RGB cube: every region, dark ones included, starts with a
        // neuron, so no colour cluster is left to a neuron that already serves another one.
        let weights = (0..NEURONS)
            .map(|i| Neuron {
                r: [40.0, 215.0][i % 2],
                g: [30.0, 100.0, 170.0, 240.0][(i / 2) % 4],
                b: [40.0, 215.0][i / 8],
            })
            .collect();
        Self {
            weights,
            learning_rate: LR_START,
            samples: 0,
        }
    }

    /// Reset to the initial weights and learning rate.
    fn reset(&mut self) {
        *self = Self::new();
    }

    /// Index of the neuron whose weight is closest to the pixel (minimum RGB distance).
    fn best_match(&self, pixel: [u8; 3]) -> usize {
        let (pr, pg, pb) = (pixel[0] as f64, pixel[1] as f64, pixel[2] as f64);
        let mut best = 0usize;
        let mut best_d = f64::INFINITY;
        for (i, w) in self.weights.iter().enumerate() {
            let dr = w.r - pr;
            let dg = w.g - pg;
            let db = w.b - pb;
            let d = (dr * dr + dg * dg + db * db).sqrt();
            if d < best_d {
                best_d = d;
                best = i;
            }
        }
        best
    }

    /// Train on one sample: for every pixel move the winner and its two
    /// neighbours toward the pixel, then decay the learning rate.
    fn train(&mut self, pixels: &[[u8; 3]]) {
        let lr = self.learning_rate;
        // Visit the pixels in a scrambled order (multiplicative stride, coprime with the length) so a
        // neuron's weight averages its colour instead of following the last screen rows.
        let n = pixels.len();
        let stride = if n > 1 { (1..n).rev().map(|k| (k * 7919) % n).find(|&s| s > 0 && gcd(s, n) == 1).unwrap_or(1) } else { 1 };
        for step in 0..n {
            let pixel = pixels[(step * stride) % n];
            let winner = self.best_match(pixel);
            for offset in [0i64, -1i64, 1i64] {
                let idx = (winner as i64 + offset).rem_euclid(NEURONS as i64) as usize;
                let w = &mut self.weights[idx];
                let strength = if offset == 0 { lr } else { lr * 0.1 };
                w.r += strength * (pixel[0] as f64 - w.r);
                w.g += strength * (pixel[1] as f64 - w.g);
                w.b += strength * (pixel[2] as f64 - w.b);
            }
        }
        self.learning_rate = (self.learning_rate * LR_DECAY).max(LR_MIN);
        self.samples += 1;
    }
}

fn gcd(a: usize, b: usize) -> usize { if b == 0 { a } else { gcd(b, a % b) } }

/// One perceived color: a merged group of neurons.
#[derive(Debug, Clone, PartialEq)]
struct PerceivedColor {
    r: u8,
    g: u8,
    b: u8,
    share: f64,
}

/// Count how many pixels each neuron wins, then keep the neurons that win at
/// least `MIN_SHARE` of the pixels, merging neurons whose weights are closer
/// than `MERGE_DIST` (summing their shares). Result sorted by share, descending.
fn perceived_colors(map: &KohonenMap, pixels: &[[u8; 3]]) -> Vec<PerceivedColor> {
    let total = pixels.len() as f64;
    if total == 0.0 {
        return Vec::new();
    }
    let mut wins = vec![0usize; NEURONS];
    for &pixel in pixels {
        wins[map.best_match(pixel)] += 1;
    }
    let mut candidates: Vec<(usize, f64)> = wins
        .iter()
        .enumerate()
        .filter(|(_, &count)| count as f64 / total >= MIN_SHARE)
        .map(|(i, &count)| (i, count as f64 / total))
        .collect();
    candidates.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap());

    let mut merged: Vec<PerceivedColor> = Vec::new();
    let mut used = vec![false; NEURONS];
    for &(i, share) in candidates.iter() {
        if used[i] {
            continue;
        }
        used[i] = true;
        let wi = map.weights[i];
        let mut r = wi.r;
        let mut g = wi.g;
        let mut b = wi.b;
        let mut total_share = share;
        let mut count = 1.0;
        for &(j, jshare) in candidates.iter() {
            if used[j] {
                continue;
            }
            let wj = map.weights[j];
            let d = ((wi.r - wj.r).powi(2) + (wi.g - wj.g).powi(2) + (wi.b - wj.b).powi(2)).sqrt();
            if d < MERGE_DIST {
                used[j] = true;
                r += wj.r;
                g += wj.g;
                b += wj.b;
                total_share += jshare;
                count += 1.0;
            }
        }
        merged.push(PerceivedColor {
            r: (r / count).round() as u8,
            g: (g / count).round() as u8,
            b: (b / count).round() as u8,
            share: total_share,
        });
    }
    merged.sort_by(|a, b| b.share.partial_cmp(&a.share).unwrap());
    merged
}

/// Application state.
struct App {
    map: KohonenMap,
    colors: Vec<PerceivedColor>,
    last_pixels: Option<Vec<[u8; 3]>>,
    error: Option<String>,
    sampler: Option<ScreenSampler>,
}

impl App {
    fn new(sampler: Option<ScreenSampler>) -> Self {
        Self {
            map: KohonenMap::new(),
            colors: Vec::new(),
            last_pixels: None,
            error: None,
            sampler,
        }
    }

    /// Feed one screen sample: train the map and recompute perceived colors.
    fn ingest(&mut self, pixels: Vec<[u8; 3]>) {
        self.map.train(&pixels);
        self.colors = perceived_colors(&self.map, &pixels);
        self.last_pixels = Some(pixels);
        self.error = None;
    }

    /// Reset the network and clear the current reading.
    fn reset(&mut self) {
        self.map.reset();
        self.colors = Vec::new();
        self.last_pixels = None;
        self.error = None;
    }
}

impl Application for App {
    fn tick(&mut self, _delta: f64) {
        if let Some(sampler) = self.sampler.as_ref() {
            match sampler.latest() {
                Some(Ok(sample)) => self.ingest(sample.pixels),
                Some(Err(text)) => self.error = Some(text),
                None => {}
            }
        }
    }

    fn key(&mut self, key: Key) {
        if key == Key::R {
            self.reset();
        }
    }

    fn render(&mut self, canvas: &Canvas) {
        canvas.clear(Color::rgb(0.12, 0.12, 0.14));
        let white = Color::rgb(0.95, 0.95, 0.95);
        let gray = Color::rgb(0.7, 0.7, 0.72);

        canvas.text(16.0, 14.0, 18.0, "Colori percepiti (mappa di Kohonen)", white);
        canvas.text(16.0, 40.0, 14.0, "Tasto R: azzera la rete", gray);

        if let Some(error) = &self.error {
            canvas.text(16.0, 70.0, 14.0, error, Color::rgb(1.0, 0.4, 0.4));
            return;
        }

        if self.colors.is_empty() {
            canvas.text(16.0, 70.0, 14.0, "In attesa del primo campione dello schermo...", gray);
            return;
        }

        canvas.text(16.0, 70.0, 20.0, &format!("Colori percepiti: {}", self.colors.len()), white);

        let mut y = 104.0;
        for color in &self.colors {
            let swatch = Color::rgb(color.r as f64 / 255.0, color.g as f64 / 255.0, color.b as f64 / 255.0);
            canvas.rect(16.0, y, 28.0, 28.0, swatch);
            let label = format!(
                "R {}  G {}  B {}   {:.1}%",
                color.r, color.g, color.b, color.share * 100.0
            );
            canvas.text(54.0, y + 6.0, 14.0, &label, white);
            y += 36.0;
        }
    }
}

fn main() -> Result<(), String> {
    let app = App::new(Some(ScreenSampler::start(160, 100, 0.5)));
    earendel_macos::run("Colori percepiti", 360.0, 560.0, app)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solid(color: [u8; 3], n: usize) -> Vec<[u8; 3]> {
        vec![color; n]
    }

    #[test]
    fn two_pure_colors_give_two_perceived() {
        let mut map = KohonenMap::new();
        let red = [255u8, 0, 0];
        let blue = [0, 0, 255];
        let pixels: Vec<[u8; 3]> = solid(red, 500).into_iter().chain(solid(blue, 500)).collect();
        for _ in 0..30 {
            map.train(&pixels);
        }
        let colors = perceived_colors(&map, &pixels);
        assert_eq!(colors.len(), 2, "expected 2 perceived colors, got {:?}", colors);
        // Sorted by share descending; both should be ~50%.
        assert!((colors[0].share - 0.5).abs() < 0.05);
        assert!((colors[1].share - 0.5).abs() < 0.05);
        // One should be reddish, the other bluish.
        let red_like = colors.iter().any(|c| c.r > 150 && c.g < 100 && c.b < 100);
        let blue_like = colors.iter().any(|c| c.b > 150 && c.r < 100 && c.g < 100);
        assert!(red_like && blue_like, "colors: {:?}", colors);
    }

    #[test]
    fn three_noisy_colors_give_three_perceived() {
        let mut map = KohonenMap::new();
        // Three well-separated base colors with small noise around each.
        let bases = [[200u8, 30, 30], [30, 200, 30], [30, 30, 200]];
        let mut pixels = Vec::new();
        for base in bases {
            for i in 0..400 {
                // Deterministic small noise in -10..=10.
                let n = ((i as i32 * 7) % 21) - 10;
                pixels.push([
                    (base[0] as i32 + n).clamp(0, 255) as u8,
                    (base[1] as i32 - n).clamp(0, 255) as u8,
                    (base[2] as i32 + n / 2).clamp(0, 255) as u8,
                ]);
            }
        }
        for _ in 0..30 {
            map.train(&pixels);
        }
        let colors = perceived_colors(&map, &pixels);
        assert_eq!(colors.len(), 3, "expected 3 perceived colors, got {:?}", colors);
        for c in &colors {
            assert!((c.share - 1.0 / 3.0).abs() < 0.05, "share {} out of range", c.share);
        }
    }

    #[test]
    fn reset_restores_initial_weights() {
        let initial = KohonenMap::new();
        let mut map = KohonenMap::new();
        let pixels = solid([10, 200, 10], 200);
        for _ in 0..20 {
            map.train(&pixels);
        }
        assert_ne!(map.weights, initial.weights, "training should change weights");
        assert!((map.learning_rate - LR_MIN).abs() < 1e-9 || map.learning_rate < LR_START);
        map.reset();
        assert_eq!(map.weights, initial.weights, "reset should restore initial weights");
        assert_eq!(map.learning_rate, LR_START);
        assert_eq!(map.samples, 0);
    }

    #[test]
    fn learning_rate_decays_to_minimum() {
        let mut map = KohonenMap::new();
        let pixels = solid([128, 128, 128], 10);
        for _ in 0..500 {
            map.train(&pixels);
        }
        assert!((map.learning_rate - LR_MIN).abs() < 1e-9, "lr should reach the floor, got {}", map.learning_rate);
    }

    #[test]
    fn app_reset_clears_state() {
        let mut app = App::new(None);
        app.ingest(solid([255, 0, 0], 100));
        assert!(!app.colors.is_empty());
        app.key(Key::R);
        assert!(app.colors.is_empty());
        assert!(app.last_pixels.is_none());
        assert_eq!(app.map.weights, KohonenMap::new().weights);
    }

    #[test]
    fn winner_and_neighbours_move_toward_pixel() {
        let mut map = KohonenMap::new();
        let before: Vec<Neuron> = map.weights.clone();
        let pixel = [255u8, 255, 255];
        let winner = map.best_match(pixel);
        map.train(&[pixel]);
        // Winner must be strictly closer to the pixel than before.
        let d_before = ((before[winner].r - 255.0).powi(2) + (before[winner].g - 255.0).powi(2) + (before[winner].b - 255.0).powi(2)).sqrt();
        let w = map.weights[winner];
        let d_after = ((w.r - 255.0).powi(2) + (w.g - 255.0).powi(2) + (w.b - 255.0).powi(2)).sqrt();
        assert!(d_after < d_before, "winner should move toward the pixel");
        // A neighbour must also have moved (learning happened).
        let left = (winner + NEURONS - 1) % NEURONS;
        assert_ne!(map.weights[left], before[left], "neighbour should move too");
    }
}
