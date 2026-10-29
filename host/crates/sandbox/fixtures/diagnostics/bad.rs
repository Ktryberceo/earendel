fn total(values: &[i32]) -> i32 {
    let mut sum: i32 = "zero";
    for v in values {
        sum += v;
    }
    sum
}

fn main() {
    println!("{}", total(&[1, 2, 3]) + missing);
}
