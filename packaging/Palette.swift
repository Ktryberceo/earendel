import Cocoa

/// Earendel's colours, from the final identity (assets/brand/final/brand.json, final-1): Night
/// #081321, Ice #C7E6F3, Paper #F2F5F7. Copper is not part of it. The accent is Ice in the dark
/// appearance; in the light one it is Ice's hue (198°) at 30 % lightness, #1f5f7a, because Ice on
/// a light surface is too pale to read and Night is too close to black to read as an accent.
/// Filled controls are Night in light and Ice in dark, as the logo's two versions. Every value
/// passes WCAG AA (at least 4.5:1) on the app's light (#ffffff, #f5f5f7, #ececee) and dark
/// (#171717, #1c1c1e, #262626) backgrounds. The same values are in loader.js and chat.css.
enum EarendelPalette {
    static let night = rgb(0x081321)
    static let ice = rgb(0xc7e6f3)
    static let paper = rgb(0xf2f5f7)
    /// Text, icons, section labels and the focus ring.
    static let accent = dynamic(light: 0x1f5f7a, dark: 0xc7e6f3)
    /// Filled buttons, as the logo: Night on light surfaces, Ice on dark ones.
    static let fill = dynamic(light: 0x081321, dark: 0xc7e6f3)
    /// The chat page's background (chat.css --earendel-page), for what the window draws around it:
    /// the strip under the title bar and the web view's own background.
    static let page = NSColor(name: nil) { appearance in
        appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? rgb(0x171717) : rgb(0xffffff)
    }

    static func rgb(_ value: Int) -> NSColor {
        NSColor(srgbRed: CGFloat((value >> 16) & 0xff) / 255, green: CGFloat((value >> 8) & 0xff) / 255,
                blue: CGFloat(value & 0xff) / 255, alpha: 1)
    }

    static func dynamic(light: Int, dark: Int) -> NSColor {
        NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? rgb(dark) : rgb(light)
        }
    }
}
