import AppKit

/// Quick Entry's microphone (`QuickEntryPanel.dictate`): the first press records, the second
/// transcribes on this Mac (Dictation.swift → the engine's whisper.cpp) and the panel adds the text
/// to its field. Nothing is sent: the person reads it and presses Invio.
final class QuickEntryDictation {
    static let shared = QuickEntryDictation()

    private let dictation = Dictation()
    private weak var button: NSButton?

    /// Impostazioni › Voce › Dettatura off hides the microphone and its key.
    static func attach(to panel: QuickEntryPanel, defaults: UserDefaults = .standard) {
        shared.button = panel.microphone
        VoiceSettings.register(defaults)
        guard defaults.bool(forKey: VoiceSettings.dictationKey) else {
            panel.dictate = nil
            panel.window.onDictationKey = nil
            return
        }
        panel.dictate = { done in shared.press(done) }
        panel.window.onDictationKey = { [weak panel] in panel?.dictatePressed(nil) }
    }

    private var limit: Timer?

    func press(_ done: @escaping (String) -> Void) {
        if dictation.recording {
            limit?.invalidate()
            limit = nil
            show(.transcribing)
            // Impostazioni › Voce: the language whisper is told (nil: it recognises it).
            dictation.stop(language: VoiceSettings.language()) { [weak self] result in
                switch result {
                case .success(let text):
                    self?.show(.idle)
                    done(text)
                case .failure(let error):
                    self?.show(.failed(error.message))
                }
            }
        } else {
            dictation.start { [weak self] error in
                if let error {
                    self?.show(.failed(error.message))
                } else {
                    self?.show(.recording)
                    // Impostazioni › Voce › Durata massima: the recording stops and is written by itself.
                    if let seconds = VoiceSettings.maxSeconds() {
                        self?.limit = Timer.scheduledTimer(withTimeInterval: TimeInterval(seconds), repeats: false) { [weak self] _ in
                            guard let self, self.dictation.recording else { return }
                            self.press(done)
                        }
                    }
                }
            }
        }
    }

    enum State: Equatable {
        case idle, recording, transcribing
        case failed(String)

        var symbol: String {
            switch self {
            case .recording: return "mic.fill"
            case .transcribing: return "ellipsis"
            case .idle, .failed: return "mic"
            }
        }

        var tooltip: String {
            switch self {
            case .idle: return L("Detta")
            case .recording: return L("Sto ascoltando: premi di nuovo per scrivere il testo")
            case .transcribing: return L("Trascrivo…")
            case .failed(let message): return message
            }
        }
    }

    private func show(_ state: State) {
        guard let button else { return }
        button.image = NSImage(systemSymbolName: state.symbol, accessibilityDescription: state.tooltip)
        button.contentTintColor = state == .recording ? .systemRed : nil
        button.toolTip = state.tooltip
        button.setAccessibilityLabel(state.tooltip)
        if case .failed = state {
            NSSound.beep()
        }
    }
}
