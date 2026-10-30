import Cocoa

/// Earendel's colours, from the approved design EAR-131-UX01: copper is the accent, petrol the
/// second tone, in place of the system blue. Each has a light and a dark value; both pass WCAG AA
/// (at least 4.5:1) on the app's light (#ffffff, #f5f5f7, #ececee) and dark (#171717, #1c1c1e,
/// #262626) backgrounds. The same values are in loader.js and chat.css for the chat page.
enum EarendelPalette {
    static let copper = dynamic(light: 0x9a5530, dark: 0xdba480)
    static let petrol = dynamic(light: 0x1d6670, dark: 0x7fc4cd)
    static var accent: NSColor { copper }

    static func rgb(_ value: Int) -> NSColor {
        NSColor(srgbRed: CGFloat((value >> 16) & 0xff) / 255, green: CGFloat((value >> 8) & 0xff) / 255,
                blue: CGFloat(value & 0xff) / 255, alpha: 1)
    }

    private static func dynamic(light: Int, dark: Int) -> NSColor {
        NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? rgb(dark) : rgb(light)
        }
    }
}
