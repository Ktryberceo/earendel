import Cocoa

/// The two avatars, chosen in Impostazioni: one for the person, one for Arc. Both are drawn in the
/// logo palette (assets/brand/final/brand.json): Arc on night with ice marks, the person on ice with
/// night letters, so the two never look alike and both read in light and dark windows.
enum ArcAvatar: String, CaseIterable {
    /// The Earendel symbol (earendel-symbol-night.svg) in a night disc. The default.
    case circle
    /// The particle ring of the sidebar's section marks, larger.
    case particles

    var title: String {
        switch self {
        case .circle: return L("Cerchio di Earendel")
        case .particles: return L("Particelle")
        }
    }
}

enum PersonAvatar: String, CaseIterable {
    case initials, image

    var title: String {
        switch self {
        case .initials: return L("Iniziali")
        case .image: return L("Immagine")
        }
    }
}

/// Saved in UserDefaults; the person's image is a 256 px PNG in Application Support, never the
/// original file (it may move or be large).
struct AvatarPrefs {
    static let arcKey = "EarendelArcAvatar"
    static let personKey = "EarendelPersonAvatar"
    static let nameKey = "EarendelPersonName"
    static let initialsKey = "EarendelPersonInitials"
    static let changed = Notification.Name("EarendelAvatarsChanged")

    var defaults: UserDefaults = .standard
    var folder: URL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Earendel", isDirectory: true)

    var arc: ArcAvatar {
        get { ArcAvatar(rawValue: defaults.string(forKey: Self.arcKey) ?? "") ?? .circle }
        nonmutating set { defaults.set(newValue.rawValue, forKey: Self.arcKey) }
    }
    var person: PersonAvatar {
        get {
            let chosen = PersonAvatar(rawValue: defaults.string(forKey: Self.personKey) ?? "") ?? .initials
            return chosen == .image && personImage == nil ? .initials : chosen
        }
        nonmutating set { defaults.set(newValue.rawValue, forKey: Self.personKey) }
    }
    /// The name the sidebar gives on hover over Impostazioni («Giuseppe · Impostazioni (⌘,)»); empty until
    /// the person writes one.
    var name: String {
        get { defaults.string(forKey: Self.nameKey) ?? "" }
        nonmutating set { defaults.set(newValue.trimmingCharacters(in: .whitespacesAndNewlines), forKey: Self.nameKey) }
    }
    /// One or two letters; written by the person, or taken from the name.
    var initials: String {
        get {
            let own = defaults.string(forKey: Self.initialsKey) ?? ""
            return own.isEmpty ? avatarInitials(from: name) : own
        }
        nonmutating set { defaults.set(String(avatarInitials(from: newValue, letters: true).prefix(2)), forKey: Self.initialsKey) }
    }

    var imageURL: URL { folder.appendingPathComponent("avatar-person.png") }

    var personImage: NSImage? {
        FileManager.default.fileExists(atPath: imageURL.path) ? NSImage(contentsOf: imageURL) : nil
    }

    /// Crops the picked image to its centre square, scales it to 256 px and saves it as PNG.
    func savePersonImage(from source: URL) -> Bool {
        guard let image = NSImage(contentsOf: source), let png = squarePNG(image, side: 256) else { return false }
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try png.write(to: imageURL, options: .atomic)
            person = .image
            return true
        } catch {
            return false
        }
    }

    func removePersonImage() {
        try? FileManager.default.removeItem(at: imageURL)
        person = .initials
    }
}

/// "Giuseppe Albrizio" → "GA", "arc" → "A"; `letters` keeps what was typed (for the initials field).
func avatarInitials(from text: String, letters: Bool = false) -> String {
    let words = text.split(whereSeparator: { !$0.isLetter && !$0.isNumber })
    if letters { return words.joined().uppercased() }
    let picked = words.count >= 2 ? [words[0], words[words.count - 1]] : Array(words.prefix(1))
    return picked.compactMap(\.first).map { String($0).uppercased() }.joined()
}

enum AvatarArt {
    /// brand.json: night #081321, ice #C7E6F3.
    static let night = NSColor(srgbRed: 0x08 / 255, green: 0x13 / 255, blue: 0x21 / 255, alpha: 1)
    static let ice = NSColor(srgbRed: 0xC7 / 255, green: 0xE6 / 255, blue: 0xF3 / 255, alpha: 1)

    static func arc(_ kind: ArcAvatar, side: CGFloat) -> NSImage {
        NSImage(size: NSSize(width: side, height: side), flipped: true) { rect in
            night.setFill()
            NSBezierPath(ovalIn: rect).fill()
            switch kind {
            case .circle: drawSymbol(in: rect.insetBy(dx: side * 0.16, dy: side * 0.16))
            case .particles: drawParticles(in: rect)
            }
            return true
        }
    }

