use std::net::TcpListener;
use std::os::fd::AsRawFd;
unsafe extern "C" { fn getsockopt(fd: i32, level: i32, name: i32, val: *mut i32, len: *mut u32) -> i32; }
fn main() {
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    let (mut v, mut n) = (0i32, 4u32);
    // macOS: SOL_SOCKET = 0xffff, SO_REUSEADDR = 0x0004
    let r = unsafe { getsockopt(l.as_raw_fd(), 0xffff, 0x0004, &mut v, &mut n) };
    println!("std TcpListener SO_REUSEADDR = {} (rc {})", v, r);
}
