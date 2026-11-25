//! Opens a window, draws for a few seconds, prints what it drew and exits.
use macroquad::prelude::*;

fn seconds() -> f64 {
    std::env::var("SMOKE_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(2.0)
}

#[macroquad::main("smoke-macroquad")]
async fn main() {
    let start = get_time();
    let mut frames = 0u32;
    loop {
        clear_background(DARKGREEN);
        draw_rectangle(40.0, 60.0, 120.0, 80.0, WHITE);
        draw_circle(screen_width() / 2.0, screen_height() / 2.0, 12.0, YELLOW);
        draw_text("macroquad offline", 20.0, 40.0, 30.0, WHITE);
        frames += 1;
        if get_time() - start > seconds() {
            break;
        }
        next_frame().await
    }
    println!("smoke-macroquad: window {}x{} frames={frames}", screen_width(), screen_height());
}
