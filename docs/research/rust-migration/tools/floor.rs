use std::io::{Read, Write};
use std::net::TcpListener;
fn main() {
    let port: u16 = std::env::args().nth(1).unwrap().parse().unwrap();
    let l = TcpListener::bind(("127.0.0.1", port)).unwrap();
    for s in l.incoming() {
        let mut s = s.unwrap(); let mut b = [0u8; 4096]; let _ = s.read(&mut b);
        let body = b"{\"upstream\":false}";
        let _ = write!(s, "HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
        let _ = s.write_all(body);
    }
}
