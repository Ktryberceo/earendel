import AVFoundation
import Foundation

/// Impostazioni › Voce › Lettura ad alta voce: «Ascolta» reads one short sentence in the chosen
/// Kokoro voice, through the same engine route the chat's read-aloud uses (`POST /v1/audio/speech`,
/// host chat_server.rs AUDIO_TTS_*; engine voice.rs, which also keeps its memory rule and says why
/// it refused). It works whether or not «Leggi le risposte ad alta voce» is on.
enum VoicePreviewRequest {
    static let url = URL(string: "http://127.0.0.1:11434/v1/audio/speech")!

    /// The sample in the voice's own language (engine tts.rs kokoro_voice: Sara and Nicola Italian,
    /// Heart and Michael English), whatever the app's language.
    static func sentence(voice: String) -> String {
        ["af_heart", "am_michael"].contains(voice) ? "Hi, I'm Arc. This is how I read your answers." : "Ciao, sono Arc. Così leggo le tue risposte."  // i18n: keep, the voice's language
    }

    static func request(voice: String) -> URLRequest {
        var request = URLRequest(url: url, timeoutInterval: 120)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let body: [String: Any] = ["model": "earendel", "input": sentence(voice: voice), "voice": voice, "speed": 1.0]
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        return request
    }

    /// The WAV to play, or why there is none; status 0 is no answer at all.
    static func audio(status: Int, data: Data) -> Result<Data, VoicePreviewError> {
        if status == 0 { return .failure(.unreachable) }
        if status == 200, data.starts(with: Data("RIFF".utf8)) { return .success(data) }
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let message = ((json?["error"] as? [String: Any])?["message"] as? String) ?? VoicePreviewError.failed.message
        return .failure(.engine(message))
    }
}

enum VoicePreviewError: Error, Equatable {
    case unreachable
    case failed
    case engine(String)

    var message: String {
        switch self {
        case .unreachable: return L("Il motore vocale non risponde: riprova tra poco.")
        case .failed: return L("Anteprima della voce non riuscita.")
        case .engine(let message): return message
        }
    }
}

/// One sample at a time: `toggle` starts or stops it, `play` always starts the given voice.
final class VoicePreview {
    enum State: Equatable { case idle, loading, playing, failed(String) }

    private(set) var state: State = .idle { didSet { onChange?(state) } }
    var onChange: ((State) -> Void)?
    private let send: (URLRequest, @escaping (Int, Data) -> Void) -> Void
    private let playData: (Data, @escaping () -> Void) -> Bool
    private let stopPlayer: () -> Void
    /// Each sample's number: an answer or an ending from an older one changes nothing.
    private var turn = 0

    init(send: @escaping (URLRequest, @escaping (Int, Data) -> Void) -> Void = VoicePreview.urlSession,
         play: @escaping (Data, @escaping () -> Void) -> Bool,
         stop: @escaping () -> Void) {
        self.send = send
        self.playData = play
        self.stopPlayer = stop
    }

    /// The app's own player: AVAudioPlayer on the main thread.
    convenience init() {
        let player = PreviewPlayer()
        self.init(play: player.play, stop: player.stop)
    }

    static func urlSession(_ request: URLRequest, _ done: @escaping (Int, Data) -> Void) {
        URLSession.shared.dataTask(with: request) { data, response, _ in
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            DispatchQueue.main.async { done(status, data ?? Data()) }
        }.resume()
    }

    func toggle(voice: String) {
        if state == .loading || state == .playing { stop() } else { play(voice: voice) }
    }

    func play(voice: String) {
        stop()
        turn += 1
        let mine = turn
        state = .loading
        send(VoicePreviewRequest.request(voice: voice)) { [weak self] status, data in
            guard let self, self.turn == mine else { return }
            switch VoicePreviewRequest.audio(status: status, data: data) {
            case .success(let wav):
                let started = self.playData(wav) { [weak self] in
                    guard let self, self.turn == mine, self.state == .playing else { return }
                    self.state = .idle
                }
                self.state = started ? .playing : .failed(VoicePreviewError.failed.message)
            case .failure(let error):
                self.state = .failed(error.message)
            }
        }
    }

    func stop() {
        turn += 1
        if state == .playing { stopPlayer() }
        if state == .loading || state == .playing { state = .idle }
    }
}

/// Plays a WAV and says when it ended by itself.
private final class PreviewPlayer: NSObject, AVAudioPlayerDelegate {
    private var player: AVAudioPlayer?
    private var ended: (() -> Void)?

    func play(_ data: Data, _ ended: @escaping () -> Void) -> Bool {
        stop()
        guard let player = try? AVAudioPlayer(data: data) else { return false }
        player.delegate = self
        self.player = player
        self.ended = ended
        return player.play()
    }

    func stop() {
        player?.stop()
        player = nil
        ended = nil
    }

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        guard player === self.player else { return }
        let ended = self.ended
        self.player = nil
        self.ended = nil
        ended?()
    }
}
