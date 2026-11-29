# Rust without crates: AppKit FFI on macOS arm64

General technical reference checked against the local headers on 2026-10-10. Target: `aarch64-apple-darwin`, the Rust standard library and Apple frameworks already installed. It needs no `objc`, `cocoa`, Cargo or download. The examples define the FFI boundary; they are not a complete application nor a proof of the GUI.

The authoritative module is [scripts/developer-support/earendel_macos.rs](../../../scripts/developer-support/earendel_macos.rs). Its tests stay in the host source; the application seed may leave out the `#[cfg(test)]` suffix to keep the support's verification separate from the tests of the application logic.

## API example `earendel_macos.counter.v1`

This neutral counter shows the callbacks of the prepared API: `tick` accumulates
small deltas, `key` resets the state and `render` draws in the AppKit context.
Each delta is capped at 0.25 seconds: comparing a single delta with a longer
interval would stop the update. The test calls the real callbacks with deltas
of 0.125 seconds; it does not call `render` from a CLI test.

```rust
mod earendel_macos;
use earendel_macos::{Application, Canvas, Color, Key};
#[derive(Default)]
struct Counter { elapsed: f64, value: u64 }
impl Application for Counter {
    fn tick(&mut self, delta: f64) {
        self.elapsed += delta;
        while self.elapsed >= 0.5 {
            self.elapsed -= 0.5; self.value += 1;
        }
    }
    fn key(&mut self, key: Key) {
        if key == Key::Space { *self = Self::default(); }
    }
    fn render(&mut self, canvas: &Canvas) {
        canvas.clear(Color::rgb(0.1, 0.1, 0.1));
        canvas.text(12.0, 24.0, 16.0, &self.value.to_string(), Color::rgb(1.0, 1.0, 1.0));
    }
}
fn main() -> Result<(), String> {
    earendel_macos::run("Counter", 320.0, 180.0, Counter::default())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn callbacks_accumulate_small_deltas() {
        let mut state = Counter::default();
        for _ in 0..3 { state.tick(0.125); }
        assert_eq!(state.value, 0);
        state.tick(0.125); assert_eq!(state.value, 1);
        state.tick(0.125); state.key(Key::Space);
        assert_eq!((state.elapsed, state.value), (0.0, 0));
    }
}
```

The planner receives this labelled example only in the first context of a new
graphical Rust project with prepared support, without application sources or
feedback. It stays documentation: it is not written into the project or the SDK
seed, does not enter the receipts and does not count as a test of the requested
application. Compiling and testing the callback check the use of the API; the
GUI needs a separate trial. Repairs and existing projects receive the textual
API and their own sources/results, without repeating the example.

## Minimal types and symbols

`NSObject` and `NSView` are classes of the Objective-C runtime, not Rust types to import or superclasses of a `struct`. `struct Controller: NSObject` is not Rust syntax. An Objective-C object stays opaque; the subclass is registered in the runtime.

```rust
use std::ffi::{c_char, c_void};
type Id = *mut c_void;
type Class = *mut c_void;
type Sel = *mut c_void;
type Imp = unsafe extern "C" fn();

#[repr(C)] #[derive(Clone, Copy)]
struct NSPoint { x: f64, y: f64 }
#[repr(C)] #[derive(Clone, Copy)]
struct NSSize { width: f64, height: f64 }
#[repr(C)] #[derive(Clone, Copy)]
struct NSRect { origin: NSPoint, size: NSSize }

#[link(name = "objc")]
unsafe extern "C" {
    fn objc_getClass(name: *const c_char) -> Class;
    fn sel_registerName(name: *const c_char) -> Sel;
    fn objc_allocateClassPair(parent: Class, name: *const c_char, extra: usize) -> Class;
    fn objc_registerClassPair(class: Class);
    fn class_addMethod(class: Class, name: Sel, imp: Imp, types: *const c_char) -> bool;
    fn class_addIvar(class: Class, name: *const c_char, size: usize,
                     log2_alignment: u8, types: *const c_char) -> bool;
    fn object_setInstanceVariable(obj: Id, name: *const c_char, value: *mut c_void) -> *mut c_void;
    fn object_getInstanceVariable(obj: Id, name: *const c_char, out: *mut *mut c_void) -> *mut c_void;
    fn objc_msgSend();
}
#[link(name = "AppKit", kind = "framework")]
unsafe extern "C" { fn NSRectFill(rect: NSRect); }
#[link(name = "Foundation", kind = "framework")]
unsafe extern "C" {}
```

