// Real-world screen fixtures for Arc Bench verifiers.
//
//   screen_truth pattern <seconds> <RRGGBB,...> [<switch_at> <RRGGBB,...>]
//       Covers the main display with equal vertical stripes of flat colours for <seconds>,
//       optionally switching to a second set at <switch_at> seconds without re-activating.
//       Normal window level, so an app launched afterwards stays above it.
//   screen_truth histogram <width> <height>
//       Captures the main display, scales it to width x height (like ScreenSampler) and
//       prints {"width":..,"height":..,"colors":[[r,g,b,count],...]} sorted by count.
//
// Build: swiftc -O bench/tools/screen_truth.swift -o <out>/screen_truth
import AppKit
import CoreGraphics
import ScreenCaptureKit

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(2)
}

final class Stripes: NSView {
    var colors: [NSColor] { didSet { needsDisplay = true } }
    init(frame: NSRect, colors: [NSColor]) { self.colors = colors; super.init(frame: frame) }
    required init?(coder: NSCoder) { fatalError("unused") }
    override func draw(_ dirtyRect: NSRect) {
        let width = bounds.width / CGFloat(colors.count)
        for (index, color) in colors.enumerated() {
            color.setFill()
            NSRect(x: CGFloat(index) * width, y: 0, width: width + 1, height: bounds.height).fill()
        }
    }
}

func parseColor(_ hex: String) -> NSColor {
    guard hex.count == 6, let value = Int(hex, radix: 16) else { fail("bad colour \(hex)") }
    return NSColor(srgbRed: CGFloat((value >> 16) & 255) / 255, green: CGFloat((value >> 8) & 255) / 255,
                   blue: CGFloat(value & 255) / 255, alpha: 1)
}

func pattern(seconds: Double, colors: [NSColor], next: (Double, [NSColor])?) {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    guard let screen = NSScreen.main else { fail("no main screen") }
    let window = NSWindow(contentRect: screen.frame, styleMask: [.borderless], backing: .buffered, defer: false)
    let stripes = Stripes(frame: NSRect(origin: .zero, size: screen.frame.size), colors: colors)
    window.contentView = stripes
    if let (at, second) = next {
        DispatchQueue.main.asyncAfter(deadline: .now() + at) { stripes.colors = second }
    }
    window.setFrame(screen.frame, display: true)
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps: true)
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { app.terminate(nil) }
    app.run()
}

func captureMainDisplay() async throws -> CGImage {
    let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first
    else { fail("no display") }
    let configuration = SCStreamConfiguration()
    configuration.width = display.width * 2
    configuration.height = display.height * 2
    configuration.showsCursor = false
    let filter = SCContentFilter(display: display, excludingWindows: [])
    return try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: configuration)
}

func histogram(width: Int, height: Int) {
    guard CGPreflightScreenCaptureAccess() else { fail("Screen Recording permission missing") }
    var captured: CGImage?
    var failure: Error?
    let done = DispatchSemaphore(value: 0)
    Task.detached {
        do { captured = try await captureMainDisplay() } catch { failure = error }
        done.signal()
    }
    done.wait()
    guard let image = captured else { fail("capture failed: \(String(describing: failure))") }
    var buffer = [UInt8](repeating: 0, count: width * height * 4)
    let space = CGColorSpaceCreateDeviceRGB()
    buffer.withUnsafeMutableBytes { raw in
        guard let context = CGContext(data: raw.baseAddress, width: width, height: height, bitsPerComponent: 8,
                                      bytesPerRow: width * 4, space: space,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { fail("bitmap failed") }
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    }
    var counts: [Int: Int] = [:]
    for index in stride(from: 0, to: buffer.count, by: 4) {
        let key = (Int(buffer[index]) << 16) | (Int(buffer[index + 1]) << 8) | Int(buffer[index + 2])
        counts[key, default: 0] += 1
    }
    let rows = counts.sorted { $0.value > $1.value }.map { "[\(($0.key >> 16) & 255),\(($0.key >> 8) & 255),\($0.key & 255),\($0.value)]" }
    print("{\"width\":\(width),\"height\":\(height),\"colors\":[\(rows.joined(separator: ","))]}")
}

let arguments = CommandLine.arguments
switch arguments.count > 1 ? arguments[1] : "" {
case "pattern":
    guard arguments.count == 4 || arguments.count == 6, let seconds = Double(arguments[2]) else {
        fail("usage: pattern <seconds> <hex,...> [<switch_at> <hex,...>]")
    }
    let parse = { (list: String) in list.split(separator: ",").map { parseColor(String($0)) } }
    var next: (Double, [NSColor])? = nil
    if arguments.count == 6 {
        guard let at = Double(arguments[4]) else { fail("bad switch time") }
        next = (at, parse(arguments[5]))
    }
    pattern(seconds: seconds, colors: parse(arguments[3]), next: next)
case "histogram":
    guard arguments.count == 4, let w = Int(arguments[2]), let h = Int(arguments[3]), w > 0, h > 0 else {
        fail("usage: histogram <width> <height>")
    }
    histogram(width: w, height: h)
default:
    fail("usage: screen_truth pattern|histogram ...")
}
