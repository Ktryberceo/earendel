//! General AppKit canvas and main-display sampling for model-written applications, without external crates.
//! macOS arm64 only. Main-thread callbacks, top-left coordinates, 60 Hz timer.
//! Closing the window or pressing Escape stops `run`; no gameplay is supplied.
//! ABI source: docs/skills/developer-project/macos-rust-reference.md.
#![allow(dead_code)]

#[cfg(not(all(target_os = "macos", target_arch = "aarch64")))]
compile_error!("earendel_macos currently supports macOS arm64 only");

use std::cell::{Cell, RefCell};
use std::ffi::{c_char, c_void, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

type Id = *mut c_void;
type Sel = *mut c_void;
type Imp = unsafe extern "C" fn();

#[repr(C)]
#[derive(Clone, Copy)]
struct Point { x: f64, y: f64 }
#[repr(C)]
#[derive(Clone, Copy)]
struct Size { width: f64, height: f64 }
#[repr(C)]
#[derive(Clone, Copy)]
struct Rect { origin: Point, size: Size }

#[link(name = "objc")]
unsafe extern "C" {
    fn objc_getClass(name: *const c_char) -> Id;
    fn sel_registerName(name: *const c_char) -> Sel;
    fn objc_allocateClassPair(parent: Id, name: *const c_char, extra: usize) -> Id;
    fn objc_registerClassPair(class: Id);
    fn objc_disposeClassPair(class: Id);
    fn class_addMethod(class: Id, name: Sel, imp: Imp, types: *const c_char) -> bool;
    fn class_addIvar(class: Id, name: *const c_char, size: usize, alignment: u8, types: *const c_char) -> bool;
    fn object_setInstanceVariable(object: Id, name: *const c_char, value: *mut c_void) -> Id;
    fn object_getInstanceVariable(object: Id, name: *const c_char, out: *mut *mut c_void) -> Id;
    fn objc_msgSend();
}
#[link(name = "AppKit", kind = "framework")]
unsafe extern "C" {
    fn NSRectFill(rect: Rect);
    static NSFontAttributeName: Id;
    static NSForegroundColorAttributeName: Id;
}
#[link(name = "Foundation", kind = "framework")]
unsafe extern "C" {}
#[link(name = "ScreenCaptureKit", kind = "framework")]
unsafe extern "C" {}
#[link(name = "System")]
unsafe extern "C" {
    static _NSConcreteStackBlock: [*const c_void; 32];
}
#[link(name = "CoreGraphics", kind = "framework")]
unsafe extern "C" {
    fn CGMainDisplayID() -> u32;
    fn CGPreflightScreenCaptureAccess() -> bool;
    fn CGRequestScreenCaptureAccess() -> bool;
    fn CGImageGetWidth(image: *const c_void) -> usize;
    fn CGImageGetHeight(image: *const c_void) -> usize;
    fn CGImageRelease(image: *const c_void);
    fn CGImageRetain(image: *const c_void) -> *const c_void;
    fn CGColorSpaceCreateDeviceRGB() -> *const c_void;
    fn CGColorSpaceRelease(space: *const c_void);
    fn CGBitmapContextCreate(data: *mut c_void, width: usize, height: usize, bits: usize,
                             row_bytes: usize, space: *const c_void, info: u32) -> *const c_void;
    fn CGContextDrawImage(context: *const c_void, rect: Rect, image: *const c_void);
    fn CGContextRelease(context: *const c_void);
}

/// Main display pixels scaled down, row-major from the top-left, RGB 0..=255.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScreenSample { pub width: usize, pub height: usize, pub pixels: Vec<[u8; 3]> }
impl ScreenSample {
    /// Pixel at column x, row y (top-left origin).
    pub fn get(&self, x: usize, y: usize) -> Option<[u8; 3]> {
        if x < self.width && y < self.height { self.pixels.get(y * self.width + x).copied() } else { None }
    }
}

/// Largest size within max_width x max_height that keeps the display aspect ratio.
fn sample_size(display_width: usize, display_height: usize, max_width: usize, max_height: usize) -> (usize, usize) {
    if display_width == 0 || display_height == 0 { return (0, 0); }
    let scale = (max_width as f64 / display_width as f64).min(max_height as f64 / display_height as f64).min(1.0);
    (((display_width as f64 * scale).round() as usize).max(1), ((display_height as f64 * scale).round() as usize).max(1))
}

// ScreenCaptureKit reports through completion blocks. A block literal by hand (Clang block ABI):
// no captured objects, so no copy/dispose helpers; the callee's Block_copy duplicates its bytes.
#[repr(C)]
struct BlockDescriptor { reserved: usize, size: usize }
#[repr(C)]
struct Block<F> { isa: *const c_void, flags: i32, reserved: i32, invoke: F, descriptor: *const BlockDescriptor, slot: *const Slot }
/// One capture's result, filled by a completion block on ScreenCaptureKit's queue.
struct Slot { value: Mutex<Option<Result<usize, String>>>, done: Condvar }
const CAPTURE_TIMEOUT: Duration = Duration::from_secs(5);

unsafe fn block<F>(invoke: F, slot: &Arc<Slot>) -> Block<F> {
    static DESCRIPTOR: BlockDescriptor = BlockDescriptor { reserved: 0, size: std::mem::size_of::<Block<usize>>() };
    // The block owns one reference, released by the single completion call.
    Block { isa: ptr::addr_of!(_NSConcreteStackBlock).cast(), flags: 0, reserved: 0, invoke,
            descriptor: &DESCRIPTOR, slot: Arc::into_raw(Arc::clone(slot)) }
}
unsafe fn complete<T>(block: *const Block<T>, value: Result<usize, String>) {
    let slot = Arc::from_raw((*block).slot);
    if let Ok(mut current) = slot.value.lock() { *current = Some(value); }
    slot.done.notify_all();
}
unsafe fn error_text(error: Id) -> String {
    if error.is_null() { return "no result".into(); }
    let text = send_id(send_id(error, b"localizedDescription\0"), b"UTF8String\0") as *const c_char;
    if text.is_null() { "unknown error".into() } else { std::ffi::CStr::from_ptr(text).to_string_lossy().into_owned() }
}
unsafe extern "C" fn content_done(block: *const Block<usize>, content: Id, error: Id) {
    complete(block, if content.is_null() { Err(error_text(error)) } else { Ok(send_id(content, b"retain\0") as usize) });
}
unsafe extern "C" fn image_done(block: *const Block<usize>, image: *const c_void, error: Id) {
    complete(block, if image.is_null() { Err(error_text(error)) } else { Ok(CGImageRetain(image) as usize) });
}
fn wait(slot: &Slot, timeout: Duration) -> Result<usize, String> {
    let mut value = slot.value.lock().map_err(|_| "Screen capture state poisoned".to_string())?;
    let deadline = Instant::now() + timeout;
    while value.is_none() {
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() { return Err("Screen capture timed out".into()); }
        value = slot.done.wait_timeout(value, left).map_err(|_| "Screen capture state poisoned".to_string())?.0;
    }
    value.take().unwrap_or_else(|| Err("no result".into()))
}

/// The main display as ScreenCaptureKit composes it: every on-screen window, this app's own
/// included (CGDisplayCreateImage omitted it, LEARNINGS 2026-10-18). Caller releases the image.
unsafe fn capture_display_image() -> Result<*const c_void, String> {
    let manager = class(b"SCScreenshotManager\0");
    if manager.is_null() { return Err("ScreenCaptureKit screenshots need macOS 14 or later".into()); }
    let _pool = Pool::new();
    let slot = Arc::new(Slot { value: Mutex::new(None), done: Condvar::new() });
    let request = block(content_done as unsafe extern "C" fn(*const Block<usize>, Id, Id), &slot);
    let shareable: unsafe extern "C" fn(Id, Sel, bool, bool, *const c_void) = std::mem::transmute(objc_msgSend as *const ());
    shareable(class(b"SCShareableContent\0"), selector(b"getShareableContentExcludingDesktopWindows:onScreenWindowsOnly:completionHandler:\0"),
              false, true, ptr::addr_of!(request).cast());
    let content = Owned(wait(&slot, CAPTURE_TIMEOUT)? as Id);
    let displays = send_id(content.0, b"displays\0");
    let count: unsafe extern "C" fn(Id, Sel) -> usize = std::mem::transmute(objc_msgSend as *const ());
    let at: unsafe extern "C" fn(Id, Sel, usize) -> Id = std::mem::transmute(objc_msgSend as *const ());
    let display_id: unsafe extern "C" fn(Id, Sel) -> u32 = std::mem::transmute(objc_msgSend as *const ());
    let integer: unsafe extern "C" fn(Id, Sel) -> isize = std::mem::transmute(objc_msgSend as *const ());
    let total = count(displays, selector(b"count\0"));
    let main = CGMainDisplayID();
    let display = (0..total).map(|index| at(displays, selector(b"objectAtIndex:\0"), index))
        .find(|&display| display_id(display, selector(b"displayID\0")) == main)
        .or_else(|| (total > 0).then(|| at(displays, selector(b"objectAtIndex:\0"), 0)))
        .ok_or_else(|| "No display to capture".to_string())?;
    let init_filter: unsafe extern "C" fn(Id, Sel, Id, Id) -> Id = std::mem::transmute(objc_msgSend as *const ());
    let filter = Owned(init_filter(send_id(class(b"SCContentFilter\0"), b"alloc\0"), selector(b"initWithDisplay:excludingWindows:\0"),
                                   display, send_id(class(b"NSArray\0"), b"array\0")));
    let configuration = Owned(send_id(send_id(class(b"SCStreamConfiguration\0"), b"alloc\0"), b"init\0"));
    // One pixel per point: the sample is at most 1024 wide, and on a 2x display this halves the
    // capture to about 200 ms (measured on the M2 Max) with the same colours as a 2x capture.
    let set_size: unsafe extern "C" fn(Id, Sel, usize) = std::mem::transmute(objc_msgSend as *const ());
    set_size(configuration.0, selector(b"setWidth:\0"), integer(display, selector(b"width\0")).max(1) as usize);
    set_size(configuration.0, selector(b"setHeight:\0"), integer(display, selector(b"height\0")).max(1) as usize);
    send_boolean(configuration.0, b"setShowsCursor:\0", false);
    let slot = Arc::new(Slot { value: Mutex::new(None), done: Condvar::new() });
    let request = block(image_done as unsafe extern "C" fn(*const Block<usize>, *const c_void, Id), &slot);
    let screenshot: unsafe extern "C" fn(Id, Sel, Id, Id, *const c_void) = std::mem::transmute(objc_msgSend as *const ());
    screenshot(manager, selector(b"captureImageWithFilter:configuration:completionHandler:\0"), filter.0, configuration.0,
               ptr::addr_of!(request).cast());
    Ok(wait(&slot, CAPTURE_TIMEOUT)? as *const c_void)
}

/// Captures the main display, downscaled to at most max_width x max_height (each 1..=1024).
/// Takes tens of milliseconds and waits for ScreenCaptureKit: use ScreenSampler, which calls it on
/// a background thread, rather than calling it from tick or render.
/// Without macOS Screen Recording permission it asks once and returns Err.
pub fn capture_screen(max_width: usize, max_height: usize) -> Result<ScreenSample, String> {
    if !(1..=1024).contains(&max_width) || !(1..=1024).contains(&max_height) {
        return Err("Sample size must be between 1 and 1024".into());
    }
    unsafe {
        if !CGPreflightScreenCaptureAccess() {
            CGRequestScreenCaptureAccess();
            return Err("Screen Recording permission required: System Settings > Privacy & Security > Screen Recording".into());
        }
        let image = capture_display_image().map_err(|error| format!("Cannot capture the main display: {error}"))?;
        if image.is_null() { return Err("Cannot capture the main display".into()); }
        let (width, height) = sample_size(CGImageGetWidth(image), CGImageGetHeight(image), max_width, max_height);
        if width == 0 { CGImageRelease(image); return Err("Main display has no pixels".into()); }
        let mut buffer = vec![0u8; width * height * 4];
        let space = CGColorSpaceCreateDeviceRGB();
        // 8-bit RGBX, alpha ignored (kCGImageAlphaNoneSkipLast).
        let context = CGBitmapContextCreate(buffer.as_mut_ptr().cast(), width, height, 8, width * 4, space, 5);
        CGColorSpaceRelease(space);
        if context.is_null() { CGImageRelease(image); return Err("Cannot create sampling bitmap".into()); }
        CGContextDrawImage(context, Rect { origin: Point { x: 0.0, y: 0.0 },
                                           size: Size { width: width as f64, height: height as f64 } }, image);
        CGContextRelease(context);
        CGImageRelease(image);
        let pixels = buffer.chunks_exact(4).map(|p| [p[0], p[1], p[2]]).collect();
        Ok(ScreenSample { width, height, pixels })
    }
}

/// Repeats capture_screen on a background thread so tick/render never block.
/// Dropping the sampler stops the thread after its current capture.
pub struct ScreenSampler {
    latest: Arc<Mutex<Option<Result<ScreenSample, String>>>>,
    stopped: Arc<AtomicBool>,
}
impl ScreenSampler {
    /// Starts sampling every interval_seconds (clamped to 0.1..=10).
    pub fn start(max_width: usize, max_height: usize, interval_seconds: f64) -> Self {
        let interval = if interval_seconds.is_finite() { interval_seconds.clamp(0.1, 10.0) } else { 1.0 };
        let latest = Arc::new(Mutex::new(None));
        let stopped = Arc::new(AtomicBool::new(false));
        let (slot, stop) = (Arc::clone(&latest), Arc::clone(&stopped));
        let spawned = std::thread::Builder::new().name("earendel-screen-sampler".into()).spawn(move || {
            while !stop.load(Ordering::Acquire) {
                let result = capture_screen(max_width, max_height);
                let denied = result.is_err();
                if let Ok(mut value) = slot.lock() { *value = Some(result); }
                // Permission errors repeat until granted; re-check slowly.
                std::thread::sleep(Duration::from_secs_f64(if denied { interval.max(2.0) } else { interval }));
            }
        });
        if let Err(error) = spawned {
            if let Ok(mut value) = latest.lock() { *value = Some(Err(format!("Cannot start screen sampler: {error}"))); }
        }
        Self { latest, stopped }
    }
    /// Takes the newest result since the previous call: None if nothing new arrived.
    pub fn latest(&self) -> Option<Result<ScreenSample, String>> {
        self.latest.lock().ok().and_then(|mut value| value.take())
    }
}
impl Drop for ScreenSampler {
    fn drop(&mut self) { self.stopped.store(true, Ordering::Release); }
}

/// Physical ANSI W/A/S/D/R keys and layout-independent arrows, space, Escape.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Key { Up, Down, Left, Right, W, A, S, D, Space, R, Escape }

#[derive(Debug, Clone, Copy)]
pub struct Color { pub r: f64, pub g: f64, pub b: f64, pub a: f64 }
impl Color {
    pub const fn rgb(r: f64, g: f64, b: f64) -> Self { Self { r, g, b, a: 1.0 } }
    pub const fn rgba(r: f64, g: f64, b: f64, a: f64) -> Self { Self { r, g, b, a } }
}

// Probe mode: real-world acceptance checks run the delivered app as a user would.
// Inactive unless EARENDEL_PROBE is set; then every distinct frame's drawn texts and
// rectangles are appended as one JSON line to that path, EARENDEL_PROBE_KEYS
// ("R@3.0,Space@5.5") delivers keys at seconds since start, and EARENDEL_PROBE_SECONDS
// ends the app. The application code under test is not aware of it.
struct Probe { output: Mutex<std::fs::File>, keys: Mutex<Vec<(f64, Key)>>, limit: Option<f64>,
               started: Instant, last: Mutex<u64> }
static PROBE: std::sync::OnceLock<Option<Probe>> = std::sync::OnceLock::new();
thread_local! { static FRAME: RefCell<Option<Vec<String>>> = const { RefCell::new(None) }; }

fn probe() -> Option<&'static Probe> {
    PROBE.get_or_init(|| {
        let path = std::env::var_os("EARENDEL_PROBE")?;
        let output = std::fs::OpenOptions::new().create(true).append(true).open(path).ok()?;
        let keys = std::env::var("EARENDEL_PROBE_KEYS").map(|v| parse_probe_keys(&v)).unwrap_or_default();
        let limit = std::env::var("EARENDEL_PROBE_SECONDS").ok().and_then(|v| v.parse::<f64>().ok())
            .filter(|v| v.is_finite() && *v > 0.0);
        Some(Probe { output: Mutex::new(output), keys: Mutex::new(keys), limit, started: Instant::now(),
                     last: Mutex::new(0) })
    }).as_ref()
}
fn parse_probe_keys(spec: &str) -> Vec<(f64, Key)> {
    let mut keys: Vec<(f64, Key)> = spec.split(',').filter_map(|item| {
        let (name, at) = item.trim().split_once('@')?;
        let key = match name.trim() {
            "Up" => Key::Up, "Down" => Key::Down, "Left" => Key::Left, "Right" => Key::Right,
            "W" => Key::W, "A" => Key::A, "S" => Key::S, "D" => Key::D, "Space" => Key::Space,
            "R" => Key::R, "Escape" => Key::Escape, _ => return None,
        };
        at.trim().parse::<f64>().ok().filter(|t| t.is_finite() && *t >= 0.0).map(|t| (t, key))
    }).collect();
    keys.sort_by(|a, b| a.0.total_cmp(&b.0));
    keys
}
fn json_string(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 2);
    out.push('"');
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"), '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"), '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
fn json_number(value: f64) -> String { if value.is_finite() { format!("{:.2}", value) } else { "null".into() } }
fn json_color(color: Color) -> String {
    format!("[{},{},{},{}]", json_number(component(color.r)), json_number(component(color.g)),
            json_number(component(color.b)), json_number(component(color.a)))
}
fn record(item: String) { FRAME.with(|frame| if let Some(items) = frame.borrow_mut().as_mut() { items.push(item) }); }
fn probe_frame_begin() { if probe().is_some() { FRAME.with(|frame| *frame.borrow_mut() = Some(Vec::new())); } }
fn probe_frame_end(width: f64, height: f64) {
    let Some(probe) = probe() else { return };
    let Some(items) = FRAME.with(|frame| frame.borrow_mut().take()) else { return };
    let body = items.join(",");
    let mut hash: u64 = 0xcbf29ce484222325;
    for byte in body.bytes() { hash = (hash ^ byte as u64).wrapping_mul(0x100000001b3); }
    if let Ok(mut last) = probe.last.lock() {
        if *last == hash { return; }
        *last = hash;
    }
    let line = format!("{{\"t\":{},\"width\":{},\"height\":{},\"items\":[{}]}}\n",
                       json_number(probe.started.elapsed().as_secs_f64()), json_number(width), json_number(height), body);
    if let Ok(mut output) = probe.output.lock() {
        use std::io::Write;
        let _ = output.write_all(line.as_bytes());
        let _ = output.flush();
    }
}
/// Keys due by now, and whether the probe's time limit has passed.
fn probe_due() -> (Vec<Key>, bool) {
    let Some(probe) = probe() else { return (Vec::new(), false) };
    let now = probe.started.elapsed().as_secs_f64();
    let mut due = Vec::new();
    if let Ok(mut keys) = probe.keys.lock() {
        while keys.first().is_some_and(|(at, _)| *at <= now) { due.push(keys.remove(0).1); }
    }
    (due, probe.limit.is_some_and(|limit| now >= limit))
}