    static func person(_ prefs: AvatarPrefs, side: CGFloat) -> NSImage {
        if prefs.person == .image, let picture = prefs.personImage {
            return NSImage(size: NSSize(width: side, height: side), flipped: false) { rect in
                NSBezierPath(ovalIn: rect).addClip()
                picture.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1)
                return true
            }
        }
        return initials(prefs.initials, side: side)
    }

    static func initials(_ letters: String, side: CGFloat) -> NSImage {
        NSImage(size: NSSize(width: side, height: side), flipped: false) { rect in
            ice.setFill()
            NSBezierPath(ovalIn: rect).fill()
            let shown = letters.isEmpty ? "?" : String(letters.prefix(2))
            let font = NSFont.systemFont(ofSize: side * (shown.count > 1 ? 0.38 : 0.46), weight: .semibold)
            let text = NSAttributedString(string: shown, attributes: [.font: font, .foregroundColor: night])
            let size = text.size()
            text.draw(at: NSPoint(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2))
            return true
        }
    }

    /// earendel-symbol-night.svg: two ice shapes inside a 252-radius circle centred at (256, 256) of a
    /// 512 box (y down). The arcs are its circle; the curves are copied from the file.
    private static func drawSymbol(in rect: NSRect) {
        let scale = rect.width / 512
        let upper = NSBezierPath()
        upper.move(to: NSPoint(x: 4, y: 256))
        upper.appendArc(withCenter: NSPoint(x: 256, y: 256), radius: 252, startAngle: 180, endAngle: 360, clockwise: false)
        upper.curve(to: NSPoint(x: 391, y: 324), controlPoint1: NSPoint(x: 492, y: 305), controlPoint2: NSPoint(x: 444, y: 333))
        upper.curve(to: NSPoint(x: 257, y: 224), controlPoint1: NSPoint(x: 326, y: 315), controlPoint2: NSPoint(x: 292, y: 277))
        upper.curve(to: NSPoint(x: 153, y: 116), controlPoint1: NSPoint(x: 217, y: 160), controlPoint2: NSPoint(x: 193, y: 116))
        upper.curve(to: NSPoint(x: 4, y: 256), controlPoint1: NSPoint(x: 99, y: 116), controlPoint2: NSPoint(x: 54, y: 170))
        upper.close()
        let lower = NSBezierPath()
        lower.move(to: NSPoint(x: 5.145, y: 280))
        lower.curve(to: NSPoint(x: 97, y: 192), controlPoint1: NSPoint(x: 14, y: 228), controlPoint2: NSPoint(x: 58, y: 186))
        lower.curve(to: NSPoint(x: 215, y: 307), controlPoint1: NSPoint(x: 148, y: 200), controlPoint2: NSPoint(x: 179, y: 263))
        lower.curve(to: NSPoint(x: 371, y: 370), controlPoint1: NSPoint(x: 265, y: 368), controlPoint2: NSPoint(x: 318, y: 382))
        lower.curve(to: NSPoint(x: 506.855, y: 280), controlPoint1: NSPoint(x: 437, y: 356), controlPoint2: NSPoint(x: 488, y: 321))
        lower.appendArc(withCenter: NSPoint(x: 256, y: 256), radius: 252, startAngle: 5.4649, endAngle: 174.5351, clockwise: false)
        lower.close()
        let transform = AffineTransform(m11: scale, m12: 0, m21: 0, m22: scale, tX: rect.minX, tY: rect.minY)
        ice.setFill()
        for path in [upper, lower] {
            path.transform(using: transform)
            path.fill()
        }
    }

    /// Eight dots on a ring, alternately large and small, as ParticleRing draws them.
    private static func drawParticles(in rect: NSRect) {
        let radius = rect.width * 0.27
        ice.setFill()
        for index in 0..<8 {
            let angle = CGFloat(index) * .pi / 4 - .pi / 2
            let dot = rect.width * (index % 2 == 0 ? 0.13 : 0.085)
            let centre = NSPoint(x: rect.midX + cos(angle) * radius, y: rect.midY + sin(angle) * radius)
            NSBezierPath(ovalIn: NSRect(x: centre.x - dot / 2, y: centre.y - dot / 2, width: dot, height: dot)).fill()
        }
    }
}

/// A PNG of `image`'s centre square at `side` pixels.
func squarePNG(_ image: NSImage, side: Int) -> Data? {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8,
                                        samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                        bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
    let source = image.size
    guard source.width > 0, source.height > 0 else { return nil }
    let edge = min(source.width, source.height)
    let crop = NSRect(x: (source.width - edge) / 2, y: (source.height - edge) / 2, width: edge, height: edge)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    NSGraphicsContext.current?.imageInterpolation = .high
    image.draw(in: NSRect(x: 0, y: 0, width: side, height: side), from: crop, operation: .copy, fraction: 1)
    NSGraphicsContext.restoreGraphicsState()
    return bitmap.representation(using: .png, properties: [:])
}

/// `data:image/png;base64,…` of an avatar, for the chat page.
func avatarDataURL(_ image: NSImage, side: Int = 96) -> String? {
    squarePNG(image, side: side).map { "data:image/png;base64," + $0.base64EncodedString() }
}

/// A round avatar of fixed size that follows the saved choice.
final class AvatarView: NSView {
    enum Who { case person, arc }
    let who: Who
    var prefs = AvatarPrefs() { didSet { needsDisplay = true } }
    private let side: CGFloat
    private var observer: NSObjectProtocol?

    init(_ who: Who, side: CGFloat) {
        self.who = who
        self.side = side
        super.init(frame: NSRect(x: 0, y: 0, width: side, height: side))
        translatesAutoresizingMaskIntoConstraints = false
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel(who == .arc ? L("Avatar di Arc") : L("Il tuo avatar"))
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: side), heightAnchor.constraint(equalToConstant: side)])
        observer = NotificationCenter.default.addObserver(forName: AvatarPrefs.changed, object: nil, queue: .main) { [weak self] _ in
            self?.needsDisplay = true
        }
    }

    required init?(coder: NSCoder) { nil }

    deinit {
        if let observer { NotificationCenter.default.removeObserver(observer) }
    }

    var image: NSImage {
        who == .arc ? AvatarArt.arc(prefs.arc, side: side) : AvatarArt.person(prefs, side: side)
    }

    override func draw(_ dirtyRect: NSRect) {
        image.draw(in: bounds)
    }
}
