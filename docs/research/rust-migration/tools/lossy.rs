fn main() {
    let cases: [&[u8]; 8] = [b"\xe2\x82", b"a\xf0\x9f\x98b", b"\xed\xa0\x80", b"\xc0\xaf", b"\xff\xfe", b"\xf4\x90\x80\x80", b"\xe2\x28\xa1", b"\xf0\x9f\x98\x80\x80"];
    for c in cases { let s = String::from_utf8_lossy(c); println!("{}", s.chars().map(|ch| if ch == '\u{fffd}' { "?".to_string() } else { ch.to_string() }).collect::<String>()); }
    for x in [1e16f64, 1e-5, 0.1, 123456789012345680.0, 1.5e300] { println!("{}", serde_like(x)); }
}
fn serde_like(x: f64) -> String { format!("{:?}", x) }
