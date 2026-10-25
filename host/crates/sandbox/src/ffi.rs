//! The only module with `unsafe` code: libSystem calls Python makes through `ctypes`.
//!
//! Each function copies what it needs out of kernel/libc memory into owned Rust values before
//! returning; parsing happens in safe code (`ports::local_addresses`).

/// One `struct ifaddrs` entry with an address: its `sa_family` and the first `sa_len` bytes of
/// its `sockaddr` (macOS embeds a link-local IPv6 scope in bytes 2-3 of the address, KAME).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawInterfaceAddress {
    pub family: u8,
    pub sockaddr: Vec<u8>,
}

/// `getifaddrs(3)`; every entry whose `ifa_addr` is not NULL, in list order.
/// Errors are the `errno` of a failed `getifaddrs` (Python raises `OSError` then).
pub fn getifaddrs() -> Result<Vec<RawInterfaceAddress>, std::io::Error> {
    let mut head: *mut libc::ifaddrs = std::ptr::null_mut();
    // SAFETY: `head` is a valid out-pointer; on success libc owns a list we free below exactly once.
    if unsafe { libc::getifaddrs(&mut head) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    let mut found = Vec::new();
    let mut node = head;
    while !node.is_null() {
        // SAFETY: `node` is a non-NULL element of the list returned by getifaddrs and not yet freed.
        let item = unsafe { &*node };
        if !item.ifa_addr.is_null() {
            // SAFETY: a non-NULL `ifa_addr` points to a sockaddr whose first two bytes are `sa_len`
            // and `sa_family` (BSD layout), valid until freeifaddrs.
            let (length, family) = unsafe { ((*item.ifa_addr).sa_len as usize, (*item.ifa_addr).sa_family) };
            // SAFETY: the kernel guarantees `sa_len` readable bytes at `ifa_addr` (`ctypes.string_at`
            // reads the same span in Python); copied before the list is freed.
            let bytes = unsafe { std::slice::from_raw_parts(item.ifa_addr as *const u8, length) }.to_vec();
            found.push(RawInterfaceAddress { family, sockaddr: bytes });
        }
        node = item.ifa_next;
    }
    // SAFETY: `head` came from a successful getifaddrs and is freed once; no reference into it survives.
    unsafe { libc::freeifaddrs(head) };
    Ok(found)
}
