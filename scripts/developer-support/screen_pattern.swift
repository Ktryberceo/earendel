// Host-owned screen fixture for observe_app: covers the main display with equal vertical
// stripes of flat colours, so a developer can watch how its screen-reading app answers a
// screen whose content it knows.
//
//   screen_pattern <seconds> <RRGGBB,...> [<switch_at> <RRGGBB,...>]
//
// Normal window level, so the app launched afterwards stays above it.
import AppKit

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

func parseColors(_ list: String) -> [NSColor] {
    let colors = list.split(separator: ",").map { item -> NSColor in
        let hex = String(item)
        guard hex.count == 6, let value = Int(hex, radix: 16) else { fail("bad colour \(hex)") }
        return NSColor(srgbRed: CGFloat((value >> 16) & 255) / 255, green: CGFloat((value >> 8) & 255) / 255,
                       blue: CGFloat(value & 255) / 255, alpha: 1)
    }
    guard (1...12).contains(colors.count) else { fail("1 to 12 colours") }
    return colors
}

let arguments = CommandLine.arguments
guard arguments.count == 3 || arguments.count == 5, let seconds = Double(arguments[1]), seconds > 0, seconds <= 40 else {
    fail("usage: screen_pattern <seconds> <hex,...> [<switch_at> <hex,...>]")
}
let app = NSApplication.shared
app.setActivationPolicy(.regular)
guard let screen = NSScreen.main else { fail("no main screen") }
let window = NSWindow(contentRect: screen.frame, styleMask: [.borderless], backing: .buffered, defer: false)
let stripes = Stripes(frame: NSRect(origin: .zero, size: screen.frame.size), colors: parseColors(arguments[2]))
window.contentView = stripes
if arguments.count == 5 {
    guard let at = Double(arguments[3]), at > 0, at < seconds else { fail("bad switch time") }
    let second = parseColors(arguments[4])
    DispatchQueue.main.asyncAfter(deadline: .now() + at) { stripes.colors = second }
}
window.setFrame(screen.frame, display: true)
window.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps: true)
DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { app.terminate(nil) }
app.run()
