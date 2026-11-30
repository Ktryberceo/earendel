import Cocoa

/// Checks of the Capacità page (CapabilitiesPage.swift) and its sidebar row
/// (tests/test_capabilities_page.py compiles and runs it). Laid out in a window that is never
/// shown. Arguments: a directory for capabilities-light.png and capabilities-dark.png, then
/// optionally a JSON file with a real `GET /earendel/capabilities` answer to render instead of
/// the sample.
@main
enum CapabilitiesCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func descendants(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap(descendants) }

    static func luminance(_ color: NSColor) -> Double {
        let c = color.usingColorSpace(.sRGB)!
        func channel(_ v: CGFloat) -> Double { let v = Double(v); return v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
        return 0.2126 * channel(c.redComponent) + 0.7152 * channel(c.greenComponent) + 0.0722 * channel(c.blueComponent)
    }

    static func contrast(_ a: NSColor, _ b: NSColor) -> Double {
        let (x, y) = (luminance(a), luminance(b))
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }

    static func over(_ top: NSColor, _ base: NSColor) -> NSColor {
        let t = top.usingColorSpace(.sRGB)!, b = base.usingColorSpace(.sRGB)!
        let a = t.alphaComponent
        return NSColor(srgbRed: t.redComponent * a + b.redComponent * (1 - a), green: t.greenComponent * a + b.greenComponent * (1 - a),
                       blue: t.blueComponent * a + b.blueComponent * (1 - a), alpha: 1)
    }

    static let sample = """
    {"groups": [
      {"title": "File e documenti", "tools": [
        {"id": "read_files", "title": "Leggere i file", "description": "Elenca e legge i file del progetto, un pezzo alla volta.", "where": "projects", "internet": false, "state": "active", "reason": null, "switch": false}]},
      {"title": "Codice e build", "tools": [
        {"id": "toolchain_go", "title": "Go", "description": "Toolchain per i progetti Go con una ricetta di build.", "where": "projects", "internet": false, "state": "unavailable", "reason": "toolchain Go non installata", "switch": false}]},
      {"title": "Web", "tools": [
        {"id": "web_search", "title": "Ricerca web", "description": "Cerca documentazione, versioni ed errori; ogni risposta cita le fonti.", "where": "both", "internet": true, "state": "active", "reason": null, "switch": false}]},
      {"title": "Visione e media", "tools": [
        {"id": "dictation", "title": "Dettatura", "description": "Trascrive la voce in testo sul Mac, senza rete.", "where": "chat", "internet": false, "state": "unavailable", "reason": "riconoscimento vocale in verifica", "switch": false}]},
      {"title": "Memoria e skill", "tools": [
        {"id": "skill_learning", "title": "Imparare dai lavori riusciti", "description": "Dopo un lavoro che il tuo messaggio successivo non corregge, scrive la bozza di una guida per i lavori simili.", "where": "projects", "internet": false, "state": "active", "reason": null, "switch": true}]},
      {"title": "Agenti", "tools": []}
    ], "models": [
      {"name": "Gemma 4 E4B", "quant": "Q8_0", "slot": "light", "slot_text": "Arc Light", "context": 32768, "loaded": false},
      {"name": "Inkling 2 Mini", "quant": "Q8_0", "slot": "heavy", "slot_text": "Arc Heavy", "context": 262144, "loaded": true},
      {"name": "Qwen3-vl 8B", "quant": "", "slot": "vision", "slot_text": "visione", "context": 262144, "loaded": false},
      {"name": "Qwen3-embedding 4B", "quant": "", "slot": "embedding", "slot_text": "embedding dei documenti", "context": null, "loaded": false}]}
    """

    static func main() {
        _ = NSApplication.shared
        let arguments = CommandLine.arguments
        let sampleValue = try! JSONSerialization.jsonObject(with: Data(sample.utf8)) as! [String: Any]
        let capabilities = Capabilities(sampleValue)!
        expect(capabilities.groups.count == 6 && capabilities.models?.count == 4, "payload parsed")
        expect(Capabilities(["groups": [], "models": NSNull()])?.models == nil, "models unknown without the engine")
        let heavy = capabilities.models![1]
        expect(heavy.contextText == "contesto 262.144 token", heavy.contextText)
        // Capacità, 2026-11-30: caller names (qwen3.6:35b-coding) as model names. The engine's name and
        // quantisation, the slot, the window and «in memoria» for the one loaded.
        expect(heavy.title == "Inkling 2 Mini · Q8_0" && capabilities.models![2].title == "Qwen3-vl 8B", heavy.title)
        expect(heavy.facts == "Arc Heavy · contesto 262.144 token · in memoria", heavy.facts)
        expect(capabilities.models![0].facts == "Arc Light · contesto 32.768 token", capabilities.models![0].facts)

        let page = CapabilitiesView()
        var flips: [(String, Bool)] = []
        page.onSwitch = { tool, on in flips.append((tool.id, on)) }
        var closed = 0
        page.onClose = { closed += 1 }
        let root = NSView()
        root.addSubview(page)
        NSLayoutConstraint.activate([
            page.topAnchor.constraint(equalTo: root.topAnchor), page.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            page.leadingAnchor.constraint(equalTo: root.leadingAnchor), page.trailingAnchor.constraint(equalTo: root.trailingAnchor),
        ])
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 1500),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        WindowChrome.apply(window)
        window.contentView = root
        page.show(capabilities)
        root.layoutSubtreeIfNeeded()

        let ambiguous = descendants(page).filter { $0.hasAmbiguousLayout && !NSStringFromClass(type(of: $0)).hasPrefix("_") }
        expect(ambiguous.isEmpty, "ambiguous layout: \(ambiguous.map { type(of: $0) })")
        expect(page.rows.count == 5, "one row per tool: \(page.rows.count)")
        let texts = descendants(page).compactMap { ($0 as? NSTextField)?.stringValue }
        for title in ["FILE E DOCUMENTI", "CODICE E BUILD", "WEB", "VISIONE E MEDIA", "MEMORIA E SKILL", "MODELLI INSTALLATI"] {
            expect(texts.contains(title), "section \(title)")
        }
        expect(!texts.contains("AGENTI"), "an empty group draws no header")
        expect(texts.contains("Motivo: toolchain Go non installata") && texts.contains("Motivo: riconoscimento vocale in verifica"), "reasons shown")
        expect(texts.contains("Chat e progetti") && texts.contains("Serve internet") && texts.contains("Senza internet") && texts.contains("Progetti"), "chips: \(texts)")
        expect(texts.contains("Inkling 2 Mini · Q8_0") && texts.contains("Arc Heavy · contesto 262.144 token · in memoria")
               && texts.contains("embedding dei documenti · contesto non applicabile"), "models with slot, context and memory: \(texts)")
        expect(!texts.contains { $0.contains("qwen3") }, "no caller name on the page")
        // Icons are decoration: the text beside them says it all. VoiceOver read the symbols'
        // names («sposta», «commento a sinistra», «Wi-Fi non attivo»; final27). The image view is
        // ignored but its cell is what VoiceOver reads, so ask for the unignored elements.
        let spoken = descendants(page).compactMap { $0 as? NSImageView }.filter { !NSAccessibility.unignoredChildren(from: [$0]).isEmpty }
        expect(spoken.isEmpty, "decorative icons hidden from VoiceOver: \(spoken.count)")
        for row in page.rows {
            expect(row.toggle.isHidden == !row.tool.switchable, "a switch only where the host offers one: \(row.tool.id)")
            expect(row.reason.isHidden == (row.tool.reason == nil), "reason line: \(row.tool.id)")
            expect(row.frame.height >= 60 && row.detail.frame.width > 200, "row fits: \(row.tool.id) \(row.frame)")
            expect(row.accessibilityLabel()?.contains(row.tool.stateText) == true, "VoiceOver hears the state")
            for label in [row.title, row.detail] {
                expect(label.intrinsicContentSize.width <= label.frame.width + 1 || label.cell?.wraps == true, "not cut: \(label.stringValue)")
            }
        }
        let web = page.rows.first { $0.tool.id == "web_search" }!
        expect(web.toggle.isHidden && web.state.stringValue == "Attivo", "web search: on, no switch")
        let learning = page.rows.first { $0.tool.id == "skill_learning" }!
        expect(!learning.toggle.isHidden && learning.toggle.state == .on, "skill learning switch shown on")
        learning.toggle.state = .off
        learning.toggle.sendAction(learning.toggle.action, to: learning.toggle.target)
        expect(flips.count == 1 && flips[0] == ("skill_learning", false) && !learning.toggle.isEnabled, "switching posts once: \(flips)")
        var off = learning.tool
        off.state = "off"
        page.update(off)
        expect(learning.state.stringValue == "Spento" && learning.toggle.state == .off && learning.toggle.isEnabled, "the host's answer is shown")
        // Reloaded after Light was loaded in place of Heavy: the models are redrawn, not the first load's.
        var swapped = capabilities
        swapped.models = [CapabilityModel(name: "Gemma 4 E4B", quant: "Q8_0", slotText: "Arc Light", context: 32768, loaded: true),
                          CapabilityModel(name: "Inkling 2 Mini", quant: "Q8_0", slotText: "Arc Heavy", context: 262144, loaded: false)]
        page.show(swapped)
        let after = descendants(page).compactMap { ($0 as? NSTextField)?.stringValue }
        expect(after.contains("Arc Light · contesto 32.768 token · in memoria") && after.contains("Arc Heavy · contesto 262.144 token"), "models redrawn: \(after)")
        page.close.performClick(nil)
        expect(closed == 1, "Torna alla conversazione")

        for (name, appearance) in [("light", NSAppearance(named: .aqua)!), ("dark", NSAppearance(named: .darkAqua)!)] {
            for (label, text, ground) in CapabilitiesPalette.pairs {
                let ratio = contrast(text.resolved(for: appearance), ground.resolved(for: appearance))
                expect(ratio >= 4.5, "\(name) \(label): \(ratio)")
            }
            let chipGround = over(CapabilitiesPalette.chip.resolved(for: appearance), CapabilitiesPalette.card.resolved(for: appearance))
            expect(contrast(CapabilitiesPalette.quiet.resolved(for: appearance), chipGround) >= 4.5, "\(name) chip text")
        }

        // The sidebar row: under Nuova conversazione, above the search, same size, a button.
        let sidebar = SessionsSidebarView(frame: .zero)
        var opened = 0
        sidebar.onCapabilities = { opened += 1 }
        let side = NSView()
        side.addSubview(sidebar)
        NSLayoutConstraint.activate([
            sidebar.topAnchor.constraint(equalTo: side.topAnchor), sidebar.bottomAnchor.constraint(equalTo: side.bottomAnchor),
            sidebar.leadingAnchor.constraint(equalTo: side.leadingAnchor), sidebar.widthAnchor.constraint(equalToConstant: 260),
        ])
        let sideWindow = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 260, height: 400), styleMask: [.titled], backing: .buffered, defer: false)
        sideWindow.contentView = side
        side.layoutSubtreeIfNeeded()
        let row = sidebar.capabilitiesRow
        let frames = [sidebar.newRow, row, sidebar.search].map { $0.convert($0.bounds, to: sidebar) }
        // Not flipped: higher on screen is a larger y.
        expect(frames[0].minY >= frames[1].maxY && frames[1].minY >= frames[2].maxY, "order: \(frames)")
        expect(row.frame.height == 36 && row.frame.width == sidebar.newRow.frame.width, "same row size")
        expect(row.accessibilityRole() == .button && row.accessibilityLabel() == "Capacità" && row.keycaps.isEmpty, "a button without shortcut")
        expect(row.accessibilityPerformPress() && opened == 1, "press opens the page")

        if arguments.count > 1 {
            let directory = URL(fileURLWithPath: arguments[1])
            if arguments.count > 2, let data = try? Data(contentsOf: URL(fileURLWithPath: arguments[2])),
               let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let real = Capabilities(value) {
                page.show(real)
                // Tall enough to show every row in one picture.
                window.setContentSize(NSSize(width: 900, height: 3350))
            } else {
                page.show(capabilities)
            }
            for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
                window.appearance = NSAppearance(named: appearance)
                root.layoutSubtreeIfNeeded()
                root.displayIfNeeded()
                let rep = root.bitmapImageRepForCachingDisplay(in: root.bounds)!
                root.cacheDisplay(in: root.bounds, to: rep)
                try! rep.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent("capabilities-\(name).png"))
            }
        }
        print("PASS")
    }
}