/// Draw only inside `Application::render`; coordinates start at the top left.
pub struct Canvas { pub width: f64, pub height: f64 }
impl Canvas {
    pub fn clear(&self, color: Color) { self.rect(0.0, 0.0, self.width, self.height, color); }
    pub fn rect(&self, x: f64, y: f64, width: f64, height: f64, color: Color) {
        if ![x, y, width, height].iter().all(|n| n.is_finite()) || width < 0.0 || height < 0.0 { return; }
        record(format!("{{\"rect\":[{},{},{},{}],\"color\":{}}}", json_number(x), json_number(y),
                       json_number(width), json_number(height), json_color(color)));
        unsafe {
            let native = native_color(color);
            send_void(native, b"set\0");
            NSRectFill(Rect { origin: Point { x, y }, size: Size { width, height } });
        }
    }
    pub fn text(&self, x: f64, y: f64, size: f64, value: &str, color: Color) {
        if ![x, y, size].iter().all(|n| n.is_finite()) || size <= 0.0 { return; }
        record(format!("{{\"text\":{},\"at\":[{},{}],\"size\":{},\"color\":{}}}", json_string(value),
                       json_number(x), json_number(y), json_number(size), json_color(color)));
        unsafe {
            let string = Owned(native_string(value));
            if string.0.is_null() { return; }
            let font_send: unsafe extern "C" fn(Id, Sel, f64) -> Id = std::mem::transmute(objc_msgSend as *const ());
            let font = font_send(class(b"NSFont\0"), selector(b"systemFontOfSize:\0"), size);
            let objects = [font, native_color(color)];
            let keys = [NSFontAttributeName, NSForegroundColorAttributeName];
            let dictionary_send: unsafe extern "C" fn(Id, Sel, *const Id, *const Id, usize) -> Id =
                std::mem::transmute(objc_msgSend as *const ());
            let attrs = dictionary_send(class(b"NSDictionary\0"), selector(b"dictionaryWithObjects:forKeys:count:\0"),
                                        objects.as_ptr(), keys.as_ptr(), objects.len());
            let draw: unsafe extern "C" fn(Id, Sel, Point, Id) = std::mem::transmute(objc_msgSend as *const ());
            draw(string.0, selector(b"drawAtPoint:withAttributes:\0"), Point { x, y }, attrs);
        }
    }
}