On this verified **macOS arm64** target, `BOOL` is C `bool`: use Rust `bool`, including callback returns and `class_addMethod`. Clang's preprocessor reports `__OBJC_BOOL_IS_BOOL=1`. Do not extrapolate to Intel macOS, where the ABI can use signed `char`. `NSInteger` maps to `isize`, `NSUInteger` to `usize`, `CGFloat` to `f64`; `NSEvent.keyCode` returns `u16`.

## Message ABI: one exact function signature per selector

`objc_msgSend` is a trampoline. Cast its address to the **complete nonvariadic C function pointer** matching the actual method, then call that pointer. Do not call the raw declaration, cast every call to an object-returning signature, or treat Objective-C messaging as C variadic arguments. Apple arm64's variadic argument ABI is different.

For example, within an `unsafe` block:

```rust
let send: unsafe extern "C" fn(Id, Sel, NSRect) -> Id =
    std::mem::transmute(objc_msgSend as *const ());
let initialized_view = send(allocated_view, init_with_frame_selector, frame);
```

These variables are placeholders, not a ready-to-run fragment. `init` may return a different pointer or null: keep and check its return value.

| Selector | Exact Rust call shape after casting |
| --- | --- |
| `alloc`, `init`, `sharedApplication` | `fn(Id, Sel) -> Id` |
| `initWithFrame:` | `fn(Id, Sel, NSRect) -> Id` |
| `initWithContentRect:styleMask:backing:defer:` | `fn(Id, Sel, NSRect, usize, usize, bool) -> Id` |
| `setContentView:`, `makeKeyAndOrderFront:` | `fn(Id, Sel, Id)` |
| `makeFirstResponder:` | `fn(Id, Sel, Id) -> bool` |
| `setActivationPolicy:` | `fn(Id, Sel, isize) -> bool` |
| `setNeedsDisplay:` | `fn(Id, Sel, bool)` |
| `bounds` | `fn(Id, Sel) -> NSRect` |
| `run`, `finishLaunching` | `fn(Id, Sel)` |
| `scheduledTimerWithTimeInterval:target:selector:userInfo:repeats:` | `fn(Id, Sel, f64, Id, Sel, Id, bool) -> Id` |

All table signatures mean `unsafe extern "C" fn`. A class receiver has the same pointer ABI as `Id`. Selector colons must match the argument count. C names are NUL-terminated, e.g. `b"NSView\0".as_ptr().cast()`.

`NSRect` is a nested C aggregate of four doubles: size 32, alignment 8 on arm64. Pass/return it **by value**, with `#[repr(C)]` on all nested structures. Do not replace it with a pointer, four integer arguments, or `f32`. Clang IR from the local headers confirms a `[4 x double]` by-value argument and a `CGRect` return through `objc_msgSend`. `objc_msgSend_stret` and its super variant are explicitly unavailable on arm64; ordinary typed `objc_msgSend` handles this target's aggregate return. Intel struct-return handling requires a separate ABI review.

## Registering a view and callbacks

1. Look up `NSView`, check for null, allocate a uniquely named subclass with `objc_allocateClassPair(parent, name, 0)`, and check for failure/name collisions.
2. Before registration, add any state-pointer ivar with size 8, **alignment exponent 3**, encoding `^v` on arm64. Store a separately allocated Rust state pointer, not an assumed Rust layout inside the Objective-C object. `object_getInstanceVariable` writes the pointer through its output argument; its return value is an ivar descriptor, not the stored value.
3. Add C-ABI callback implementations with their exact method encoding, check every `class_addMethod` result, then call `objc_registerClassPair`. Allocate and initialize instances only after registration.

