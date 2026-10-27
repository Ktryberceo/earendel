// Defect: after a frame it resynchronises at the next 0 at once, without waiting for the line to return to idle.
//! UART 8N1 decoder: reads line samples ('0'/'1', 8 per bit) on stdin, prints decoded bytes.
use std::io::{self, Read, Write};
use std::process;

const SAMPLES_PER_BIT: usize = 8;
const MIDDLE: usize = SAMPLES_PER_BIT / 2;
const STOP_OFFSET: usize = 9 * SAMPLES_PER_BIT + MIDDLE; // s + 76

#[derive(Debug, PartialEq)]
enum Event {
    Byte(u8),
    FramingError(usize),
}

fn parse(input: &str) -> Result<Vec<bool>, char> {
    input
        .chars()
        .filter(|c| !c.is_whitespace())
        .map(|c| match c {
            '0' => Ok(false),
            '1' => Ok(true),
            other => Err(other),
        })
        .collect()
}

/// Index of the next start bit at or after `from`, given the level of the sample before `from`.
fn next_start(samples: &[bool], from: usize, mut previous: bool) -> Option<usize> {
    for (i, &level) in samples.iter().enumerate().skip(from) {
        if previous && !level {
            return Some(i);
        }
        previous = level;
    }
    None
}

fn decode(samples: &[bool]) -> Vec<Event> {
    let mut events = Vec::new();
    let mut cursor = next_start(samples, 0, true);
    while let Some(s) = cursor {
        let stop = s + STOP_OFFSET;
        if stop >= samples.len() {
            break; // frame cut off by the end of the capture
        }
        if samples[stop] {
            let mut byte = 0u8;
            for bit in 0..8 {
                if samples[s + SAMPLES_PER_BIT * (bit + 1) + MIDDLE] {
                    byte |= 1 << bit;
                }
            }
            events.push(Event::Byte(byte));
        } else {
            events.push(Event::FramingError(stop));
        }
        // Wait for idle (a 1) after the stop-bit middle, then the next falling edge.
        cursor = next_start(samples, stop + 1, true);
    }
    events
}

fn render(events: &[Event]) -> String {
    let mut out = String::new();
    let mut line: Vec<String> = Vec::new();
    for event in events {
        match event {
            Event::Byte(b) => line.push(format!("{:02X}", b)),
            Event::FramingError(n) => {
                if !line.is_empty() {
                    out.push_str(&line.join(" "));
                    out.push('\n');
                    line.clear();
                }
                out.push_str(&format!("framing error at sample {}\n", n));
            }
        }
    }
    if !line.is_empty() {
        out.push_str(&line.join(" "));
        out.push('\n');
    }
    out
}

fn main() {
    let mut input = String::new();
    if io::stdin().read_to_string(&mut input).is_err() {
        eprintln!("invalid character");
        process::exit(2);
    }
    let samples = match parse(&input) {
        Ok(s) => s,
        Err(_) => {
            eprintln!("invalid character");
            process::exit(2);
        }
    };
    let text = render(&decode(&samples));
    io::stdout().write_all(text.as_bytes()).expect("stdout");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame(byte: u8, stop_ok: bool) -> String {
        let mut s = "0".repeat(8);
        for bit in 0..8 {
            s += if byte >> bit & 1 == 1 { "11111111" } else { "00000000" };
        }
        s + if stop_ok { "11111111" } else { "00000000" }
    }

    fn run(text: &str) -> String {
        render(&decode(&parse(text).unwrap()))
    }

    #[test]
    fn bits_are_least_significant_first() {
        assert_eq!(run(&format!("1111{}11{}111", frame(0x41, true), frame(0x0F, true))), "41 0F\n");
    }

    #[test]
    fn frame_at_sample_zero_and_back_to_back() {
        assert_eq!(run(&format!("{}{}", frame(0x00, true), frame(0xFF, true))), "00 FF\n");
    }

    #[test]
    fn framing_error_reports_stop_middle_and_resyncs() {
        let text = format!("11{}1111{}", frame(0x55, false), frame(0xA0, true));
        assert_eq!(run(&text), "framing error at sample 78\nA0\n");
    }

    #[test]
    fn resync_waits_for_idle_after_a_long_break() {
        let text = format!("1{}{}111{}", frame(0x12, false), "0".repeat(13), frame(0x34, true));
        assert_eq!(run(&text), "framing error at sample 77\n34\n");
    }

    #[test]
    fn truncated_frame_is_ignored_and_bad_chars_rejected() {
        let full = frame(0x99, true);
        assert_eq!(run(&format!("11{}", &full[..70])), "");
        assert_eq!(parse("01x"), Err('x'));
        assert_eq!(parse(" 0 1\r\n").unwrap(), vec![false, true]);
    }
}
