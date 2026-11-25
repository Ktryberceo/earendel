//! Bevy 2D: a window with a camera and two sprites; exits by itself after a few seconds.
use bevy::prelude::*;

#[derive(Resource)]
struct Limit(f32);

fn main() {
    let secs: f32 = std::env::var("SMOKE_SECONDS").ok().and_then(|s| s.parse().ok()).unwrap_or(2.0);
    App::new()
        .insert_resource(Limit(secs))
        .add_plugins(DefaultPlugins.set(WindowPlugin {
            primary_window: Some(Window { title: "smoke-bevy".into(), ..default() }),
            ..default()
        }))
        .add_systems(Startup, setup)
        .add_systems(Update, (spin, finish))
        .run();
}

fn setup(mut commands: Commands) {
    commands.spawn(Camera2d);
    commands.spawn((Sprite::from_color(Color::srgb(0.1, 0.5, 0.1), Vec2::new(600.0, 400.0)), Transform::default()));
    commands.spawn((Sprite::from_color(Color::WHITE, Vec2::new(20.0, 20.0)), Transform::from_xyz(0.0, 0.0, 1.0)));
}

fn spin(time: Res<Time>, mut q: Query<&mut Transform, With<Sprite>>) {
    for mut t in &mut q {
        if t.translation.z > 0.5 {
            t.translation.x = 200.0 * time.elapsed_secs().sin();
        }
    }
}

fn finish(time: Res<Time>, limit: Res<Limit>, mut frames: Local<u32>, windows: Query<&Window>, mut exit: MessageWriter<AppExit>) {
    *frames += 1;
    if time.elapsed_secs() > limit.0 {
        if let Ok(w) = windows.single() {
            println!("smoke-bevy: window {}x{} frames={}", w.width(), w.height(), *frames);
        }
        exit.write(AppExit::Success);
    }
}
