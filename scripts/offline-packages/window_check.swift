// Prints the on-screen windows owned by a process: "<width>x<height> <title>" per line.
// Usage: window_check <pid>. Exit 0 if at least one window with a non-zero size is on screen.
import CoreGraphics
import Foundation

guard CommandLine.arguments.count == 2, let pid = Int32(CommandLine.arguments[1]) else {
    FileHandle.standardError.write("usage: window_check <pid>\n".data(using: .utf8)!)
    exit(2)
}
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
var found = 0
for w in list where (w[kCGWindowOwnerPID as String] as? Int32) == pid {
    let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
    let width = b["Width"] as? Double ?? 0, height = b["Height"] as? Double ?? 0
    let layer = w[kCGWindowLayer as String] as? Int ?? -1
    if width > 50 && height > 50 && layer == 0 {
        print("\(Int(width))x\(Int(height)) \(w[kCGWindowName as String] as? String ?? "")")
        found += 1
    }
}
exit(found > 0 ? 0 : 1)