/// Application logic and tests belong to the caller. No game/state is built in.
pub trait Application {
    fn tick(&mut self, _elapsed_seconds: f64) {}
    fn render(&mut self, canvas: &Canvas);
    fn key(&mut self, _key: Key) {}
}

unsafe fn selector(value: &[u8]) -> Sel { sel_registerName(value.as_ptr().cast()) }
unsafe fn class(value: &[u8]) -> Id { objc_getClass(value.as_ptr().cast()) }
unsafe fn send_id(object: Id, method: &[u8]) -> Id {
    let send: unsafe extern "C" fn(Id, Sel) -> Id = std::mem::transmute(objc_msgSend as *const ());
    send(object, selector(method))
}
unsafe fn send_void(object: Id, method: &[u8]) {
    let send: unsafe extern "C" fn(Id, Sel) = std::mem::transmute(objc_msgSend as *const ());
    send(object, selector(method));
}
unsafe fn send_object(object: Id, method: &[u8], argument: Id) {
    let send: unsafe extern "C" fn(Id, Sel, Id) = std::mem::transmute(objc_msgSend as *const ());
    send(object, selector(method), argument);
}
unsafe fn send_boolean(object: Id, method: &[u8], argument: bool) {
    let send: unsafe extern "C" fn(Id, Sel, bool) = std::mem::transmute(objc_msgSend as *const ());
    send(object, selector(method), argument);
}
unsafe fn native_string(value: &str) -> Id {
    let clean = value.replace('\0', "\u{fffd}");
    let bytes = match CString::new(clean) { Ok(bytes) => bytes, Err(_) => return ptr::null_mut() };
    let send: unsafe extern "C" fn(Id, Sel, *const c_char) -> Id = std::mem::transmute(objc_msgSend as *const ());
    send(send_id(class(b"NSString\0"), b"alloc\0"), selector(b"initWithUTF8String:\0"), bytes.as_ptr())
}
fn component(value: f64) -> f64 { if value.is_finite() { value.clamp(0.0, 1.0) } else { 0.0 } }
unsafe fn native_color(color: Color) -> Id {
    let send: unsafe extern "C" fn(Id, Sel, f64, f64, f64, f64) -> Id = std::mem::transmute(objc_msgSend as *const ());
    send(class(b"NSColor\0"), selector(b"colorWithCalibratedRed:green:blue:alpha:\0"),
         component(color.r), component(color.g), component(color.b), component(color.a))
}

