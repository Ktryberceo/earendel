//! rand 0.8, the API most examples online use: thread_rng, gen_range, shuffle.
use rand::seq::SliceRandom;
use rand::Rng;

fn main() {
    let mut rng = rand::thread_rng();
    let roll: u32 = rng.gen_range(1..=6);
    let mut v: Vec<u32> = (1..=11).collect();
    v.shuffle(&mut rng);
    println!("smoke-rand08: roll_in_range={} shuffled_len={}", (1..=6).contains(&roll), v.len());
}
