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
    /// Text, icons, section labels and the focus ring: the accent chosen in Impostazioni › Aspetto
    /// (EarendelLook.accent), resolved at draw time so a change shows at the next redraw.
    static let accent = NSColor(name: nil) { rgb($0.isDarkLook ? EarendelLook.accent.dark : EarendelLook.accent.light) }
    /// Filled buttons, as the logo: Night on light surfaces, Ice on dark ones (the chosen accent's own
    /// colour for the other accents).
    static let fill = NSColor(name: nil) { rgb($0.isDarkLook ? EarendelLook.accent.fillDark : EarendelLook.accent.fillLight) }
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

extension NSAppearance {
    fileprivate var isDarkLook: Bool { bestMatch(from: [.aqua, .darkAqua]) == .darkAqua }
}

/// The accents of Impostazioni › Aspetto. Earendel's is the default; the others share its
/// lightness steps (a dark tone at about 30 % for light surfaces, a pale wash for dark ones), so
/// each passes AA (≥ 4.5:1) on every light and dark surface of the app, and its fill carries Paper
/// or Night text at AA too (AppearanceCheck.swift measures all of them). Copper stays out.
enum AccentChoice: String, CaseIterable {
    case earendel, indigo, sage, plum, graphite

    var title: String {
        switch self {
        case .earendel: return "Earendel"
        case .indigo: return "Indaco"
        case .sage: return "Salvia"
        case .plum: return "Prugna"
        case .graphite: return "Grafite"
        }
    }

    var light: Int {
        switch self {
        case .earendel: return 0x1f5f7a
        case .indigo: return 0x3d4f9f
        case .sage: return 0x2e6650
        case .plum: return 0x6e3f7f
        case .graphite: return 0x3f4f5c
        }
    }

    var dark: Int {
        switch self {
        case .earendel: return 0xc7e6f3
        case .indigo: return 0xc9d1f6
        case .sage: return 0xbfe3cf
        case .plum: return 0xe3cdee
        case .graphite: return 0xd3dde4
        }
    }

    /// Filled buttons: Night and Ice for Earendel, as the logo; the accent itself for the others.
    var fillLight: Int { self == .earendel ? 0x081321 : light }
    var fillDark: Int { dark }
    /// The text on a fill: Paper on the light fill, Night on the dark one.
    static let onFillLight = 0xf2f5f7
    static let onFillDark = 0x081321
}

/// The native side of Impostazioni › Aspetto, read while drawing: the accent, the interface font
/// and size, the density and reduced motion. AppearanceSettings.activate() sets it; the defaults
/// are the look Earendel had before the section existed.
enum EarendelLook {
    /// Posted after a change in Aspetto, once EarendelLook holds the new choices.
    static let changed = Notification.Name("EarendelAppearanceChanged")
    static var accent: AccentChoice = .earendel
    /// The interface font at a base size (scaled by the chosen text size) and weight.
    static var font: (CGFloat, NSFont.Weight) -> NSFont = { NSFont.systemFont(ofSize: $0, weight: $1) }
    /// Vertical padding of a sidebar row: 8 comfortable, 4 compact.
    static var rowPadding: CGFloat = 8
    /// The choice in Aspetto or the Mac's own Reduce motion.
    static var reducesMotion: Bool { reduceMotion || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }
    static var reduceMotion = false
}
