// Deliberately broken: events are timestamped at the first bounce edge instead of the last raw change before the stable period.
// Button debouncer and gesture detector (command-line): raw pin samples in, events out.
use std::io::{self, BufRead, BufWriter, Write};

const DEBOUNCE_MS: u64 = 20;
const LONG_MS: u64 = 800;
const DOUBLE_MS: u64 = 300;

struct Gestures {
    out: Vec<(u64, &'static str)>,
    pressed_at: Option<u64>,
    long_sent: bool,
    // Release time of the last short click that may still open a double click.
    short_release: Option<u64>,
    // The current press completed a double click, so its release cannot open another.
    completes_double: bool,
}

impl Gestures {
    fn new() -> Self {
        Gestures { out: Vec::new(), pressed_at: None, long_sent: false, short_release: None, completes_double: false }
    }

    fn press(&mut self, t: u64) {
        self.out.push((t, "PRESS"));
        self.completes_double = matches!(self.short_release, Some(r) if t - r <= DOUBLE_MS);
        if self.completes_double {
            self.out.push((t, "DOUBLE"));
        }
        self.short_release = None;
        self.pressed_at = Some(t);
        self.long_sent = false;
    }

    /// Emits LONG if the press has lasted LONG_MS by time `now`.
    fn hold_until(&mut self, now: u64) {
        if let Some(p) = self.pressed_at {
            if !self.long_sent && now >= p + LONG_MS {
                self.out.push((p + LONG_MS, "LONG"));
                self.long_sent = true;
            }
        }
    }

    fn release(&mut self, t: u64) {
        self.hold_until(t);
        let p = self.pressed_at.take().unwrap_or(t);
        self.out.push((t, "RELEASE"));
        self.short_release = if t - p < LONG_MS && !self.completes_double { Some(t) } else { None };
        self.completes_double = false;
    }
}

fn parse(line: &str) -> Option<(u64, bool)> {
    let mut parts = line.split_whitespace();
    let t = parts.next()?.parse::<u64>().ok()?;
    let level = match parts.next()? {
        "0" => false,
        "1" => true,
        _ => return None,
    };
    Some((t, level))
}

/// Raw transitions (time, new level), then the end time of the log.
fn read_transitions(input: impl BufRead) -> (Vec<(u64, bool)>, u64) {
    let mut transitions = Vec::new();
    let mut level = false;
    let mut end = 0;
    for line in input.lines().map_while(Result::ok) {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if let Some((t, new_level)) = parse(line) {
            end = t;
            if new_level != level {
                transitions.push((t, new_level));
                level = new_level;
            }
        }
    }
    (transitions, end)
}

fn detect(transitions: &[(u64, bool)], end: u64) -> Vec<(u64, &'static str)> {
    let mut gestures = Gestures::new();
    let mut stable = false;
    let mut first_edge: Option<u64> = None;
    for (i, &(t, level)) in transitions.iter().enumerate() {
        let until = transitions.get(i + 1).map(|&(next, _)| next).unwrap_or(end);
        if until - t < DEBOUNCE_MS {
            first_edge.get_or_insert(t);
            continue;
        }
        let started = first_edge.take().unwrap_or(t);
        if level == stable {
            continue;
        }
        stable = level;
        let t = started;
        if level {
            gestures.press(t);
        } else {
            gestures.release(t);
        }
    }
    if stable {
        gestures.hold_until(end);
    }
    gestures.out
}

fn main() {
    let (transitions, end) = read_transitions(io::stdin().lock());
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    for (t, event) in detect(&transitions, end) {
        writeln!(out, "{} {}", t, event).unwrap();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(text: &str) -> Vec<String> {
        let (transitions, end) = read_transitions(text.as_bytes());
        detect(&transitions, end).into_iter().map(|(t, e)| format!("{} {}", t, e)).collect()
    }

    #[test]
    fn example_from_the_request() {
        let input = "0 0\n100 1\n102 0\n104 1\n350 0\n353 1\n355 0\n500 1\n2000 0\n2100 0\n";
        assert_eq!(run(input).len(), 6);
    }

    #[test]
    fn three_quick_clicks_make_one_double() {
        let input = "0 0\n100 1\n200 0\n300 1\n400 0\n500 1\n600 0\n1500 0\n";
        assert_eq!(run(input).iter().filter(|e| e.ends_with("DOUBLE")).count(), 1);
    }

    #[test]
    fn glitch_is_ignored() {
        assert!(run("0 0\n100 1\n105 0\n1000 0\n").is_empty());
    }
}