| Override/callback | Rust implementation shape | Compact encoding on arm64 |
| --- | --- | --- |
| `drawRect:` | `unsafe extern "C" fn(Id, Sel, NSRect)` | `v@:{CGRect={CGPoint=dd}{CGSize=dd}}` |
| `keyDown:` | `unsafe extern "C" fn(Id, Sel, Id)` | `v@:@` |
| `acceptsFirstResponder` | `unsafe extern "C" fn(Id, Sel) -> bool` | `B@:` |
| Timer target such as `tick:` | `unsafe extern "C" fn(Id, Sel, Id)` | `v@:@` |

Convert the typed callback function pointer to `Imp` solely for registration; its true function signature remains the one above. Every method receives hidden `self` and `_cmd` arguments. Use a target/selector timer; block-based timer APIs require an additional Blocks ABI implementation.

Keep AppKit initialization, event loop, state access and drawing on the main thread; do not opt into concurrent drawing. A keyboard view must accept first responder and be installed with `makeFirstResponder:` on its window. Drawing belongs in `drawRect:` with the current AppKit graphics context; invalidate with `setNeedsDisplay:` rather than drawing from a worker or timer. Window setup and a live `NSApplication.run` event loop are necessary; compilation and process survival do not prove rendering or keyboard input.

## Ownership and common failures

- Use an autorelease pool (`NSAutoreleasePool` through messages is available without importing a crate), balance owned `alloc`/`init` objects, retain long-lived objects where required, and invalidate timers on shutdown. Rust does not provide Objective-C ARC automatically. Cocoa containers/delegates can have different ownership semantics.
- Free an ivar's `Box::into_raw` state exactly once in a correctly implemented destruction path; do not store references to stack locals. If overriding a superclass method, call its superclass implementation when required using typed `objc_msgSendSuper` and `#[repr(C)] struct { receiver: Id, super_class: Class }`; `super_class` is the first class to search. Sending the same selector to `self` recursively is not a super call.
- Never unwind a Rust panic across the C callback boundary, and avoid reentrant mutable aliases. Objective-C exceptions are not ordinary Rust `Result` values or Rust panics.
- Frequent compile failures: missing external `objc` crate, nonexistent Rust inheritance, undefined Objective-C class identifiers, declaring a selector as a callable C symbol, untyped `transmute` of a function item, and missing framework links. Frequent runtime failures: wrong return type/BOOL width, wrong `NSRect` layout, missing callback hidden arguments, a null/incorrectly initialized object, stale state pointers, or a missing event loop/first responder.
- This reference does not authorize shell commands, dependency installation, sandbox changes or cloud use. It does not establish GUI functionality, release compatibility, signing or distribution readiness. Use the existing fixed build/test/launch profiles and obtain actual native interaction evidence separately.

## Local sources inspected

SDK root reported by `xcrun --sdk macosx --show-sdk-path`:
`/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX27.0.sdk`.
The following paths are relative to that exact root:

- `usr/include/objc/objc.h` — opaque types, `BOOL`, `IMP`, selectors.
- `usr/include/objc/runtime.h` — class/method/ivar registration and state access.
- `usr/include/objc/message.h` — typed dispatch requirement, super layout, arm64 stret exclusion.
- `usr/include/objc/NSObjCRuntime.h` — integer widths.
- `System/Library/Frameworks/CoreGraphics.framework/Versions/A/Headers/CGBase.h` and `CGGeometry.h` — double geometry and layout.
- `System/Library/Frameworks/Foundation.framework/Versions/C/Headers/NSGeometry.h`, `NSObjCRuntime.h`, `NSTimer.h`, `NSString.h` — NS geometry aliases, timer and string signatures.
- `System/Library/Frameworks/AppKit.framework/Versions/C/Headers/NSView.h`, `NSResponder.h`, `NSWindow.h`, `NSApplication.h`, `NSEvent.h`, `NSRunningApplication.h`, `NSGraphics.h` — callback, focus, event loop, window and drawing contracts.

Verification also used Clang preprocessing for `arm64-apple-macos11` and in-memory LLVM IR generation for typed `objc_msgSend` with `NSRect`; no application, dependency installation or model inference was performed.
