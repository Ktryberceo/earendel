//! winit 0.30 window with a pixels frame buffer: draws for a few seconds, then exits.
use pixels::{Pixels, SurfaceTexture};
use std::sync::Arc;
use std::time::{Duration, Instant};
use winit::application::ApplicationHandler;
use winit::dpi::LogicalSize;
use winit::event::WindowEvent;
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::window::{Window, WindowId};

const W: u32 = 320;
const H: u32 = 240;

struct App {
    window: Option<Arc<Window>>,
    pixels: Option<Pixels<'static>>,
    start: Instant,
    limit: Duration,
    frames: u32,
}

impl ApplicationHandler for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        let attrs = Window::default_attributes()
            .with_title("smoke-pixels")
            .with_inner_size(LogicalSize::new(W as f64 * 2.0, H as f64 * 2.0));
        let window = Arc::new(el.create_window(attrs).expect("window"));
        let size = window.inner_size();
        let surface = SurfaceTexture::new(size.width, size.height, window.clone());
        self.pixels = Some(Pixels::new(W, H, surface).expect("pixels"));
        self.window = Some(window);
    }

    fn window_event(&mut self, el: &ActiveEventLoop, _id: WindowId, event: WindowEvent) {
        match event {
            WindowEvent::CloseRequested => el.exit(),
            WindowEvent::RedrawRequested => {
                if let Some(p) = self.pixels.as_mut() {
                    for (i, px) in p.frame_mut().chunks_exact_mut(4).enumerate() {
                        let (x, y) = (i as u32 % W, i as u32 / W);
                        let on = (x / 16 + y / 16 + self.frames / 10) % 2 == 0;
                        px.copy_from_slice(if on { &[0x20, 0x80, 0x20, 0xff] } else { &[0xff, 0xff, 0xff, 0xff] });
                    }
                    p.render().expect("render");
                    self.frames += 1;
                }
                if self.start.elapsed() > self.limit {
                    let s = self.window.as_ref().map(|w| w.inner_size()).unwrap_or_default();
                    println!("smoke-pixels: window {}x{} frames={}", s.width, s.height, self.frames);
                    el.exit();
                } else if let Some(w) = &self.window {
                    w.request_redraw();
                }
            }
            _ => {}
        }
    }
}

fn main() {
    let secs: f64 = std::env::var("SMOKE_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(2.0);
    let el = EventLoop::new().expect("event loop");
    el.set_control_flow(ControlFlow::Poll);
    let mut app = App { window: None, pixels: None, start: Instant::now(), limit: Duration::from_secs_f64(secs), frames: 0 };
    el.run_app(&mut app).expect("run");
}
