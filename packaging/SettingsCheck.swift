import Cocoa

/// Impostazioni without the app (tests/test_settings_window.py compiles and runs it): every Earendel
/// menu entry opens its section and tab, the saved settings round-trip, the engine file keeps its
/// other keys, the local models read the host's answers, and each button reaches its hook. Set
/// EARENDEL_SETTINGS_RENDER to a directory to also get a PNG of every section, light and dark.
/// No app launch, no host, no network: `fetch` answers from fixtures.
@main
enum SettingsCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func render(_ view: NSView, _ url: URL) {
        view.layoutSubtreeIfNeeded()
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        try? bitmap.representation(using: .png, properties: [:])?.write(to: url)
    }

    static func main() {
        _ = NSApplication.shared
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent("settings-check-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: temp) }
        let defaults = UserDefaults(suiteName: "earendel-settings-\(UUID().uuidString)")!
        let prefs = AvatarPrefs(defaults: defaults, folder: temp.appendingPathComponent("support"))

        // The sections, in order, each with a title and a symbol that exists.
        expect(SettingsSection.allCases.map(\.title) == ["Generale", "Modelli", "Progetti", "Connessioni", "Memoria e copia", "Diagnostica", "Avanzate"],
               "sections: \(SettingsSection.allCases.map(\.title))")
        for section in SettingsSection.allCases {
            expect(NSImage(systemSymbolName: section.symbol, accessibilityDescription: nil) != nil, "symbol of \(section): \(section.symbol)")
        }

        // The menu keeps its entries, in the old order; each lands on the section that holds it.
        let landing = Dictionary(uniqueKeysWithValues: settingsMenuEntries.map { ($0.italian, $0) })
        let expected: [(String, SettingsSection, Int)] = [
            ("Lingua", .general, 0), ("Copia di sicurezza", .memory, 1), ("Scarica Arc Heavy…", .models, 0),
            ("Esporta diagnostica runtime (24 ore)…", .diagnostics, 0), ("Verifica Earendel…", .diagnostics, 0),
            ("Modelli cloud…", .models, 0), ("Progetti locali…", .projects, 0), ("App collegate…", .connections, 1),
            ("Sviluppo con un piano per giro…", .advanced, 0), ("Avvisa quando Arc finisce un lavoro…", .general, 0),
            ("Tieni sveglio il Mac mentre Arc lavora…", .general, 0),
        ]
        expect(settingsMenuEntries.map(\.italian) == expected.map(\.0), "menu order: \(settingsMenuEntries.map(\.italian))")
        for (title, section, pane) in expected {
            expect(landing[title]?.section == section && landing[title]?.pane == pane, "\(title) → \(section) \(pane)")
        }
        expect(!settingsMenuEntries.contains { $0.italian.contains("precedente") || $0.english.isEmpty }, "the engine entry says what it does; English titles")

        var fixtures: [String: (Int, [String: Any]?)] = [
            "/earendel/status": (200, ["downloads": ["downloads_on": true, "models": [
                ["name": "qwen3.5:9b", "label": "Arc Light", "role": "light", "state": "loaded", "usable": true],
                ["name": "qwen3.8:27b", "label": "Arc Medium", "role": "medium", "state": "downloaded", "usable": true],
            ]]]),
            "/earendel/models/heavy": (200, ["state": "absent", "engine": "embedded", "installed": false]),
        ]
        var asked: [String] = []
        let settings = SettingsWindowController(prefs: prefs, defaults: defaults)
        settings.fetch = { path, done in asked.append(path); let answer = fixtures[path] ?? (0, nil); done(answer.0, answer.1) }
        expect(settings.current == .general, "a first open shows Generale")
        expect(settings.window?.title == "Impostazioni" && settings.window?.titlebarAppearsTransparent == true, "Impostazioni, no grey title bar")
        expect(settings.rows.count == SettingsSection.allCases.count && settings.panes.count == SettingsSection.allCases.count, "a row and a pane per section")

        // Each menu entry: the window shows that section only, its row selected, the right tab.
        for entry in settingsMenuEntries {
            settings.show(entry.section, pane: entry.pane)
            expect(settings.current == entry.section, "\(entry.italian): \(settings.current)")
            for (section, pane) in settings.panes { expect(pane.isHidden == (section != entry.section), "\(entry.italian): only \(entry.section) shown") }
            for (section, row) in settings.rows { expect(row.selected == (section == entry.section), "\(entry.italian): row \(section)") }
            if entry.section == .connections {
                expect(settings.connectionTabs.selectedSegment == entry.pane && settings.connectedApps.isHidden == (entry.pane != 1), "\(entry.italian): tab")
            }
            if entry.section == .memory {
                expect(settings.memoryTabs.selectedSegment == entry.pane, "\(entry.italian): tab")
                expect(settings.memory.view.isHidden == (entry.pane == 1), "\(entry.italian): Memoria page \(entry.pane == 0 ? "shown" : "hidden")")
            }
            if entry.section != .connections { expect(!settings.connectors.isShown, "\(entry.italian): Connettori stops polling") }
        }
        settings.show(.connections, pane: 0)
        expect(settings.connectors.isShown && settings.connectors.view.superview != nil && settings.connectors.view.close.isHidden,
               "Connettori embedded, without its back button")
        settings.close()
        settings.windowWillClose(Notification(name: NSWindow.willCloseNotification))
        expect(!settings.connectors.isShown, "closing the window stops Connettori's poll")

        // A click on a row, and the last section opens again next time.
        settings.rowClicked(settings.rows[.diagnostics]!)
        expect(settings.current == .diagnostics && SettingsSection.last(defaults) == .diagnostics, "row click; remembered")
        expect(SettingsWindowController(prefs: prefs, defaults: defaults).current == .diagnostics, "a new window opens on the last section")

        // Modelli: the three local models with the host's states; Heavy from its own route.
        asked = []
        settings.show(.models)
        expect(asked == ["/earendel/status", "/earendel/models/heavy"], "asked: \(asked)")
        expect(settings.localRows.map(\.title) == ["Arc Light", "Arc Medium", "Arc Heavy"], "rows: \(settings.localRows.map(\.title))")
        expect(settings.localRows.map(\.status) == ["in memoria, pronto", "scaricato, pronto all’uso", "Non ancora su questo Mac"], "states: \(settings.localRows.map(\.status))")
        expect(settings.downloadHeavy.title == "Scarica Arc Heavy…", "Heavy absent: the download button")
        fixtures["/earendel/models/heavy"] = (200, ["state": "installed", "installed": true])
        fixtures["/earendel/status"] = (0, nil)
        settings.refreshModels()
        expect(settings.localRows.map(\.status) == ["Stato non disponibile", "Stato non disponibile", "Installato"], "no downloads: \(settings.localRows.map(\.status))")
        expect(settings.downloadHeavy.title == "Arc Heavy…", "installed: opens Heavy's panel")
        fixtures["/earendel/models/heavy"] = (403, nil)
        settings.refreshModels()
        expect(settings.localRows[2].status == "Stato non disponibile", "Heavy not answering")

        // Generale: language and the two work settings, saved where the app reads them.
        var locale = ""
        var workChanged = 0
        settings.onLanguage = { locale = $0 }
        settings.onWorkSettingsChanged = { workChanged += 1 }
        settings.load()
        expect(settings.notify.state == .on && settings.awake.state == .on, "both on by default")
        settings.language.selectItem(at: 1)
        settings.languageChanged(nil)
        expect(locale == "en-US" && SettingsWindowController.chatLocale(defaults) == "en-US", "English")
        settings.language.selectItem(at: 0)
        settings.languageChanged(nil)
        expect(locale == "it-IT" && SettingsWindowController.chatLocale(defaults) == "it-IT", "Italiano")
        settings.notify.state = .off
        settings.workSettingChanged(nil)
        expect(defaults.bool(forKey: ArcWorkSettings.notifyKey) == false && defaults.bool(forKey: ArcWorkSettings.awakeKey) && workChanged == 1, "notify off, awake on")
        settings.load()
        expect(settings.notify.state == .off, "notify off shown again")

        // Avanzate: the earlier engine, written to developer-settings.json without losing the other keys.
        let file = temp.appendingPathComponent("support/developer-settings.json")
        try! FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try! #"{"skill_learning": false}"#.write(to: file, atomically: true, encoding: .utf8)
        settings.engine = DeveloperEngineSetting(url: file)
        settings.load()
        expect(settings.onePlan.state == .off, "the tool loop is the default")
        settings.onePlan.state = .on
        settings.onePlanChanged(nil)
        let written = try! JSONSerialization.jsonObject(with: Data(contentsOf: file)) as! [String: Any]
        expect(written["engine"] as? String == "plan" && written["skill_learning"] as? Bool == false, "plan saved, other keys kept: \(written)")
        let mode = (try! FileManager.default.attributesOfItem(atPath: file.path)[.posixPermissions] as! NSNumber).intValue
        expect(mode == 0o600, "owner only: \(String(mode, radix: 8))")
        expect(DeveloperEngineSetting(url: file).onePlanPerRound, "read back")
        settings.onePlan.state = .off
        settings.onePlanChanged(nil)
        expect(!DeveloperEngineSetting(url: file).onePlanPerRound, "off again")
        for text in ["not json", "[]", #"{"engine": "goose"}"#, "{}"] {
            try! text.write(to: file, atomically: true, encoding: .utf8)
            expect(!DeveloperEngineSetting(url: file).onePlanPerRound, "only an explicit plan: \(text)")
        }
        expect(!DeveloperEngineSetting(url: temp.appendingPathComponent("manca.json")).onePlanPerRound, "no file: the default")
        let blocked = DeveloperEngineSetting(url: URL(fileURLWithPath: "/dev/null/developer-settings.json"))
        settings.engine = blocked
        settings.onePlan.state = .on
        settings.onePlanChanged(nil)
        expect(settings.onePlan.state == .off && settings.onePlanNote.stringValue.contains("non salvata"), "a failed save puts the box back")

        // The buttons reach the work window's hooks; the checks get this window for their sheets.
        var called: [String] = []
        settings.onDownloadHeavy = { called.append("heavy") }
        settings.onOpenProjects = { called.append("projects") }
        settings.onBackup = { called.append("backup") }
        settings.onVerify = { called.append($0 === settings.window ? "verify" : "verify-elsewhere") }
        settings.onExportDiagnostics = { called.append($0 === settings.window ? "export" : "export-elsewhere") }
        for button in [settings.downloadHeavy, settings.openProjects, settings.backup, settings.verify, settings.export] { button.performClick(nil) }
        expect(called == ["heavy", "projects", "backup", "verify", "export"], "hooks: \(called)")
        settings.latestBackup = { "1 novembre 2026, 10:00" }
        settings.load()
        expect(settings.backupLine.stringValue == "Ultima copia: 1 novembre 2026, 10:00", "latest backup: \(settings.backupLine.stringValue)")

        // Italian on every control the window adds.
        for title in [settings.downloadHeavy.title, settings.openProjects.title, settings.backup.title, settings.verify.title, settings.export.title,
                      settings.notify.title, settings.awake.title, settings.onePlan.title] + SettingsSection.allCases.map(\.title) {
            expect(title.range(of: #"\b(the|download|open|settings|backup|verify|export|models|general)\b"#, options: [.regularExpression, .caseInsensitive]) == nil, "Italian: \(title)")
        }

        if let folder = ProcessInfo.processInfo.environment["EARENDEL_SETTINGS_RENDER"] {
            let window = settings.window!
            window.setContentSize(NSSize(width: 860, height: 620))
            for (look, suffix) in [(NSAppearance(named: .aqua)!, "chiaro"), (NSAppearance(named: .darkAqua)!, "scuro")] {
                window.appearance = look
                for section in SettingsSection.allCases {
                    settings.select(section)
                    render(window.contentView!, URL(fileURLWithPath: folder).appendingPathComponent("impostazioni-\(section.rawValue)-\(suffix).png"))
                }
            }
        }
        print("PASS")
    }
}
