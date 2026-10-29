fn total(values: &[i32]) -> i32 {
    values.iter().sum()
}

fn main() {
    println!("{}", total(&[1, 2, 3]));
}

#[cfg(test)]
mod tests {
    #[test]
    fn adds() {
        assert_eq!(super::total(&[1, 2]), 3);
    }
}
