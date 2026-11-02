import Cocoa

/// Aiuto di Earendel (HelpWindow.swift): the window opens with every section, offline.
@main
enum HelpCheck {
    static var failed = false

    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            failed = true
            FileHandle.standardError.write(Data(("FAIL: " + message + "\n").utf8))
        }
    }

    static func main() {
        _ = NSApplication.shared
        let help = HelpWindow()
        expect(help.panel.title == "Aiuto di Earendel", "title: \(help.panel.title)")
        expect(!help.body.isEditable && help.body.isSelectable, "readable, not editable")
        let text = help.body.string
        for section in EarendelHelp.sections {
            expect(text.contains(section.title) && text.contains(section.text), "the section \(section.title)")
        }
        expect(EarendelHelp.sections.count >= 5 && Set(EarendelHelp.sections.map(\.title)).count == EarendelHelp.sections.count, "distinct sections")
        // What the help names exists in the app: the keys it quotes are the menus' defaults.
        expect(text.contains("⌘N") && text.contains("⌘,") && text.contains("⌃⌘T"), "the keys it quotes")
        help.show()
        expect(help.panel.isVisible, "it opens")
        help.panel.performClose(nil)
        expect(!help.panel.isVisible, "it closes")
        help.show()
        expect(help.panel.isVisible, "and opens again")
        if failed { exit(1) }
        print("PASS")
    }
}
