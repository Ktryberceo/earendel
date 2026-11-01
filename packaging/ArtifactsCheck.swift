import Cocoa
import PDFKit

/// Checks of the Artifacts page (ArtifactsPage.swift): rows from the host's JSON, tabs, search,
/// empty states, the preview kinds, links refused, and AA contrast of every colour it draws, light
/// and dark (tests/test_artifacts_page.py compiles and runs it). Laid out in a window that is never
/// shown; with a directory argument it also writes the renders there: the page, a preview open
/// and the empty state, light and dark.
@main
enum ArtifactsCheck {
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

    static let now = Date()

    static func row(_ name: String, kind: String, preview: String?, size: Int, ago: Double, project: String = "progetto-a1b2",
                    chat: String? = "6f1c2d3e-0000-4000-8000-000000000001", title: String? = "Pagina di saluto", verified: Bool = true,
                    path: String? = nil) -> [String: Any] {
        var value: [String: Any] = [
            "id": String(String(repeating: "\(abs(name.hashValue))", count: 4).prefix(32)).padding(toLength: 32, withPad: "0", startingAt: 0),
            "name": name, "relative": name, "kind": kind, "size": size, "modified": now.timeIntervalSince1970 - ago,
            "path": path ?? "/Users/persona/Library/Application Support/Earendel/Projects/x/\(project)/\(name)", "project": project,
            "verification": verified ? ["verified": true, "label": "Verificato", "detail": "Le prove dell’host sono passate (2 su 2)."]
                : ["verified": false, "label": "Con riserve", "detail": "nessuna prova di accettazione"],
        ]
        if let preview { value["preview"] = preview }
        if let chat { value["chat_id"] = chat }
        if let title { value["chat_title"] = title }
        return value
    }

    static var sample: [ArtifactRow] {
        [row("index.html", kind: "web", preview: "html", size: 2_310, ago: 600),
         row("grafico.png", kind: "image", preview: "image", size: 48_200, ago: 900),
         row("main.py", kind: "program", preview: "text", size: 547, ago: 3_600, project: "progetto-c3d4", title: "Scadenze"),
         row("Timer.app", kind: "program", preview: nil, size: 1_480_000, ago: 90_000, project: "progetto-e5f6", title: "Timer", verified: false),
         row("report.pdf", kind: "document", preview: "pdf", size: 120_400, ago: 200_000, project: "progetto-c3d4", title: "Scadenze"),
         row("lib.rs", kind: "file", preview: "text", size: 3_813, ago: 400_000, project: "progetto-e5f6", chat: nil, title: nil, verified: false),
        ].compactMap(ArtifactRow.init)
    }

    static func png(size: NSSize, draw: () -> Void) -> Data {
        let image = NSImage(size: size)
        image.lockFocus()
        draw()
        image.unlockFocus()
        return NSBitmapImageRep(data: image.tiffRepresentation!)!.representation(using: .png, properties: [:])!
    }

    /// A chart as Arc's programs write them, for the image preview.
    static var chart: Data {
        png(size: NSSize(width: 480, height: 300)) {
            EarendelPalette.paper.setFill()
            NSRect(x: 0, y: 0, width: 480, height: 300).fill()
            for (index, height) in [120.0, 190, 90, 230, 160, 210].enumerated() {
                (index % 2 == 0 ? EarendelPalette.night : EarendelPalette.rgb(0x1f5f7a)).setFill()
                NSBezierPath(roundedRect: NSRect(x: 40 + Double(index) * 70, y: 40, width: 44, height: height), xRadius: 4, yRadius: 4).fill()
            }
        }
    }

