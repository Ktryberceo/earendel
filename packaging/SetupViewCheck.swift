import Cocoa
import Metal

/// Checks of the first-start screen as AppKit builds it (tests/test_setup_screen.py compiles and
/// runs it). The window is never shown and the sky is not rendered: no app launch, no drawing on
/// the GPU. Only the shader's compilation asks the Metal framework, and only when a device exists.
@main
enum SetupViewCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func line(_ json: String) -> String { "EARENDEL_SETUP " + json }

    /// Everything the setup part of the screen shows.
    static func shown(_ v: SetupView) -> [String] {
        [v.eyebrow.stringValue, v.headline.stringValue, v.amount.stringValue, v.percentLabel.stringValue,
         v.paceLabel.stringValue, "\(v.meter.fraction)", "\(v.retry.isHidden)", v.hint.stringValue]
    }

    static func main() {
        _ = NSApplication.shared
        let suite = "earendel-setup-view-check-\(getpid())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

        // Default and persistence.
        var view = SetupView(rendering: false, defaults: defaults)
        expect(view.skyChoice.selectedSegment == 0 && view.backdrop.sky == .nebulosa, "Nebulosa by default")
        view.skyChoice.selectedSegment = 1
        _ = view.skyChoice.sendAction(view.skyChoice.action, to: view.skyChoice.target)
        expect(view.backdrop.sky == .polvere, "the switch changes the sky")
        view = SetupView(rendering: false, defaults: defaults)
        expect(view.skyChoice.selectedSegment == 1 && view.backdrop.sky == .polvere, "the choice is remembered")
        expect(!view.backdrop.motion.renderer && view.motionStatus.stringValue.hasPrefix("Sfondo statico di riserva"),
               "without a renderer the sky is static and says so")
        let fallbackLines = view.descendants.compactMap { $0 as? NSTextField }
            .filter { !$0.isHiddenOrHasHiddenAncestor && $0.stringValue.contains("Sfondo statico di riserva") }
        expect(fallbackLines.count == 1, "the fallback is said once: \(fallbackLines.map(\.stringValue))")

        // Motion logic on a screen whose sky could move (renderer present, never drawn here).
        view.backdrop.simulateRenderer(true)
        expect(view.motionStatus.stringValue == "Sfondo animato" && view.pause.isEnabled, "animated")
        view.pause.performClick(nil)
        expect(view.backdrop.motion.paused && view.pause.title == "Riprendi sfondo"
               && view.motionStatus.stringValue == "Sfondo in pausa", "pause")
        view.skyChoice.selectedSegment = 0
        _ = view.skyChoice.sendAction(view.skyChoice.action, to: view.skyChoice.target)
        expect(view.backdrop.motion.paused && view.backdrop.sky == .nebulosa, "switching keeps the pause")
        view.pause.performClick(nil)
        expect(!view.backdrop.motion.paused && view.pause.title == "Pausa sfondo", "resume")
        view.reduce.performClick(nil)
        expect(view.backdrop.motion.reduced && !view.pause.isEnabled
               && view.motionStatus.stringValue == "Movimento ridotto · composizione statica", "reduced motion")
        view.skyChoice.selectedSegment = 1
        _ = view.skyChoice.sendAction(view.skyChoice.action, to: view.skyChoice.target)
        expect(view.backdrop.lastFade == 0, "reduced motion switches at once")
        view.reduce.performClick(nil)
        view.skyChoice.selectedSegment = 0
        _ = view.skyChoice.sendAction(view.skyChoice.action, to: view.skyChoice.target)
        expect(view.backdrop.lastFade == 0.9, "otherwise a 0.9 s crossfade")

        // The background never changes the download, its progress or an error.
        let progress = SetupView(rendering: false, defaults: defaults)
        progress.backdrop.simulateRenderer(true)
        progress.receive(line(#"{"stage": "ollama", "phase": "active", "message": "Preparo il motore dei modelli."}"#))
        progress.receive("EARENDEL_MODEL " + #"{"stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "detail": "Arc Light: 3200 / 6550 MB", "percent": 48.9, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 3200000000, "total_bytes": 6550000000}"#)
        let downloading = shown(progress)
        expect(downloading[0] == "PREPARAZIONE · 3 DI 5" && downloading[2] == "Arc Light · 3.200 di 6.550 MB"
               && downloading[3] == "48%", "download shown: \(downloading)")
        func toggleEverything(_ v: SetupView) {
            for segment in [1, 0, 1] {
                v.skyChoice.selectedSegment = segment
                _ = v.skyChoice.sendAction(v.skyChoice.action, to: v.skyChoice.target)
            }
            v.pause.performClick(nil); v.reduce.performClick(nil); v.reduce.performClick(nil); v.pause.performClick(nil)
        }
        toggleEverything(progress)
        expect(shown(progress) == downloading, "the switch left the download alone: \(shown(progress))")
        progress.receive(line(#"{"stage": "models", "phase": "error", "message": "Preparazione dei modelli interrotta.", "detail": "Download di Arc Light non riuscito. Premi Riprova.", "percent": null}"#))
        let failure = shown(progress)
        expect(failure[1] == "Preparazione interrotta." && failure[2] == "Download di Arc Light non riuscito. Premi Riprova."
               && failure[6] == "false", "error with Riprova: \(failure)")
        toggleEverything(progress)
        expect(shown(progress) == failure, "the switch left the error alone")
        var retried = false
        progress.onRetry = { retried = true }
        progress.retry.performClick(nil)
        expect(retried, "Riprova calls the window")

        // Keyboard and VoiceOver.
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760), styleMask: [.titled], backing: .buffered, defer: true)
        window.contentView = progress
        window.recalculateKeyViewLoop()
        var chain: [NSView] = []
        var next = window.contentView?.nextValidKeyView ?? progress.nextKeyView
        while let current = next, !chain.contains(where: { $0 === current }), chain.count < 1000 {
            chain.append(current); next = current.nextKeyView
        }
        for control in [progress.retry, progress.skyChoice, progress.pause, progress.reduce] as [NSView] {
            expect(chain.contains { $0 === control }, "\(type(of: control)) is in the keyboard loop")
        }
        expect(progress.retry.keyEquivalent == "\r", "Return presses Riprova")
        expect(progress.skyChoice.accessibilityLabel() == "Sfondo", "the switch is named Sfondo")
        expect(progress.pause.accessibilityLabel() == "Pausa sfondo", "the pause button says what it does")
        expect(progress.reduce.title == "Movimento ridotto", "the reduced-motion box is labelled")
        let list = progress.descendants.first { $0.accessibilityRole() == .list }
        expect(list?.accessibilityLabel() == "Fasi di preparazione", "the steps are a named list")
        let labels = progress.descendants.compactMap { $0.accessibilityLabel() }.filter { $0.hasPrefix("Passo ") }
        expect(labels == ["Passo 1 di 5, Questo Mac: fatto", "Passo 2 di 5, Motore AI: fatto", "Passo 3 di 5, Modelli: interrotto",
                          "Passo 4 di 5, La tua chat: da fare", "Passo 5 di 5, Ricerca web: da fare"], "step labels: \(labels)")
        let fresh = SetupView(rendering: false, defaults: defaults)
        fresh.receive("EARENDEL_MODEL " + #"{"stage": "models", "phase": "downloading", "message": "Scarico Arc Light…", "detail": "", "percent": 48.9, "model": "qwen3.5:9b", "label": "Arc Light", "done_bytes": 3200000000, "total_bytes": 6550000000}"#)
        expect(fresh.meter.accessibilityRole() == .progressIndicator && fresh.meter.accessibilityLabel() == "Download di Arc Light"
               && fresh.meter.accessibilityValue() as? String == "48 per cento", "the meter speaks its value")
        expect(progress.backdrop.isAccessibilityElement() == false, "the sky is decoration, not read aloud")

        // The bottom bar's own controls: the snapshot's palette, icons, keyboard and VoiceOver.
        let picker = fresh.skyChoice
        picker.selectedSegment = 0
        expect(picker.accessibilityRole() == .radioGroup && picker.segments.map { $0.accessibilityRole() } == [.radioButton, .radioButton]
               && picker.segments.map { $0.accessibilityLabel() ?? "" } == ["Nebulosa", "Polvere stellare"], "the picker is a radio group")
        expect(picker.segments.map { $0.accessibilityValue() as? Int } == [1, 0], "Nebulosa reads as selected")
        let icons = picker.segments.map { segment in segment.descendants.compactMap { ($0 as? NSImageView)?.image }.count }
        expect(icons == [1, 1], "an icon per sky")
        let skyWindow = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760), styleMask: [.titled], backing: .buffered, defer: true)
        skyWindow.contentView = fresh
        var chosen = 0
        let counter = SkyActionCounter { chosen += 1 }
        picker.target = counter; picker.action = #selector(SkyActionCounter.fire)
        picker.keyDown(with: NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: 0,
                                              context: nil, characters: "\u{F703}", charactersIgnoringModifiers: "\u{F703}",
                                              isARepeat: false, keyCode: 124)!)
        expect(picker.selectedSegment == 1 && chosen == 1 && picker.segments.map { $0.accessibilityValue() as? Int } == [0, 1],
               "the right arrow chooses Polvere stellare")
        expect(picker.segments[0].accessibilityPerformPress() && picker.selectedSegment == 0 && chosen == 2, "VoiceOver press chooses")
        picker.animatesSelection = false
        picker.selectedSegment = 1
        fresh.layoutSubtreeIfNeeded()
        let selected = picker.convert(picker.segments[1].frame, from: picker.segments[1].superview)
        expect(picker.highlightFrame == selected && selected.width > 0, "the selection sits on the chosen sky: \(picker.highlightFrame) vs \(selected)")
        picker.selectedSegment = 0
        expect(picker.acceptsFirstResponder && picker.canBecomeKeyView, "the picker takes keyboard focus")
        expect(fresh.pause.imagePosition == .imageOnly && fresh.pause.toolTip == "Pausa sfondo" && fresh.pause.image != nil,
               "pause is an icon with a tooltip: \(fresh.pause.imagePosition.rawValue) \(fresh.pause.toolTip ?? "nil") \(fresh.pause.image != nil)")
        expect(fresh.reduce.image != nil && fresh.reduce.imagePosition == .imageLeading, "reduced motion is a toggle with an icon")
        withExtendedLifetime(counter) {}
        let caption = fresh.bottomBar.descendants.compactMap { $0 as? NSStackView }.first {
            $0.arrangedSubviews.count == 2 && $0.arrangedSubviews[0] is NSImageView
                && ($0.arrangedSubviews[1] as? NSTextField)?.stringValue.hasPrefix("Diagnostica locale") == true
        }
        expect(caption != nil, "the diagnostics caption has its lock")
        // Dettagli tecnici: AA (4.5:1) on the darkest and the lightest part of the sky behind it.
        func luminance(_ c: NSColor) -> CGFloat {
            let c = c.usingColorSpace(.sRGB)!
            func f(_ v: CGFloat) -> CGFloat { v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
            return 0.2126 * f(c.redComponent) + 0.7152 * f(c.greenComponent) + 0.0722 * f(c.blueComponent)
        }
        let details = fresh.descendants.compactMap { $0 as? NSButton }.first { $0.title == "Dettagli tecnici" }!
        let ink = details.attributedTitle.attribute(.foregroundColor, at: 0, effectiveRange: nil) as! NSColor
        for sky in [NSColor(srgbRed: 0x0a / 255.0, green: 0x14 / 255.0, blue: 0x24 / 255.0, alpha: 1),
                    NSColor(srgbRed: 0x25 / 255.0, green: 0x37 / 255.0, blue: 0x4b / 255.0, alpha: 1)] {
            expect((luminance(ink) + 0.05) / (luminance(sky) + 0.05) >= 4.5, "Dettagli tecnici is AA")
        }
        expect(!details.isBordered, "Dettagli tecnici is plain text, not a greyed bezel")

        // The shader compiles with the system's Metal compiler (no drawing).
        if let device = MTLCreateSystemDefaultDevice() {
            do {
                let library = try device.makeLibrary(source: SetupBackdrop.shader, options: nil)
                expect(library.makeFunction(name: "sky_vertex") != nil && library.makeFunction(name: "sky_fragment") != nil, "shader functions")
            } catch { expect(false, "shader: \(error)") }
        }
        print("PASS")
    }
}

extension NSView {
    var descendants: [NSView] { subviews + subviews.flatMap(\.descendants) }
}

final class SkyActionCounter: NSObject {
    let onFire: () -> Void
    init(_ onFire: @escaping () -> Void) { self.onFire = onFire }
    @objc func fire() { onFire() }
}