struct Owned(Id);
impl Drop for Owned { fn drop(&mut self) { unsafe { send_void(self.0, b"release\0"); } } }
struct Pool(Id);
impl Pool { unsafe fn new() -> Self { Self(send_id(send_id(class(b"NSAutoreleasePool\0"), b"alloc\0"), b"init\0")) } }
impl Drop for Pool { fn drop(&mut self) { unsafe { send_void(self.0, b"drain\0"); } } }
struct Timer(Id);
impl Drop for Timer { fn drop(&mut self) { unsafe { send_void(self.0, b"invalidate\0"); send_void(self.0, b"release\0"); } } }
struct Binding { view: Id, window: Id }
impl Drop for Binding {
    fn drop(&mut self) { unsafe {
        send_object(self.window, b"setDelegate:\0", ptr::null_mut());
        object_setInstanceVariable(self.view, b"earendelState\0".as_ptr().cast(), ptr::null_mut());
        send_object(self.window, b"setContentView:\0", ptr::null_mut());
        send_void(self.window, b"close\0");
    } }
}
struct State { application: RefCell<Box<dyn Application>>, app: Id, window: Id,
               previous_tick: Cell<Instant>, failed: Cell<bool> }
unsafe fn state<'a>(view: Id) -> Option<&'a State> {
    let mut pointer = ptr::null_mut();
    object_getInstanceVariable(view, b"earendelState\0".as_ptr().cast(), &mut pointer);
    (pointer as *const State).as_ref()
}
unsafe fn stop(app: Id, sender: Id) {
    send_object(app, b"stop:\0", sender);
    // A timer callback may stop while NSApplication is waiting for an event.
    // Wake its own queue; never synthesize or post events to another app.
    let make: unsafe extern "C" fn(Id, Sel, usize, Point, usize, f64, isize, Id, i16, isize, isize) -> Id =
        std::mem::transmute(objc_msgSend as *const ());
    let event = make(class(b"NSEvent\0"), selector(b"otherEventWithType:location:modifierFlags:timestamp:windowNumber:context:subtype:data1:data2:\0"),
                     15, Point { x: 0.0, y: 0.0 }, 0, 0.0, 0, ptr::null_mut(), 0, 0, 0);
    if !event.is_null() {
        let post: unsafe extern "C" fn(Id, Sel, Id, bool) = std::mem::transmute(objc_msgSend as *const ());
        post(app, selector(b"postEvent:atStart:\0"), event, true);
    }
}
unsafe fn guarded(view: Id, operation: impl FnOnce(&State)) {
    let _pool = Pool::new();
    if let Some(state) = state(view) {
        if catch_unwind(AssertUnwindSafe(|| operation(state))).is_err() {
            state.failed.set(true);
            stop(state.app, view);
        }
    }
}
unsafe extern "C" fn yes(_view: Id, _method: Sel) -> bool { true }
unsafe extern "C" fn draw(view: Id, _method: Sel, _dirty: Rect) {
    guarded(view, |state| {
        let bounds: unsafe extern "C" fn(Id, Sel) -> Rect = std::mem::transmute(objc_msgSend as *const ());
        let rect = bounds(view, selector(b"bounds\0"));
        if let Ok(mut app) = state.application.try_borrow_mut() {
            probe_frame_begin();
            app.render(&Canvas { width: rect.size.width, height: rect.size.height });
            probe_frame_end(rect.size.width, rect.size.height);
        }
    });
}
unsafe extern "C" fn tick(view: Id, _method: Sel, _timer: Id) {
    guarded(view, |state| {
        let now = Instant::now();
        let elapsed = now.saturating_duration_since(state.previous_tick.replace(now)).as_secs_f64().min(0.25);
        let (keys, expired) = probe_due();
        if let Ok(mut app) = state.application.try_borrow_mut() {
            app.tick(elapsed);
            // Probe keys arrive like key events: before the next tick, never inside render.
            for key in keys { app.key(key); }
        }
        send_boolean(view, b"setNeedsDisplay:\0", true);
        if expired { send_object(state.window, b"performClose:\0", view); }
    });
}
fn key_for_code(code: u16) -> Option<Key> {
    match code {
        0x7e => Some(Key::Up), 0x7d => Some(Key::Down), 0x7b => Some(Key::Left), 0x7c => Some(Key::Right),
        0x0d => Some(Key::W), 0x00 => Some(Key::A), 0x01 => Some(Key::S), 0x02 => Some(Key::D),
        0x31 => Some(Key::Space), 0x0f => Some(Key::R), 0x35 => Some(Key::Escape), _ => None,
    }
}
unsafe extern "C" fn key_down(view: Id, _method: Sel, event: Id) {
    guarded(view, |state| {
        let get: unsafe extern "C" fn(Id, Sel) -> u16 = std::mem::transmute(objc_msgSend as *const ());
        if let Some(key) = key_for_code(get(event, selector(b"keyCode\0"))) {
            if let Ok(mut app) = state.application.try_borrow_mut() { app.key(key); }
            if key == Key::Escape { send_object(state.window, b"performClose:\0", view); }
            send_boolean(view, b"setNeedsDisplay:\0", true);
        }
    });
}
unsafe extern "C" fn closed(view: Id, _method: Sel, _notification: Id) {
    if let Some(state) = state(view) { stop(state.app, view); }
}

