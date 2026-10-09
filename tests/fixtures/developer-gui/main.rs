//! Neutral canvas fixture. Native rendering/input proof is a separate gate.
mod earendel_macos;
use earendel_macos::{Application, Canvas, Color, Key};

struct Rectangle { changed: bool }
impl Application for Rectangle {
    fn render(&mut self, canvas: &Canvas) {
        canvas.clear(Color::rgb(0.96, 0.97, 0.99));
        let color = if self.changed { Color::rgb(0.15, 0.65, 0.4) } else { Color::rgb(0.2, 0.4, 0.8) };
        canvas.rect(40.0, 90.0, (canvas.width - 80.0).max(0.0), 100.0, color);
        canvas.text(40.0, 35.0, 18.0, "Canvas locale · Spazio cambia colore", Color::rgb(0.1, 0.15, 0.2));
    }
    fn key(&mut self, key: Key) { if key == Key::Space { self.changed = !self.changed; } }
}
fn main() {
    if let Err(error) = earendel_macos::run("Earendel Canvas Fixture", 640.0, 360.0, Rectangle { changed: false }) {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
#[test]
fn fixture_state_changes_only_on_space() {
    let mut fixture = Rectangle { changed: false };
    fixture.key(Key::W); assert!(!fixture.changed);
    fixture.key(Key::Space); assert!(fixture.changed);
    fixture.key(Key::Space); assert!(!fixture.changed);
}
