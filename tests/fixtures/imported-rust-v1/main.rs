mod earendel_macos;
use earendel_macos::{Application, Canvas, Color, Key};

const GRID: usize = 20;
const CELL: f64 = 24.0;
const BOARD: f64 = GRID as f64 * CELL;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Dir {
    Up,
    Down,
    Left,
    Right,
}

impl Dir {
    fn delta(self) -> (i32, i32) {
        match self {
            Dir::Up => (0, -1),
            Dir::Down => (0, 1),
            Dir::Left => (-1, 0),
            Dir::Right => (1, 0),
        }
    }

    fn opposite(self) -> Dir {
        match self {
            Dir::Up => Dir::Down,
            Dir::Down => Dir::Up,
            Dir::Left => Dir::Right,
            Dir::Right => Dir::Left,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Cell {
    x: usize,
    y: usize,
}

impl Cell {
    fn new(x: usize, y: usize) -> Self {
        Cell { x, y }
    }

    fn in_bounds(self) -> bool {
        self.x < GRID && self.y < GRID
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Status {
    Running,
    GameOver,
    Paused,
}

struct SnakeState {
    body: Vec<Cell>,
    dir: Dir,
    pending: Option<Dir>,
    food: Cell,
    score: u32,
    status: Status,
    step_acc: f64,
    step_interval: f64,
    seed: u64,
}

impl SnakeState {
    fn new() -> Self {
        let head = Cell::new(GRID / 2, GRID / 2);
        let body = vec![
            head,
            Cell::new(GRID / 2 - 1, GRID / 2),
            Cell::new(GRID / 2 - 2, GRID / 2),
        ];
        let mut st = SnakeState {
            body,
            dir: Dir::Right,
            pending: None,
            food: Cell::new(0, 0),
            score: 0,
            status: Status::Running,
            step_acc: 0.0,
            step_interval: 0.15,
            seed: 0x9E3779B97F4A7C15,
        };
        st.place_food();
        st
    }

    fn next_seed(&mut self) -> u64 {
        self.seed = self.seed.wrapping_add(0x9E3779B97F4A7C15);
        let mut z = self.seed;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
        z ^ (z >> 31)
    }

    fn place_food(&mut self) {
        let mut free: Vec<Cell> = Vec::with_capacity(GRID * GRID - self.body.len());
        for y in 0..GRID {
            for x in 0..GRID {
                let c = Cell::new(x, y);
                if !self.occupied(c) {
                    free.push(c);
                }
            }
        }
        if free.is_empty() {
            self.food = Cell::new(GRID, GRID);
            self.status = Status::GameOver;
            return;
        }
        let idx = (self.next_seed() % free.len() as u64) as usize;
        self.food = free[idx];
    }

    fn occupied(&self, c: Cell) -> bool {
        self.body.contains(&c)
    }

    fn head(&self) -> Cell {
        self.body[0]
    }

    fn step(&mut self) {
        if self.status != Status::Running {
            return;
        }
        if let Some(d) = self.pending {
            self.pending = None;
            if d != self.dir && d != self.dir.opposite() {
                self.dir = d;
            }
        }
        let (dx, dy) = self.dir.delta();
        let head = self.head();
        let nx = (head.x as i32 + dx).rem_euclid(GRID as i32) as usize;
        let ny = (head.y as i32 + dy).rem_euclid(GRID as i32) as usize;
        let new_head = Cell::new(nx, ny);

        let will_grow = new_head == self.food;
        let body_len = if will_grow { self.body.len() } else { self.body.len() - 1 };
        if self.body[..body_len].contains(&new_head) {
            self.status = Status::GameOver;
            return;
        }

        self.body.insert(0, new_head);
        if !will_grow {
            self.body.pop();
        } else {
            self.score += 1;
            self.step_interval = (self.step_interval - 0.005).max(0.05);
            self.place_food();
        }
    }

    fn reset(&mut self) {
        *self = SnakeState::new();
    }

    fn toggle_pause(&mut self) {
        match self.status {
            Status::Running => self.status = Status::Paused,
            Status::Paused => self.status = Status::Running,
            Status::GameOver => {}
        }
    }

    fn handle_key(&mut self, key: Key) {
        match key {
            Key::Up | Key::W => self.set_pending(Dir::Up),
            Key::Down | Key::S => self.set_pending(Dir::Down),
            Key::Left | Key::A => self.set_pending(Dir::Left),
            Key::Right | Key::D => self.set_pending(Dir::Right),
            Key::Space => {
                if self.status == Status::GameOver {
                    self.reset();
                } else {
                    self.toggle_pause();
                }
            }
            Key::R => self.reset(),
            Key::Escape => {
                if self.status == Status::GameOver {
                    self.reset();
                } else {
                    self.toggle_pause();
                }
            }
        }
    }

    fn set_pending(&mut self, d: Dir) {
        if self.pending.is_some() {
            return;
        }
        if d == self.dir || d == self.dir.opposite() {
            return;
        }
        self.pending = Some(d);
    }

    fn tick(&mut self, elapsed_seconds: f64) {
        if self.status != Status::Running {
            return;
        }
        self.step_acc += elapsed_seconds;
        while self.step_acc >= self.step_interval {
            self.step_acc -= self.step_interval;
            self.step();
            if self.status != Status::Running {
                break;
            }
        }
    }
}

impl Application for SnakeState {
    fn render(&mut self, canvas: &Canvas) {
        canvas.clear(Color::rgb(0.1, 0.1, 0.12));
        let scale = canvas.width / BOARD;
        let cell = CELL * scale;
        let ox = (canvas.width - BOARD * scale) / 2.0;
        let oy = (canvas.height - BOARD * scale) / 2.0;

        for c in &self.body {
            let x = ox + c.x as f64 * cell;
            let y = oy + c.y as f64 * cell;
            let col = if c == &self.body[0] {
                Color::rgb(0.9, 0.95, 0.3)
            } else {
                Color::rgb(0.3, 0.85, 0.4)
            };
            canvas.rect(x, y, cell, cell, col);
        }

        if self.food.in_bounds() {
            let x = ox + self.food.x as f64 * cell;
            let y = oy + self.food.y as f64 * cell;
            canvas.rect(x, y, cell, cell, Color::rgb(0.95, 0.3, 0.3));
        }

        let msg = match self.status {
            Status::Running => format!("Score: {}", self.score),
            Status::Paused => format!("Paused - Score: {}", self.score),
            Status::GameOver => format!("Game Over - Score: {} - Press Space/R", self.score),
        };
        canvas.text(ox + 8.0, oy + 8.0, 14.0 * scale, &msg, Color::rgb(1.0, 1.0, 1.0));
    }

    fn tick(&mut self, elapsed_seconds: f64) {
        SnakeState::tick(self, elapsed_seconds);
    }

    fn key(&mut self, key: Key) {
        SnakeState::handle_key(self, key);
    }
}

fn main() -> Result<(), String> {
    earendel_macos::run("Snake", BOARD, BOARD, SnakeState::new())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn initial_state_is_valid() {
        let st = SnakeState::new();
        assert_eq!(st.body.len(), 3);
        assert_eq!(st.score, 0);
        assert_eq!(st.status, Status::Running);
        assert!(st.food.in_bounds());
    }

    #[test]
    fn step_moves_head() {
        let mut st = SnakeState::new();
        let old_head = st.head();
        st.step();
        assert_ne!(st.head(), old_head);
    }

    #[test]
    fn direction_change_respects_opposite() {
        let mut st = SnakeState::new();
        st.dir = Dir::Right;
        st.pending = Some(Dir::Left);
        st.step();
        assert_eq!(st.dir, Dir::Right);
    }

    #[test]
    fn eating_food_grows_snake() {
        let mut st = SnakeState::new();
        let (dx, dy) = st.dir.delta();
        let head = st.head();
        let fx = (head.x as i32 + dx).rem_euclid(GRID as i32) as usize;
        let fy = (head.y as i32 + dy).rem_euclid(GRID as i32) as usize;
        st.food = Cell::new(fx, fy);
        let old_len = st.body.len();
        st.step();
        assert_eq!(st.body.len(), old_len + 1);
        assert_eq!(st.score, 1);
    }

    #[test]
    fn collision_with_wall_wraps() {
        let mut st = SnakeState::new();
        st.body = vec![Cell::new(GRID - 1, 5), Cell::new(GRID - 2, 5), Cell::new(GRID - 3, 5)];
        st.dir = Dir::Right;
        st.pending = None;
        st.step();
        assert_eq!(st.head().x, 0);
        assert_eq!(st.head().y, 5);
    }

    #[test]
    fn reset_restores_initial_state() {
        let mut st = SnakeState::new();
        st.score = 10;
        st.status = Status::GameOver;
        st.reset();
        assert_eq!(st.score, 0);
        assert_eq!(st.body.len(), 3);
        assert_eq!(st.status, Status::Running);
    }

    #[test]
    fn pause_and_unpause() {
        let mut st = SnakeState::new();
        st.toggle_pause();
        assert_eq!(st.status, Status::Paused);
        st.toggle_pause();
        assert_eq!(st.status, Status::Running);
    }

    #[test]
    fn tick_accumulates_and_steps() {
        let mut st = SnakeState::new();
        let old_head = st.head();
        for _ in 0..10 {
            st.tick(0.05);
        }
        assert_ne!(st.head(), old_head);
    }

    #[test]
    fn multiple_keys_before_tick() {
        let mut st = SnakeState::new();
        st.handle_key(Key::Up);
        st.handle_key(Key::Left);
        st.tick(0.2);
        assert_eq!(st.dir, Dir::Up);
        assert_eq!(st.head().y, GRID / 2 - 1);
        assert_eq!(st.head().x, GRID / 2);
    }

    #[test]
    fn same_direction_key_is_ignored() {
        let mut st = SnakeState::new();
        st.dir = Dir::Right;
        st.handle_key(Key::Right);
        st.step();
        assert_eq!(st.dir, Dir::Right);
    }

    #[test]
    fn opposite_direction_key_is_ignored() {
        let mut st = SnakeState::new();
        st.dir = Dir::Right;
        st.handle_key(Key::Left);
        st.step();
        assert_eq!(st.dir, Dir::Right);
    }

    #[test]
    fn self_collision_ends_game() {
        let mut st = SnakeState::new();
        st.body = vec![
            Cell::new(5, 5),
            Cell::new(5, 6),
            Cell::new(6, 6),
            Cell::new(6, 5),
        ];
        st.dir = Dir::Down;
        st.pending = None;
        st.step();
        assert_eq!(st.status, Status::GameOver);
    }

    #[test]
    fn first_valid_direction_change_is_kept() {
        let mut st = SnakeState::new();
        st.dir = Dir::Right;
        st.pending = None;
        st.handle_key(Key::Up);
        st.handle_key(Key::Left);
        st.tick(0.2);
        assert_eq!(st.dir, Dir::Up);
        assert_eq!(st.head().y, GRID / 2 - 1);
        assert_eq!(st.head().x, GRID / 2);
    }

    #[test]
    fn full_board_ends_game() {
        let mut st = SnakeState::new();
        let mut body = Vec::with_capacity(GRID * GRID);
        for y in 0..GRID {
            for x in 0..GRID {
                body.push(Cell::new(x, y));
            }
        }
        st.body = body;
        st.dir = Dir::Right;
        st.pending = None;
        st.food = Cell::new(0, 0);
        st.step();
        assert_eq!(st.status, Status::GameOver);
    }

    #[test]
    fn food_placement_avoids_body() {
        let mut st = SnakeState::new();
        st.body = vec![
            Cell::new(0, 0),
            Cell::new(1, 0),
            Cell::new(2, 0),
        ];
        st.place_food();
        assert!(st.food.in_bounds());
        assert!(!st.occupied(st.food));
    }

    #[test]
    fn reset_after_game_over_restores_state() {
        let mut st = SnakeState::new();
        st.score = 5;
        st.status = Status::GameOver;
        st.dir = Dir::Down;
        st.pending = Some(Dir::Left);
        st.step_acc = 0.1;
        st.step_interval = 0.08;
        st.handle_key(Key::R);
        assert_eq!(st.score, 0);
        assert_eq!(st.body.len(), 3);
        assert_eq!(st.status, Status::Running);
        assert_eq!(st.dir, Dir::Right);
        assert_eq!(st.pending, None);
        assert_eq!(st.step_acc, 0.0);
        assert_eq!(st.step_interval, 0.15);
        let old_head = st.head();
        st.tick(0.2);
        assert_ne!(st.head(), old_head);
    }
}
