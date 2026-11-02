import Cocoa
import WebKit

/// Impostazioni › Aspetto without the app (tests/test_appearance.py compiles and runs it): every
/// accent is AA in both themes, the choices are saved and travel with Esporta/Importa, the native
/// look follows them, the page's controls save and apply at once, and the chat's CSS does what it
/// says in a real WKWebView on a page with Open WebUI's classes and chat.css (EARENDEL_CHAT_CSS).
/// Set EARENDEL_APPEARANCE_RENDER to a directory to also get PNGs of the page, light and dark.
@main
enum AppearanceCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func wait(_ seconds: Double = 10, until done: () -> Bool) {
        let end = Date().addingTimeInterval(seconds)
        while !done() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    }

    static func main() {
        _ = NSApplication.shared
        let defaults = UserDefaults(suiteName: "earendel-appearance-\(UUID().uuidString)")!

        // Contrast: every accent on every surface of its theme, and the text on its fill.
        for accent in AccentChoice.allCases {
            for surface in lightSurfaces { expect(contrastRatio(accent.light, surface) >= 4.5, "\(accent) light on \(String(surface, radix: 16)): \(contrastRatio(accent.light, surface))") }
            for surface in darkSurfaces { expect(contrastRatio(accent.dark, surface) >= 4.5, "\(accent) dark on \(String(surface, radix: 16)): \(contrastRatio(accent.dark, surface))") }
            expect(contrastRatio(accent.fillLight, AccentChoice.onFillLight) >= 4.5, "\(accent) light fill text")
            expect(contrastRatio(accent.fillDark, AccentChoice.onFillDark) >= 4.5, "\(accent) dark fill text")
        }
        // Every theme, light and dark: text, quiet text and accent AA on every surface; the fill's text
        // AA; every chosen accent, resolved on every theme, AA too (or the theme's own takes its place).
        for theme in ThemeChoice.allCases {
            expect(!theme.license.isEmpty && !theme.line.isEmpty, "\(theme): a line and its licence")
            for dark in [false, true] {
                let c = theme.colors(dark: dark)
                for (name, fore) in [("text", c.text), ("muted", c.muted), ("accent", c.accent)] {
                    for surface in [c.page, c.side, c.panel, c.card] {
                        expect(contrastRatio(fore, surface) >= 4.5, "\(theme) \(dark ? "dark" : "light") \(name) on \(String(surface, radix: 16)): \(contrastRatio(fore, surface))")
                    }
                }
                for accent in AccentChoice.allCases {
                    let r = EarendelLook.resolve(theme: theme, accent: accent, dark: dark)
                    for surface in [c.page, c.side, c.panel, c.card] where theme != .earendel {
                        expect(contrastRatio(r.accent, surface) >= 4.5, "\(theme) + \(accent) \(dark): accent on \(String(surface, radix: 16))")
                    }
                    expect(contrastRatio(r.fill, r.onFill) >= 4.5, "\(theme) + \(accent) \(dark): text on the fill \(contrastRatio(r.fill, r.onFill))")
                }
                // Open WebUI's grey scale for the theme runs from the page to the text, in order.
                if theme != .earendel {
                    let ramp = AppearanceSettings.ramp(c, dark: dark)
                    expect(ramp.count == 13 && Set(ramp.map(\.0)).count == 13, "\(theme): the whole grey scale")
                }
            }
        }
        expect(EarendelLook.resolve(theme: .earendel, accent: .earendel, dark: false) == (0x1f5f7a, 0x081321, 0xf2f5f7), "Earendel's look as before")
        expect(abs(contrastRatio(0x000000, 0xffffff) - 21) < 0.01 && abs(contrastRatio(0x777777, 0x777777) - 1) < 0.01, "the contrast formula")
        expect(AccentChoice.earendel.light == 0x1f5f7a && AccentChoice.earendel.dark == 0xc7e6f3 && AccentChoice.earendel.fillLight == 0x081321,
               "Earendel's accent is the logo's")

        // Fonts: every choice is on this Mac (no silent fallback to the system font).
        for font in InterfaceFont.allCases {
            let made = font.font(13, .regular)
            switch font {
            case .system: expect(made == NSFont.systemFont(ofSize: 13), "system font")
            case .rounded, .serif: expect(made.fontName != NSFont.systemFont(ofSize: 13).fontName, "\(font): \(made.fontName)")
            case .avenir: expect(made.familyName == "Avenir Next", "Avenir Next: \(made.familyName ?? "")")
            case .charter: expect(made.familyName == "Charter", "Charter: \(made.familyName ?? "")")
            }
            expect(font.font(13, .semibold).pointSize == 13, "\(font) keeps its size")
        }
        for code in CodeFont.allCases {
            let made = code.font(13)
            expect(made.isFixedPitch || made.fontDescriptor.symbolicTraits.contains(.monoSpace), "\(code) is monospaced: \(made.fontName)")
            if code != .sfMono { expect(made.fontName != NSFont.monospacedSystemFont(ofSize: 13, weight: .regular).fontName, "\(code) is installed") }
        }

        // Saved: the defaults are the look Earendel had; every choice round-trips; junk falls back.
        let first = AppearanceSettings(defaults)
        expect(first == AppearanceSettings() && first.theme == .dark && first.interfaceScale == 100 && first.chatText == 100 && first.chatWidth == .medium, "first look")
        var chosen = AppearanceSettings()
        chosen.theme = .light; chosen.accent = .sage; chosen.font = .serif; chosen.interfaceScale = 125; chosen.chatText = 150; chosen.codeFont = .menlo
        chosen.codeSize = 16; chosen.lineSpacing = .airy; chosen.density = .compact; chosen.chatWidth = .narrow
        chosen.reasoningOpen = true; chosen.reduceMotion = true
        chosen.save(defaults)
        expect(AppearanceSettings(defaults) == chosen, "round trip")
        expect(defaults.string(forKey: WorkspacePrefs.appearanceKey) == "light" && WorkspacePrefs(defaults: defaults).appearance == .light,
               "the theme shares the View › Aspetto menu's key")
        defaults.set("violet", forKey: AppearanceSettings.accentKey)
        defaults.set(99, forKey: AppearanceSettings.codeSizeKey)
        expect(AppearanceSettings(defaults).accent == .earendel && AppearanceSettings(defaults).codeSize == 14, "unknown values fall back")
        chosen.save(defaults)

        // Esporta / Importa / Ripristina carry the section's keys.
        for (key, kind) in AppearanceSettings.archiveKeys {
            expect(SettingsArchive.keys[key].map { "\($0)" } == "\(kind)", "archive lists \(key)")
        }
        expect(SettingsArchive.keys[WorkspacePrefs.appearanceKey] != nil, "archive lists the theme")
        let engine = DeveloperEngineSetting(url: FileManager.default.temporaryDirectory.appendingPathComponent("appearance-\(UUID().uuidString).json"))
        let file = SettingsArchive.export(defaults, engine: engine)
        let other = UserDefaults(suiteName: "earendel-appearance-\(UUID().uuidString)")!
        expect(SettingsArchive.apply(file, to: other, engine: engine) != .refused(""), "import")
        expect(AppearanceSettings(other) == chosen, "import brings every choice: \(AppearanceSettings(other))")
        SettingsArchive.reset(other, engine: engine)
        expect(AppearanceSettings(other) == AppearanceSettings(), "reset brings the first look back")

        // The native look: accent resolved per appearance, font scaled, density, reduced motion.
        chosen.activate()
        func resolved(_ color: NSColor, _ name: NSAppearance.Name) -> Int {
            var value = 0
            NSAppearance(named: name)!.performAsCurrentDrawingAppearance {
                let c = color.usingColorSpace(.sRGB)!
                value = (Int((c.redComponent * 255).rounded()) << 16) | (Int((c.greenComponent * 255).rounded()) << 8) | Int((c.blueComponent * 255).rounded())
            }
            return value
        }
        expect(resolved(EarendelPalette.accent, .aqua) == AccentChoice.sage.light && resolved(EarendelPalette.accent, .darkAqua) == AccentChoice.sage.dark,
               "native accent follows the choice")
        expect(resolved(EarendelPalette.fill, .aqua) == AccentChoice.sage.light, "native fill follows the choice")
        expect(EarendelLook.font(14, .regular).pointSize == 18 && EarendelLook.rowPadding == 4 && EarendelLook.reducesMotion,
               "native type, density, motion")
        // The sessions sidebar and the native pages follow a theme; Earendel's keeps the system's text.
        var nordLook = AppearanceSettings()
        nordLook.palette = .nord
        nordLook.activate()
        let nordDark = ThemeChoice.nord.colors(dark: true)
        expect(resolved(SidebarPalette.text, .darkAqua) == nordDark.text && resolved(SidebarPalette.background, .darkAqua) == nordDark.side
               && resolved(SidebarPalette.secondary, .darkAqua) == nordDark.muted && resolved(CapabilitiesPalette.page, .darkAqua) == nordDark.panel
               && resolved(EarendelPalette.page, .darkAqua) == nordDark.page, "sidebar and pages in Nord")
        AppearanceSettings().activate()
        expect(resolved(SidebarPalette.text, .aqua) == resolved(NSColor.labelColor, .aqua), "Earendel's sidebar keeps the system's text")
        AppearanceSettings().activate()
        expect(resolved(EarendelPalette.accent, .aqua) == 0x1f5f7a && EarendelLook.font(14, .regular) == NSFont.systemFont(ofSize: 14) && EarendelLook.rowPadding == 8,
               "the first look again")

        // The CSS: only what was chosen; motion follows the Mac too.
        let plain = AppearanceSettings().chatCSS(systemReduceMotion: false)
        expect(!plain.contains("animation-duration") && !plain.contains(".message-listitem"), "no motion or density rules by default")
        expect(AppearanceSettings().chatCSS(systemReduceMotion: true).contains("animation-duration"), "the Mac's Reduce motion reaches the chat")
        expect(!plain.contains("#messages-container") && plain.contains("--earendel-chat-width:58rem"), "chat text and width untouched by default")
        expect(AppearanceSettings.steppedScale(100, up: true) == 110 && AppearanceSettings.steppedScale(100, up: false) == 90
               && AppearanceSettings.steppedScale(175, up: true) == nil && AppearanceSettings.steppedScale(90, up: false) == nil
               && AppearanceSettings.steppedScale(130, up: false) == 125, "⌘+ / ⌘− steps")

        checkInWebView(chosen)
        checkSettingsPage()
        print("PASS")
    }

    /// The style in a real web view: a page with Open WebUI's classes and chat.css, then the script.
    static func checkInWebView(_ chosen: AppearanceSettings) {
        let chatCSS = ProcessInfo.processInfo.environment["EARENDEL_CHAT_CSS"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) } ?? ""
        expect(chatCSS.contains("--earendel-accent"), "chat.css given (EARENDEL_CHAT_CSS)")
        let html = """
        <html><head><style>\(chatCSS)</style></head><body>
        <p id="outside">Fuori</p><div id="messages-container">
        <div id="col" class="max-w-[58rem] mx-auto"><div class="markdown-prose"><p id="p">Testo</p>
        <a id="a" href="#">link</a><pre id="pre"><code id="code">x = 1</code></pre></div>
        <button id="btn" class="bg-blue-500">Invia</button><div id="anim" style="transition: opacity 2s">.</div><div id="earendel-stack"><span id="stackAccent" style="color:var(--accent)">a</span></div></div></div>
        </body></html>
        """
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800), styleMask: [.borderless], backing: .buffered, defer: false)
        let web = WKWebView(frame: window.contentView!.bounds)
        window.contentView!.addSubview(web)
        window.appearance = NSAppearance(named: .aqua)
        var loaded = false
        final class Done: NSObject, WKNavigationDelegate { var on: () -> Void = {}; func webView(_ w: WKWebView, didFinish n: WKNavigation!) { on() } }
        let done = Done()
        done.on = { loaded = true }
        web.navigationDelegate = done
        web.loadHTMLString(html, baseURL: nil)
        wait { loaded }
        expect(loaded, "test page loads")

        func run(_ script: String) -> String {
            var answer: String?
            web.evaluateJavaScript(script) { value, error in answer = value.map { "\($0)" } ?? "error: \(String(describing: error))" }
            wait { answer != nil }
            return answer ?? "timeout"
        }
        func style(_ id: String, _ property: String) -> String { run("getComputedStyle(document.getElementById('\(id)')).getPropertyValue('\(property)')") }

        // Before: chat.css alone (17 px, petrol accent).
        expect(style("p", "font-size") == "17px", "chat.css's size before: \(style("p", "font-size"))")
        let first = run(chosen.pageScript(systemReduceMotion: false, syncReasoning: false) + ";'ok'")
        expect(first == "ok", "the script runs: \(first)")
        expect(style("p", "font-size") == "25.5px", "chat text 150 %: \(style("p", "font-size"))")
        expect(style("outside", "font-size") == "17px", "the chat text leaves the rest of the page: \(style("outside", "font-size"))")
        expect(style("p", "font-family").contains("ui-serif"), "interface font: \(style("p", "font-family"))")
        expect(style("p", "line-height") == "51px", "line height: \(style("p", "line-height"))")
        expect(style("code", "font-family").hasPrefix("Menlo"), "code font: \(style("code", "font-family"))")
        expect(style("code", "font-size") == "\(chosen.codeSize)px", "code size: \(style("code", "font-size"))")
        expect(style("col", "max-width") == "\(44 * 17)px", "message width: \(style("col", "max-width"))")
        expect(style("a", "color") == "rgb(46, 102, 80)", "accent in light: \(style("a", "color"))")
        expect(style("btn", "background-color") == "rgb(46, 102, 80)", "fill in light: \(style("btn", "background-color"))")
        expect(style("stackAccent", "color") == "rgb(46, 102, 80)", "loader.js's step stack takes the accent: \(style("stackAccent", "color"))")
        expect(style("anim", "transition-duration") == "0s", "reduced motion: \(style("anim", "transition-duration"))")
        expect(run("document.querySelectorAll('#earendel-appearance').length") == "1", "one style element")

        // The window turns dark: the page follows without a reload, with the dark accent.
        _ = run("window.__marker = 1; 'ok'")
        window.appearance = NSAppearance(named: .darkAqua)
        wait(5) { run("document.documentElement.classList.contains('dark')") == "1" }
        expect(run("document.documentElement.classList.contains('dark')") == "1", "dark class follows the window")
        expect(style("a", "color") == "rgb(191, 227, 207)", "accent in dark: \(style("a", "color"))")
        expect(style("btn", "color") == "rgb(8, 19, 33)", "text on the dark fill: \(style("btn", "color"))")
        expect(run("window.__marker") == "1", "no reload")

        // A theme from the gallery: the page and Open WebUI's grey scale take its colours, in dark too.
        var nord = AppearanceSettings()
        nord.palette = .nord
        _ = run(nord.pageScript(systemReduceMotion: false, syncReasoning: false) + ";'ok'")
        expect(run("getComputedStyle(document.body).backgroundColor") == "rgb(46, 52, 64)", "Nord's dark page: \(run("getComputedStyle(document.body).backgroundColor"))")
        expect(run("getComputedStyle(document.documentElement).getPropertyValue('--color-gray-900').trim()") == "#2e3440", "Open WebUI's dark page step")
        expect(style("a", "color") == "rgb(146, 197, 212)", "Nord's accent, made AA: \(style("a", "color"))")

        // A second change replaces the style; the default look gives chat.css's values back.
        _ = run(AppearanceSettings().pageScript(systemReduceMotion: false, syncReasoning: false) + ";'ok'")
        expect(run("document.querySelectorAll('#earendel-appearance').length") == "1", "still one style element")
        expect(style("a", "color") == "rgb(199, 230, 243)" && style("p", "font-size") == "17px" && style("col", "max-width") == "\(58 * 17)px",
               "default look: \(style("a", "color")) \(style("p", "font-size")) \(style("col", "max-width"))")
        expect(style("anim", "transition-duration") == "2s", "motion back")
        window.appearance = NSAppearance(named: .aqua)
        wait(5) { run("document.documentElement.classList.contains('dark')") == "0" }
        expect(style("a", "color") == "rgb(31, 95, 122)", "Earendel's light accent: \(style("a", "color"))")

        checkToolsAndDiffs(web, run: run, style: style)

        // Reasoning: the script asks Open WebUI's own settings route only when told to.
        let sync = chosen.pageScript(systemReduceMotion: false, syncReasoning: true)
        expect(sync.contains("/api/v1/users/user/settings/update") && sync.contains("expandDetails") && sync.contains("})(true)"), "reasoning sync")
        expect(!chosen.pageScript(systemReduceMotion: false, syncReasoning: false).contains("expandDetails"), "no sync on a plain change")
        _ = done
    }

    /// loader.js's "Diff cards" and "Tool calls" (EARENDEL_LOADER_JS) on a page made of Open WebUI
    /// 0.11.4's own templates for a tool call (its bordered box with input rows and .tool-call-body)
    /// and a ```diff code block: the app's attributes decide what shows, live, without a reload.
    static func checkToolsAndDiffs(_ web: WKWebView, run: (String) -> String, style: (String, String) -> String) {
        let loader = ProcessInfo.processInfo.environment["EARENDEL_LOADER_JS"].flatMap { try? String(contentsOfFile: $0, encoding: .utf8) } ?? ""
        guard let start = loader.range(of: "// Diff cards") else { return expect(false, "loader.js given (EARENDEL_LOADER_JS)") }
        let fixture = """
        <div class="w-full min-w-0" id="toolLine"><div role="button" tabindex="0"><span>Ha usato cerca_sessioni</span></div></div>
        <div><div id="toolBox" class="border border-gray-50 dark:border-gray-850/30 rounded-2xl my-1.5 p-2.5 space-y-2">
        <div><div class="text-[0.625rem] uppercase tracking-wider">Input</div> <div class="px-1 space-y-0.5"><div class="flex gap-2 text-xs py-0.5"><span class="font-normal shrink-0">query</span> <span class="break-all">uart</span></div></div></div>
        <div><div class="text-[0.625rem] uppercase tracking-wider">Output</div> <div class="tool-call-body w-full max-w-none!"><pre class="text-xs">{"sessions": 2}</pre></div></div>
        </div></div>
        <div class="language-diff" id="diffWrap"><div id="diffBlock"><button class="copy-code-button">Copia</button><pre><code class="language-diff">--- a/src/uart.rs
        +++ b/src/uart.rs
        @@ -1,2 +1,2 @@
         fn main() {
        -    old();
        +    new();
        </code></pre></div></div>
        """
        let json = (try? JSONSerialization.data(withJSONObject: [fixture, String(loader[start.lowerBound...])])).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        let put = run("""
        (function(){ var parts = \(json); var box = document.createElement('div'); box.id = 'fixture';
          box.innerHTML = parts[0].replace(/\\n {8}/g, '\\n'); document.body.appendChild(box);
          (0, eval)(parts[1]); window.__earendelDiff.scan(); window.__earendelTools.mark(); return 'ok'; })()
        """)
        expect(put == "ok", "fixture and loader.js: \(put)")
        func page(_ tools: ToolView, _ diffs: DiffView) {
            var look = AppearanceSettings()
            look.toolView = tools
            look.diffView = diffs
            _ = run(look.pageScript(systemReduceMotion: false, syncReasoning: false) + ";'ok'")
        }
        let card = "document.querySelector('.earendel-diff')"
        page(.technical, .open)
        expect(run("document.getElementById('toolBox').classList.contains('earendel-tool-detail')") == "1", "the tool box is found in Open WebUI's template")
        expect(style("toolBox", "display") == "block", "Tecnica shows input and output")
        expect(run("\(card).dataset.open + ' ' + !!\(card).querySelector('.lines') + ' ' + getComputedStyle(\(card)).display") == "true true block",
               "diff card open: \(run("\(card).dataset.open"))")
        expect(style("diffBlock", "display") == "none", "Open WebUI's diff block stays hidden under the card")

        page(.product, .closed)
        expect(style("toolBox", "display") == "none" && style("toolLine", "display") == "block", "Prodotto hides the box and keeps the line")
        expect(run("\(card).dataset.open + ' ' + !!\(card).querySelector('.lines') + ' ' + \(card).querySelector('.name').textContent") == "false false uart.rs",
               "Chiusi: the card shows only its name: \(run("\(card).dataset.open"))")
        // The person opens it; the setting does not close it again.
        _ = run("\(card).querySelector('.head').click(); 'ok'")
        page(.product, .closed)
        expect(run("\(card).dataset.open") == "true", "a card the person opened stays open")
        page(.technical, .hidden)
        expect(style("toolBox", "display") == "block" && run("getComputedStyle(\(card)).display") == "none", "Nascosti hides the cards, Tecnica shows the box again")
        page(.technical, .open)
        expect(run("getComputedStyle(\(card)).display") == "block", "cards back")
    }

    /// The page in Impostazioni: every indexed row is on it, the controls save and apply at once.
    static func checkSettingsPage() {
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent("appearance-check-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: temp) }
        let defaults = UserDefaults(suiteName: "earendel-appearance-page-\(UUID().uuidString)")!
        let settings = SettingsWindowController(prefs: AvatarPrefs(defaults: defaults, folder: temp), defaults: defaults)
        settings.anchorFrame = { nil }
        settings.screenFrame = { nil }
        var applied: [(AppearanceSettings, Bool)] = []
        settings.applyAppearance = { applied.append(($0, $1)) }
        settings.show(.appearance)
        expect(settings.current == .appearance && SettingsSection.allCases[1] == .appearance, "Aspetto after Generale")
        expect(NSImage(systemSymbolName: SettingsSection.appearance.symbol, accessibilityDescription: nil) != nil, "Aspetto's symbol")
        let ids = settingsIndex.filter { $0.section == .appearance }.map(\.id)
        expect(ids.count == 17, "indexed rows: \(ids)")
        for id in ids where !["appearancePreview", "palette"].contains(id) { expect(settings.row(id)?.control != nil, "row \(id) with its control") }
        expect(settings.row("palette")?.subviews.contains(settings.gallery) == true, "the theme gallery in its row")
        expect(settings.row("appearancePreview")?.subviews.contains(settings.appearancePreview) == true, "the preview on top")
        for (query, id) in [("interlinea", "lineSpacing"), ("chiaro scuro", "theme"), ("solarized", "palette"), ("monospaziato", "codeFont"), ("animazioni", "reduceMotion"),
                            ("ragionamento", "reasoningOpen"), ("zoom", "interfaceScale"), ("strumenti", "toolView"), ("diff", "diffView"), ("testo messaggi", "chatText"), ("larghezza", "chatWidth"), ("densità", "density"), ("colore", "accent")] {
            expect(searchSettings(query).first?.id == id, "search \(query): \(searchSettings(query).map(\.id))")
        }
        expect(settings.theme.selectedSegment == 2 && settings.gallery.selected == .earendel && settings.interfaceScale.indexOfSelectedItem == 1 && settings.chatText.indexOfSelectedItem == 1, "the page shows the first look")

        // The number field: bounds kept, − and + step, the action once per change.
        final class Sink: NSObject { var count = 0; @objc func changed(_ sender: Any?) { count += 1 } }
        let sink = Sink()
        let number = SettingsControl.number(3, min: 1, max: 4, unit: "sotto-agenti", sink, #selector(Sink.changed(_:)))
        number.plus.performClick(nil)
        number.plus.performClick(nil)
        expect(number.intValue == 4 && sink.count == 1 && !number.plus.isEnabled && number.field.stringValue == "4", "+ stops at the maximum")
        number.field.stringValue = "0"
        number.controlTextDidEndEditing(Notification(name: NSControl.textDidEndEditingNotification, object: number.field))
        expect(number.intValue == 1 && sink.count == 2 && number.field.stringValue == "1" && !number.minus.isEnabled, "a typed 0 becomes the minimum")

        // Chiaro above the gallery, then a card: each saved and applied.
        settings.window?.layoutIfNeeded()
        settings.theme.pick(1)
        expect(AppearanceSettings(defaults).theme == .light && applied.last?.0.theme == .light, "Chiaro picked")
        expect(ThemeChoice.allCases.count >= 10 && settings.gallery.card(0).width > 100 && settings.gallery.bounds.height == ThemeGallery.height,
               "the gallery: \(ThemeChoice.allCases.count) cards in \(settings.gallery.bounds)")
        // Founder decision 2026-11-02: each card is a button of its own for VoiceOver (name, line,
        // chosen or not), and pressing it picks that theme.
        let cards = (settings.gallery.accessibilityChildren() ?? []).compactMap { $0 as? NSAccessibilityElement }
        expect(cards.count == ThemeChoice.allCases.count && cards.allSatisfy { $0.accessibilityRole() == .radioButton }
               && cards.map { $0.accessibilityLabel() ?? "" } == ThemeChoice.allCases.map(\.title), "one button per theme card: \(cards.count)")
        let nordCard = cards[ThemeChoice.allCases.firstIndex(of: .nord)!]
        expect(nordCard.accessibilityPerformPress() && settings.gallery.selected == .nord && (nordCard.accessibilityValue() as? Int) == 1,
               "pressing a card picks its theme")
        settings.gallery.pick(0)
        settings.gallery.pick(ThemeChoice.allCases.firstIndex(of: .nord)!)
        expect(AppearanceSettings(defaults).palette == .nord && applied.last?.0.palette == .nord && settings.accent.item(at: 0)?.title == "Del tema",
               "a card picks Nord; the first accent reads Del tema")
        settings.gallery.pick(0)
        applied.removeAll()
        settings.accent.selectItem(at: AccentChoice.allCases.firstIndex(of: .plum)!)
        settings.accent.sendAction(settings.accent.action, to: settings.accent.target)
        expect(AppearanceSettings(defaults).accent == .plum && applied.last?.0.accent == .plum && applied.last?.1 == false, "accent saved and applied")
        expect(settings.appearancePreview.settings.accent == .plum, "preview follows")
        settings.interfaceScale.selectItem(at: 3)
        settings.interfaceScale.sendAction(settings.interfaceScale.action, to: settings.interfaceScale.target)
        expect(AppearanceSettings(defaults).interfaceScale == 125 && applied.count == 2, "interface scale")
        settings.chatText.selectItem(at: 4)
        settings.chatText.sendAction(settings.chatText.action, to: settings.chatText.target)
        expect(AppearanceSettings(defaults).chatText == 150 && applied.count == 3, "chat text")
        // ⌘+ from the View menu elsewhere: the page shows the new scale.
        var stepped = AppearanceSettings(defaults)
        stepped.interfaceScale = 150
        stepped.save(defaults)
        NotificationCenter.default.post(name: EarendelLook.changed, object: nil)
        expect(settings.interfaceScale.titleOfSelectedItem == "150 %", "page follows ⌘+: \(settings.interfaceScale.titleOfSelectedItem ?? "")")
        settings.reasoningOpen.state = .on
        settings.reasoningOpen.sendAction(settings.reasoningOpen.action, to: settings.reasoningOpen.target)
        expect(AppearanceSettings(defaults).reasoningOpen && applied.last?.1 == true, "reasoning asks for the Open WebUI sync")

        settings.systemReduceMotion = { true }
        settings.load()
        expect(settings.reduceMotionRow.detailLabel.stringValue.contains("Riduci movimento"), "says the Mac already reduces motion")

        if let directory = ProcessInfo.processInfo.environment["EARENDEL_APPEARANCE_RENDER"], let window = settings.window {
            try? FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: true)
            let page = settings.pages[.appearance]?.first as? SettingsPageView
            for (name, look, row) in [("light", NSAppearance.Name.aqua, "theme"), ("dark", .darkAqua, "theme"), ("light-theme", .aqua, "theme2"), ("dark-theme", .darkAqua, "theme2"), ("dark-text", .darkAqua, "interfaceFont")] {
                window.appearance = NSAppearance(named: look)
                if let page, let target = settings.row(row == "theme2" ? "theme" : row) { page.reveal(row == "theme" ? page.stack : target) }
                window.contentView?.layoutSubtreeIfNeeded()
                if let view = window.contentView, let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
                    view.cacheDisplay(in: view.bounds, to: bitmap)
                    try? bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: directory).appendingPathComponent("aspetto-\(name).png"))
                }
            }
        }
    }
}
