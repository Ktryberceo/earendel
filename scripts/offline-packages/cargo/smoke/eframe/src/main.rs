//! egui/eframe window with a label and a button: shows for a few seconds, then closes itself.
use std::time::{Duration, Instant};

struct App {
    start: Instant,
    limit: Duration,
    frames: u32,
    clicks: u32,
}

impl eframe::App for App {
    // eframe 0.37: the app draws in `ui(&mut Ui, ..)`; `update(&Context, ..)` of older versions is gone.
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        egui::CentralPanel::default().show(ui, |ui| {
            ui.heading("egui offline");
            if ui.button("Click").clicked() {
                self.clicks += 1;
            }
            ui.label(format!("frames: {}", self.frames));
        });
        self.frames += 1;
        if self.start.elapsed() > self.limit {
            let size = ctx.content_rect().size();
            println!("smoke-eframe: window {}x{} frames={}", size.x, size.y, self.frames);
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
        ctx.request_repaint();
    }
}

fn main() -> eframe::Result {
    let secs: f64 = std::env::var("SMOKE_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(2.0);
    let options = eframe::NativeOptions::default();
    eframe::run_native(
        "smoke-eframe",
        options,
        Box::new(move |_cc| Ok(Box::new(App { start: Instant::now(), limit: Duration::from_secs_f64(secs), frames: 0, clicks: 0 }))),
    )
}