static NEXT_CLASS: AtomicUsize = AtomicUsize::new(0);
static RUNNING: AtomicBool = AtomicBool::new(false);
struct Running;
impl Drop for Running { fn drop(&mut self) { RUNNING.store(false, Ordering::Release); } }

unsafe fn view_class() -> Result<Id, String> {
    let name = CString::new(format!("EarendelCanvas_{}", NEXT_CLASS.fetch_add(1, Ordering::Relaxed)))
        .map_err(|_| "Invalid native class name")?;
    let result = objc_allocateClassPair(class(b"NSView\0"), name.as_ptr(), 0);
    if result.is_null() { return Err("Cannot allocate native view class".into()); }
    let added = class_addIvar(result, b"earendelState\0".as_ptr().cast(), std::mem::size_of::<*mut State>(),
                             3, b"^v\0".as_ptr().cast())
        && class_addMethod(result, selector(b"drawRect:\0"),
            std::mem::transmute(draw as unsafe extern "C" fn(Id, Sel, Rect)), b"v@:{CGRect={CGPoint=dd}{CGSize=dd}}\0".as_ptr().cast())
        && class_addMethod(result, selector(b"keyDown:\0"),
            std::mem::transmute(key_down as unsafe extern "C" fn(Id, Sel, Id)), b"v@:@\0".as_ptr().cast())
        && class_addMethod(result, selector(b"acceptsFirstResponder\0"),
            std::mem::transmute(yes as unsafe extern "C" fn(Id, Sel) -> bool), b"B@:\0".as_ptr().cast())
        && class_addMethod(result, selector(b"isFlipped\0"),
            std::mem::transmute(yes as unsafe extern "C" fn(Id, Sel) -> bool), b"B@:\0".as_ptr().cast())
        && class_addMethod(result, selector(b"earendelTick:\0"),
            std::mem::transmute(tick as unsafe extern "C" fn(Id, Sel, Id)), b"v@:@\0".as_ptr().cast())
        && class_addMethod(result, selector(b"windowWillClose:\0"),
            std::mem::transmute(closed as unsafe extern "C" fn(Id, Sel, Id)), b"v@:@\0".as_ptr().cast());
    if !added { objc_disposeClassPair(result); return Err("Cannot register native view methods".into()); }
    objc_registerClassPair(result);
    Ok(result)
}

