import AppKit

@main
enum QuickEntryDictationCheck {
    static func main() {
        _ = NSApplication.shared
        // The microphone appears once dictation is attached, and its press reaches the dictation.
        let panel = QuickEntryPanel()
        assert(panel.microphone.isHidden, "no dictation, no microphone")
        QuickEntryDictation.attach(to: panel)
        assert(!panel.microphone.isHidden)
        assert(panel.dictate != nil)

        // What the button says in each state.
        assert(QuickEntryDictation.State.idle.symbol == "mic")
        assert(QuickEntryDictation.State.recording.symbol == "mic.fill")
        assert(QuickEntryDictation.State.recording.tooltip.contains("premi di nuovo"))
        assert(QuickEntryDictation.State.failed("Memoria del Mac insufficiente").tooltip == "Memoria del Mac insufficiente")
        print("ok")
    }
}