    static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)

        // Rows: only what the host gave, with its label; ids and paths are checked.
        let rows = sample
        expect(rows.count == 6, "every sample row parses: \(rows.count)")
        expect(ArtifactRow(["id": "short", "name": "x", "path": "/x"]) == nil, "a malformed id is refused")
        expect(ArtifactRow(["id": String(repeating: "a", count: 32), "name": "x", "path": "relative/x"]) == nil, "a relative path is refused")
        expect(ArtifactRow(["id": String(repeating: "a", count: 32), "name": "x", "path": "/x", "kind": "virus", "chat_id": "../x"])
               .map { $0.kind == "file" && $0.chatID == nil } == true, "unknown kinds are files, odd chat ids give no link")
        expect(rows[3].label == "Con riserve" && !rows[3].verified && rows[0].verified, "the host's label is kept")

        // Tabs and search.
        expect(filterArtifacts(rows, kind: "program", query: "").map(\.name) == ["main.py", "Timer.app"], "programs tab")
        expect(filterArtifacts(rows, kind: "all", query: "scad").map(\.name) == ["main.py", "report.pdf"], "search reaches the chat title")
        expect(filterArtifacts(rows, kind: "all", query: "pagina web").map(\.name) == ["index.html"], "search reaches the kind")
        expect(filterArtifacts(rows, kind: "image", query: "zzz").isEmpty, "no match")
        let counts = artifactCounts(rows, query: "")
        expect(counts == ["all": 6, "program": 2, "file": 1, "image": 1, "document": 1, "web": 1], "counts \(counts)")

        // Words a person reads.
        expect(artifactSize(547) == "547 byte" && artifactSize(3_813) == "3,8 KB" && artifactSize(48_200) == "48 KB"
               && artifactSize(1_480_000) == "1,5 MB" && artifactSize(2_000_000) == "2 MB", "sizes")
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Rome")!
        let noon = calendar.date(from: DateComponents(year: 2026, month: 10, day: 30, hour: 12))!
        expect(artifactDate(noon.timeIntervalSince1970 - 3600, now: noon, calendar: calendar) == "Oggi, 11:00", "today")
        expect(artifactDate(noon.timeIntervalSince1970 - 86_400, now: noon, calendar: calendar) == "Ieri, 12:00", "yesterday")
        expect(artifactDate(noon.timeIntervalSince1970 - 2 * 86_400, now: noon, calendar: calendar) == "28 ott 2026", "older")
        expect(desktopFailure("unsafe_bundle", name: "Timer.app").contains("collegamenti"), "refused bundle sentence")

        // Links are never opened or revealed.
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("artifacts-check-\(UUID().uuidString)")
        try! FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: scratch) }
        let real = scratch.resolvingSymlinksInPath()
        try! Data("ok".utf8).write(to: real.appendingPathComponent("vero.txt"))
        try! FileManager.default.createSymbolicLink(atPath: real.appendingPathComponent("link.txt").path, withDestinationPath: "/etc/hosts")
        let file = ArtifactRow(row("vero.txt", kind: "document", preview: "text", size: 2, ago: 1, path: real.appendingPathComponent("vero.txt").path))!
        let link = ArtifactRow(row("link.txt", kind: "document", preview: "text", size: 2, ago: 1, path: real.appendingPathComponent("link.txt").path))!
        expect(artifactURL(file) != nil, "a real file opens")
        expect(artifactURL(link) == nil, "a link is refused")

        // The page: rows, tabs, empty states.
        let client = WorkspaceClient()
        let page = ArtifactsPageView(client: client)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 720), styleMask: [.titled, .closable, .resizable],
                              backing: .buffered, defer: false)
        WindowChrome.apply(window)
        let root = NSView()
        let sidebar = SessionsSidebarView(frame: .zero)
        let chat = NSView()
        chat.translatesAutoresizingMaskIntoConstraints = false
        let right = { let panel = NSView(); panel.translatesAutoresizingMaskIntoConstraints = false; return panel }()
        right.isHidden = true
        let layout = layoutWorkspace(root: root, sidebar: sidebar, chat: chat, right: right, status: StatusBarView(frame: .zero))
        root.addSubview(page, positioned: .above, relativeTo: chat)
        NSLayoutConstraint.activate([
            page.leadingAnchor.constraint(equalTo: chat.leadingAnchor), page.trailingAnchor.constraint(equalTo: chat.trailingAnchor),
            page.topAnchor.constraint(equalTo: root.topAnchor), page.bottomAnchor.constraint(equalTo: chat.bottomAnchor),
        ])
        window.contentView = root
        layout.alignToggle(in: window)
        layout.showSidebar(true, sidebar, animated: false)
        expect(sidebar.artifactsRow.title.stringValue == "Artefatti", "the sidebar row")
        var opened = 0
        sidebar.onArtifacts = { opened += 1 }
        sidebar.artifactsRow.performClick(nil)
        expect(opened == 1, "the sidebar row opens the page")
        sidebar.show(rows: [SessionRow(["chat_id": "a", "title": "Pagina di saluto", "updated_at": now.timeIntervalSince1970 - 600, "state": "done"])!,
                            SessionRow(["chat_id": "b", "title": "Scadenze", "updated_at": now.timeIntervalSince1970 - 3600, "state": "idle"])!])
        root.layoutSubtreeIfNeeded()
        let newFrame = sidebar.newRow.convert(sidebar.newRow.bounds, to: sidebar)
        let rowFrame = sidebar.artifactsRow.convert(sidebar.artifactsRow.bounds, to: sidebar)
        expect(rowFrame.minY > newFrame.maxY - 1 || rowFrame.maxY < newFrame.minY + 1, "Artefatti sits under Nuova sessione")

        expect(page.emptyState == "Ancora nessun artefatto", "empty before rows: \(page.emptyState)")
        page.show(rows: nil)
        expect(page.emptyState == "Pagina non disponibile", "no route: \(page.emptyState)")
        page.show(rows: [])
        expect(page.emptyState == "Ancora nessun artefatto", "no artifacts")
        page.show(rows: rows)
        expect(page.emptyState == "" && page.rowViews.count == 6, "rows shown")
        expect(page.chips.map(\.count) == [6, 2, 1, 1, 1, 1], "tab counts")
        page.chips[1].mouseDown(with: NSEvent())
        expect(page.kind == "program" && page.rowViews.map(\.row.name) == ["main.py", "Timer.app"], "a tab filters")
        expect(page.chips[1].selected && !page.chips[0].selected, "the tab shows as chosen")
        page.select(kind: "all")
        page.search.stringValue = "nessuno"
        page.search.onChange?("nessuno")
        expect(page.emptyState == "Nessun risultato", "search without match")
        page.search.stringValue = ""
        page.search.onChange?("")
        let timer = page.rowViews.first { $0.row.name == "Timer.app" }!
        let buttons = descendants(timer).compactMap { $0 as? NSButton }
        let labels = buttons.compactMap { $0.accessibilityLabel() }
        for name in ["Anteprima", "Apri il programma", "Mostra nel Finder", "Copia sulla Scrivania", "Apri la conversazione progetto-e5f6 · Timer"] {
            expect(labels.contains(name), "action \(name) in \(labels)")
        }
        expect(buttons.first { $0.accessibilityLabel() == "Anteprima" }?.isEnabled == false, "a bundle has no preview")
        let lib = page.rowViews.first { $0.row.name == "lib.rs" }!
        expect(lib.sourceButton.isEnabled == false, "no chat, no link")
        var chats: [String] = []
        page.onOpenChat = { chats.append($0) }
        page.rowViews[0].sourceButton.performClick(nil)
        expect(chats == ["6f1c2d3e-0000-4000-8000-000000000001"], "the link goes back to the chat")

        // Preview kinds.
        let preview = page.preview
        preview.present(rows[1], bytes: chart)
        expect(descendants(preview).contains { $0 is NSImageView && ($0 as! NSImageView).image != nil && $0.accessibilityLabel() == "Immagine grafico.png" }, "image preview")
        preview.present(rows[2], bytes: Data("print('ciao')\n".utf8))
        expect(descendants(preview).contains { ($0 as? NSTextView)?.string == "print('ciao')\n" }, "text preview")
        let pdf = NSView(frame: NSRect(x: 0, y: 0, width: 200, height: 100)).dataWithPDF(inside: NSRect(x: 0, y: 0, width: 200, height: 100))
        preview.present(rows[4], bytes: pdf)
        expect(descendants(preview).contains { ($0 as? PDFView)?.document?.pageCount == 1 }, "PDF preview")
        preview.present(rows[1], bytes: Data("no".utf8))
        expect(descendants(preview).contains { ($0 as? NSTextField)?.stringValue == "L’immagine non si apre in anteprima." }, "a broken image says so")

        // AA contrast of every colour drawn, light and dark, on the page and on a row.
        for appearance in [NSAppearance(named: .aqua)!, NSAppearance(named: .darkAqua)!] {
            let base = ArtifactsPalette.page.resolved(for: appearance)
            let card = artifactsBlend(ArtifactsPalette.card.resolved(for: appearance), over: base)
            let hover = artifactsBlend(ArtifactsPalette.cardHover.resolved(for: appearance), over: base)
            let fill = EarendelPalette.fill.resolved(for: appearance)
            for surface in [base, card, hover] {
                for (name, color) in [("ink", ArtifactsPalette.ink), ("quiet", ArtifactsPalette.quiet), ("accent", EarendelPalette.accent)] {
                    let drawn = artifactsBlend(color.resolved(for: appearance), over: surface)
                    expect(contrast(drawn, surface) >= 4.5, "\(name) on \(appearance.name.rawValue): \(contrast(drawn, surface))")
                }
            }
            expect(contrast(ArtifactsPalette.onFill.resolved(for: appearance), fill) >= 4.5, "badge text on fill")
            let palette = [EarendelPalette.night, EarendelPalette.ice, EarendelPalette.paper].map { $0.usingColorSpace(.sRGB)! }
            expect(palette.contains(base), "the page is a logo colour")
        }

        // Renders: the page, a preview open, the empty state; light and dark.
        if CommandLine.arguments.count > 1 {
            let directory = URL(fileURLWithPath: CommandLine.arguments[1])
            page.isHidden = false
            func render(_ name: String) {
                root.layoutSubtreeIfNeeded()
                root.displayIfNeeded()
                let rep = root.bitmapImageRepForCachingDisplay(in: root.bounds)!
                root.cacheDisplay(in: root.bounds, to: rep)
                try! rep.representation(using: .png, properties: [:])!.write(to: directory.appendingPathComponent("artifacts-\(name).png"))
            }
            for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
                window.appearance = NSAppearance(named: appearance)
                root.wantsLayer = true
                root.layer?.backgroundColor = (name == "light" ? EarendelPalette.rgb(0xe8e6e4) : EarendelPalette.rgb(0x26282a)).cgColor
                page.closePreview()
                page.show(rows: rows)
                render("page-\(name)")
                page.showPreviewPanel()
                preview.present(rows[1], bytes: chart)
                render("preview-\(name)")
                page.closePreview()
                page.show(rows: [])
                render("empty-\(name)")
            }
        }
        print("PASS")
    }
}