/// Opens a resizable AppKit window and returns after close/Escape.
/// Run on the main thread. Callback panic returns Err without crossing the FFI.
/// This starts an event loop; actual rendering/input still require native proof.
pub fn run(title: &str, width: f64, height: f64, application: impl Application + 'static) -> Result<(), String> {
    if !width.is_finite() || !height.is_finite() || !(64.0..=8192.0).contains(&width)
        || !(64.0..=8192.0).contains(&height) || title.len() > 4096 {
        return Err("Invalid window dimensions or title".into());
    }
    unsafe {
        let main_thread: unsafe extern "C" fn(Id, Sel) -> bool = std::mem::transmute(objc_msgSend as *const ());
        if !main_thread(class(b"NSThread\0"), selector(b"isMainThread\0")) {
            return Err("AppKit must run on the main thread".into());
        }
        if RUNNING.swap(true, Ordering::AcqRel) { return Err("An AppKit application is already running".into()); }
        let _running = Running;
        let _pool = Pool::new();
        for name in [b"NSApplication\0".as_slice(), b"NSWindow\0", b"NSView\0", b"NSTimer\0", b"NSString\0",
                     b"NSFont\0", b"NSColor\0", b"NSDictionary\0", b"NSAutoreleasePool\0", b"NSEvent\0"] {
            if class(name).is_null() { return Err("Required AppKit/Foundation class is unavailable".into()); }
        }
        let app = send_id(class(b"NSApplication\0"), b"sharedApplication\0");
        if app.is_null() { return Err("Cannot initialize NSApplication".into()); }
        let policy: unsafe extern "C" fn(Id, Sel, isize) -> bool = std::mem::transmute(objc_msgSend as *const ());
        let current_policy: unsafe extern "C" fn(Id, Sel) -> isize = std::mem::transmute(objc_msgSend as *const ());
        // AppKit can return NO when the requested Regular policy is already active.
        if current_policy(app, selector(b"activationPolicy\0")) != 0 {
            policy(app, selector(b"setActivationPolicy:\0"), 0);
            if current_policy(app, selector(b"activationPolicy\0")) != 0 {
                return Err("Cannot activate native application".into());
            }
        }
        let frame = Rect { origin: Point { x: 0.0, y: 0.0 }, size: Size { width, height } };
        let init_window: unsafe extern "C" fn(Id, Sel, Rect, usize, usize, bool) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        let window = Owned(init_window(send_id(class(b"NSWindow\0"), b"alloc\0"),
            selector(b"initWithContentRect:styleMask:backing:defer:\0"), frame, 1 | 2 | 8, 2, false));
        if window.0.is_null() { return Err("Cannot create native window".into()); }
        send_boolean(window.0, b"setReleasedWhenClosed:\0", false);
        let init_view: unsafe extern "C" fn(Id, Sel, Rect) -> Id = std::mem::transmute(objc_msgSend as *const ());
        let view = Owned(init_view(send_id(view_class()?, b"alloc\0"), selector(b"initWithFrame:\0"), frame));
        if view.0.is_null() { return Err("Cannot create native canvas".into()); }
        let state = Box::new(State { application: RefCell::new(Box::new(application)), app, window: window.0,
                                    previous_tick: Cell::new(Instant::now()), failed: Cell::new(false) });
        if object_setInstanceVariable(view.0, b"earendelState\0".as_ptr().cast(),
            (&*state as *const State).cast_mut().cast()).is_null() {
            return Err("Cannot attach application state".into());
        }
        let _binding = Binding { view: view.0, window: window.0 };
        let label = Owned(native_string(title));
        if label.0.is_null() { return Err("Cannot create window title".into()); }
        send_object(window.0, b"setTitle:\0", label.0);
        send_object(window.0, b"setContentView:\0", view.0);
        send_object(window.0, b"setDelegate:\0", view.0);
        send_void(window.0, b"center\0");
        let create_timer: unsafe extern "C" fn(Id, Sel, f64, Id, Sel, Id, bool) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        let timer = create_timer(class(b"NSTimer\0"), selector(b"scheduledTimerWithTimeInterval:target:selector:userInfo:repeats:\0"),
                                 1.0 / 60.0, view.0, selector(b"earendelTick:\0"), ptr::null_mut(), true);
        if timer.is_null() { return Err("Cannot schedule application timer".into()); }
        let _timer = Timer(send_id(timer, b"retain\0"));
        send_object(window.0, b"makeKeyAndOrderFront:\0", ptr::null_mut());
        let focus: unsafe extern "C" fn(Id, Sel, Id) -> bool = std::mem::transmute(objc_msgSend as *const ());
        if !focus(window.0, selector(b"makeFirstResponder:\0"), view.0) { return Err("Cannot focus native canvas".into()); }
        send_boolean(app, b"activateIgnoringOtherApps:\0", true);
        send_void(app, b"run\0");
        if state.failed.get() { Err("Application callback panicked".into()) } else { Ok(()) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn arm64_geometry_layout() { assert_eq!(std::mem::size_of::<Rect>(), 32); assert_eq!(std::mem::align_of::<Rect>(), 8); }
    #[test] fn known_physical_keys() { assert_eq!(key_for_code(0x7e), Some(Key::Up)); assert_eq!(key_for_code(0x0d), Some(Key::W)); assert_eq!(key_for_code(0xffff), None); }
    #[test] fn colors_are_finite_and_bounded() { assert_eq!(component(f64::NAN), 0.0); assert_eq!(component(-2.0), 0.0); assert_eq!(component(3.0), 1.0); }
    struct Empty;
    impl Application for Empty { fn render(&mut self, _: &Canvas) {} }
    #[test] fn invalid_dimensions_fail_before_appkit() { assert!(run("Fixture", f64::NAN, 400.0, Empty).is_err()); }
    #[test] fn sample_size_keeps_aspect_and_bounds() {
        assert_eq!(sample_size(4112, 2658, 160, 160), (160, 103));
        assert_eq!(sample_size(100, 50, 400, 400), (100, 50));
        assert_eq!(sample_size(0, 50, 10, 10), (0, 0));
    }
    #[test] fn invalid_sample_size_fails_before_capture() {
        assert!(capture_screen(0, 10).is_err());
        assert!(capture_screen(10, 2048).is_err());
    }
    #[test] fn probe_keys_parse_sorted_and_reject_garbage() {
        assert_eq!(parse_probe_keys("Space@5.5, R@3,bogus@1,R@-2,W@x"), vec![(3.0, Key::R), (5.5, Key::Space)]);
        assert!(parse_probe_keys("").is_empty());
    }
    #[test] fn probe_json_escapes_text() {
        assert_eq!(json_string("a\"b\\c\n\u{1}"), "\"a\\\"b\\\\c\\n\\u0001\"");
        assert_eq!(json_number(f64::NAN), "null");
        assert_eq!(json_color(Color::rgb(2.0, 0.5, -1.0)), "[1.00,0.50,0.00,1.00]");
    }
    #[test] fn recording_is_inert_without_an_open_frame() {
        record("{}".into());
        assert!(FRAME.with(|frame| frame.borrow().is_none()));
    }
    #[test] fn completion_block_has_the_clang_abi_layout() {
        // isa, flags, reserved, invoke, descriptor, then the captured slot pointer.
        assert_eq!(std::mem::size_of::<Block<usize>>(), 40);
        let slot = Arc::new(Slot { value: Mutex::new(None), done: Condvar::new() });
        let literal = unsafe { block(0usize, &slot) };
        let base = ptr::addr_of!(literal) as usize;
        assert_eq!(ptr::addr_of!(literal.invoke) as usize - base, 16);
        assert_eq!(ptr::addr_of!(literal.descriptor) as usize - base, 24);
        assert_eq!(unsafe { (*literal.descriptor).size }, 40);
        assert_eq!(Arc::strong_count(&slot), 2);
        unsafe { complete(&literal, Ok(7)) };
        assert_eq!(Arc::strong_count(&slot), 1);   // the completion released the block's reference
        assert_eq!(wait(&slot, Duration::from_millis(10)), Ok(7));
    }
    #[test] fn a_capture_that_never_completes_times_out() {
        let slot = Slot { value: Mutex::new(None), done: Condvar::new() };
        assert_eq!(wait(&slot, Duration::from_millis(20)), Err("Screen capture timed out".into()));
    }
    #[test] fn sample_get_is_bounded() {
        let sample = ScreenSample { width: 2, height: 1, pixels: vec![[1, 2, 3], [4, 5, 6]] };
        assert_eq!(sample.get(1, 0), Some([4, 5, 6]));
        assert_eq!(sample.get(2, 0), None);
    }
}
