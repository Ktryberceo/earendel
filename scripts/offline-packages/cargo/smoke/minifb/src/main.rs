//! Opens a window with a pixel buffer, updates it for a few seconds, then exits.
use minifb::{Window, WindowOptions};
use std::time::{Duration, Instant};

fn main() -> Result<(), minifb::Error> {
    let secs: f64 = std::env::var("SMOKE_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(2.0);
    let (w, h) = (320usize, 240usize);
    let mut window = Window::new("smoke-minifb", w, h, WindowOptions::default())?;
    window.set_target_fps(60);
    let mut buf = vec![0u32; w * h];
    let start = Instant::now();
    let mut frames = 0u32;
    while window.is_open() && start.elapsed() < Duration::from_secs_f64(secs) {
        for (i, px) in buf.iter_mut().enumerate() {
            let (x, y) = (i % w, i / w);
            *px = if (x / 20 + y / 20 + frames as usize / 10) % 2 == 0 { 0x0020_8020 } else { 0x00ff_ffff };
        }
        window.update_with_buffer(&buf, w, h)?;
        frames += 1;
    }
    println!("smoke-minifb: window {w}x{h} frames={frames}");
    Ok(())
}
