import Cocoa

/// Earendel's language (L10n.swift), run twice by tests/test_i18n.py: with EARENDEL_LANGUAGE=it
/// every text is the Italian written in the code; with EARENDEL_LANGUAGE=en and EARENDEL_L10N_DIR
/// at packaging/en.lproj the same calls give the English, the help window included.
@main
enum L10nCheck {
    static var failed = false

    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            failed = true
            FileHandle.standardError.write(Data(("FAIL: " + message + "\n").utf8))
        }
    }

    static func main() {
        _ = NSApplication.shared
        let english = L10n.isEnglish
        let name = "Blender"
        let count = 3

        expect(L10n.size(1) == "1 byte", "singular byte in both languages")
        expect(L10n.size(2) == (english ? "2 bytes" : "2 byte"), "multiple bytes")

        // Representative texts: a menu, a button, a sentence with a value, a context, a plural.
        if english {
            expect(L("Impostazioni") == "Settings", "Settings: \(L("Impostazioni"))")
            expect(L("Chiudi") == "Close", "Close")
            expect(L("Nuova sessione") == "New session", "New session")
            expect(L("Scollegare \(name)?") == "Disconnect Blender?", "a value: \(L("Scollegare \(name)?"))")
            expect(L("\(count) trovati.") == "3 found.", "a number")
            expect(L("Annulla") == "Cancel" && L("Annulla", context: "undo") == "Undo", "Annulla in two meanings")
            expect(L("Annulla · \(40) %") == "Cancel · 40 %", "a literal %: \(L("Annulla · \(40) %"))")
            expect(L("Un testo che non è nella tabella \(count)") == "Un testo che non è nella tabella 3", "no entry: the Italian")
            expect(AppLanguage.system.title == "Same as the Mac", "the setting's row")
            expect(L10n.chatLocale == "en-US", "the chat in English")
            let help = HelpWindow()
            expect(help.panel.title == "Earendel Help", "help title: \(help.panel.title)")
            expect(help.body.string.contains("What Earendel does") && !help.body.string.contains("Cosa fa Earendel"), "help in English")
        } else {
            expect(L("Impostazioni") == "Impostazioni" && L("Chiudi") == "Chiudi", "Italian as written")
            expect(L("Scollegare \(name)?") == "Scollegare Blender?", "a value")
            expect(L("Annulla", context: "undo") == "Annulla", "a context leaves the Italian alone")
            expect(L("Annulla · \(40) %") == "Annulla · 40 %", "a literal %")
            expect(AppLanguage.system.title == "Come il Mac", "the setting's row")
            expect(L10n.chatLocale == "it-IT", "the chat in Italian")
            let help = HelpWindow()
            expect(help.panel.title == "Aiuto di Earendel", "help title")
        }

        if let dir = ProcessInfo.processInfo.environment["EARENDEL_L10N_DIR"],
           let entries = NSDictionary(contentsOfFile: dir + "/Localizable.strings") as? [String: String] {
            for (key, translation) in entries {
                let parts = key.components(separatedBy: " #")
                let literals = parts[0].components(separatedBy: "%@")
                var builder = LocalText.Interpolation(literalCapacity: key.count, interpolationCount: literals.count - 1)
                for (i, literal) in literals.enumerated() {
                    if i > 0 { builder.appendInterpolation("test-\(i)") }
                    builder.appendLiteral(literal.replacingOccurrences(of: "%%", with: "%"))
                }
                let text = LocalText(stringInterpolation: builder)
                let actual = parts.count == 2 ? L(text, context: parts[1]) : L(text)
                expect(actual == (english ? L10n.fill(translation, text.values) : text.italian), key)
            }
        } else {
            expect(false, "could not read the English resource")
        }

        // The key: interpolations become %@, a literal % becomes %%.
        let text: LocalText = "Elimina «\(name)» al \(count) %"
        expect(text.key == "Elimina «%@» al %@ %%" && text.italian == "Elimina «Blender» al 3 %" && text.values == ["Blender", "3"], "key: \(text.key)")
        expect(L10n.fill("%2$@ before %1$@, %@ and %%", ["a", "b"]) == "b before a, a and %", "positional values")

        // «Come il Mac»: the first of the Mac's languages that is Italian or English, else English
        // (audit 2026-11-29: a German or French Mac started the whole app in Italian).
        expect(L10n.resolve(.system, preferred: ["en-IT", "it-IT"]) == "en", "en-IT first")
        expect(L10n.resolve(.system, preferred: ["de-DE", "it-IT", "en-US"]) == "it", "German then Italian")
        expect(L10n.resolve(.system, preferred: ["fr-FR", "de-DE"]) == "en", "neither: English")
        expect(L10n.resolve(.system, preferred: []) == "en", "no language known: English")
        expect(L10n.resolve(.en, preferred: ["it-IT"]) == "en" && L10n.resolve(.it, preferred: ["en-US"]) == "it", "an explicit choice")

        // The choice, and the chat language chosen before the setting existed.
        let suite = "earendel.l10n.check.\(ProcessInfo.processInfo.processIdentifier)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        expect(L10n.choice(defaults) == .system, "default: Come il Mac")
        defaults.set("en-US", forKey: L10n.legacyKey)
        expect(L10n.choice(defaults) == .en, "an earlier English chat stays English")
        defaults.set("it-IT", forKey: L10n.legacyKey)
        expect(L10n.choice(defaults) == .it, "an earlier Italian chat stays Italian")
        L10n.save(.en, defaults: defaults)
        expect(L10n.choice(defaults) == .en && defaults.string(forKey: L10n.legacyKey) == "en-US"
               && defaults.stringArray(forKey: "AppleLanguages") == ["en"], "English saved, for the chat and for macOS")
        L10n.save(.system, defaults: defaults)
        // Read the suite's own domain: object(forKey:) would fall back to the Mac's global AppleLanguages.
        expect(L10n.choice(defaults) == .system && defaults.persistentDomain(forName: suite)?["AppleLanguages"] == nil,
               "Come il Mac leaves macOS's own")

        // The host's file.
        let home = FileManager.default.temporaryDirectory.appendingPathComponent("l10n-check-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: home) }
        expect(L10n.writeHostFile("en", home: home), "host file written")
        let written = try? String(contentsOf: L10n.hostFile(home: home), encoding: .utf8)
        expect(written == "en\n", "host file: \(written ?? "nil")")

        // A check never writes the person's real file (2026-11-26: SettingsCheck's languageChanged set the
        // live app's language to Italian): EARENDEL_SUPPORT_DIR, set by tests/test_i18n.py, decides the
        // default, as it does for the host (earendel-i18n `support_dir`), and under
        // EARENDEL_TEST_ISOLATION the account's own folder is refused whatever the caller passes.
        let env = ProcessInfo.processInfo.environment
        if let support = env["EARENDEL_SUPPORT_DIR"] {
            let wanted = URL(fileURLWithPath: support).appendingPathComponent("language").path
            expect(L10n.hostFile().path == wanted, "the default file follows EARENDEL_SUPPORT_DIR: \(L10n.hostFile().path)")
            // Written only once the path is the temporary one: a red run must not touch the real file.
            if L10n.hostFile().path == wanted {
                expect(L10n.writeHostFile("en") && (try? String(contentsOf: L10n.hostFile(), encoding: .utf8)) == "en\n", "written there")
            }
        }
        if env["EARENDEL_TEST_ISOLATION"] == "1" {
            let real = FileManager.default.homeDirectoryForCurrentUser
            expect(L10n.refused(L10n.hostFile(home: real)), "the account's real language file is refused under isolation")
            expect(!L10n.refused(L10n.hostFile(home: home)), "a temporary home is not")
        }

        if failed { exit(1) }
        print("L10nCheck: ok (\(L10n.language))")
    }
}
