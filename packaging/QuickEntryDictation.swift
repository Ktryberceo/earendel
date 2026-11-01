import AppKit

/// Quick Entry's microphone (`QuickEntryPanel.dictate`): the first press records, the second
/// transcribes on this Mac (Dictation.swift → the engine's whisper.cpp) and the panel adds the text
/// to its field. Nothing is sent: the person reads it and presses Invio.
final class QuickEntryDictation {
    static let shared = QuickEntryDictation()

    private let dictation = Dictation()
    private weak var button: NSButton?

    static func attach(to panel: QuickEntryPanel) {
        shared.button = panel.microphone
        panel.dictate = { done in shared.press(done) }
    }

    func press(_ done: @escaping (String) -> Void) {
        if dictation.recording {
            show(.transcribing)
            dictation.stop { [weak self] result in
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
            case .idle: return "Detta"
            case .recording: return "Sto ascoltando: premi di nuovo per scrivere il testo"
            case .transcribing: return "Trascrivo…"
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
