import AVFoundation
import Foundation

/// Dictation for native text fields (Quick Entry): records the microphone while the person speaks,
/// sends the audio to the engine's `POST /v1/audio/transcriptions` (whisper.cpp on this Mac,
/// host/crates/engine/src/voice.rs) and hands back the text. It never sends anything to the chat:
/// the caller puts the text in its field.
enum DictationRequest {
    static let url = URL(string: "http://127.0.0.1:11434/v1/audio/transcriptions")!

    /// The multipart body the engine reads: the recording as `file`, and `language` when the
    /// caller knows it (whisper detects Italian or English by itself otherwise).
    static func body(audio: Data, filename: String, language: String?, boundary: String) -> Data {
        var body = Data()
        func text(_ s: String) { body.append(Data(s.utf8)) }
        if let language, !language.isEmpty {
            text("--\(boundary)\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n\(language)\r\n")
        }
        text("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\nContent-Type: application/octet-stream\r\n\r\n")
        body.append(audio)
        text("\r\n--\(boundary)--\r\n")
        return body
    }

    static func request(audio: Data, filename: String, language: String?) -> URLRequest {
        let boundary = "earendel-\(UUID().uuidString)"
        var request = URLRequest(url: url, timeoutInterval: 120)
        request.httpMethod = "POST"
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.httpBody = body(audio: audio, filename: filename, language: language, boundary: boundary)
        return request
    }

    /// The text of the engine's answer, or the message to show when it refused.
    static func text(status: Int, data: Data) -> Result<String, DictationError> {
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        if status == 200, let text = json?["text"] as? String {
            return .success(text.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        let message = ((json?["error"] as? [String: Any])?["message"] as? String) ?? L("Dettatura non riuscita.")
        return .failure(.engine(message))
    }

    /// Where dictated text goes in a field: after what is there, with one space between.
    static func insert(_ dictated: String, into current: String) -> String {
        guard !dictated.isEmpty else { return current }
        if current.isEmpty { return dictated }
        let separator = current.last?.isWhitespace == true ? "" : " "
        return current + separator + dictated
    }
}

enum DictationError: Error, Equatable {
    case microphoneDenied
    case engine(String)
    case recording(String)

    var message: String {
        switch self {
        case .microphoneDenied: return L("Earendel non può usare il microfono: consentilo in Impostazioni di Sistema → Privacy e sicurezza → Microfono.")
        case .engine(let message): return message
        case .recording(let message): return L("Registrazione non riuscita: \(message)")
        }
    }
}

/// One dictation at a time: `start()` records, `stop` transcribes.
final class Dictation {
    private let engine = AVAudioEngine()
    private var file: AVAudioFile?
    private var url: URL?
    private(set) var recording = false

    func start(completion: @escaping (DictationError?) -> Void) {
        AVCaptureDevice.requestAccess(for: .audio) { granted in
            DispatchQueue.main.async {
                guard granted else { return completion(.microphoneDenied) }
                do {
                    try self.begin()
                    completion(nil)
                } catch {
                    completion(.recording(error.localizedDescription))
                }
            }
        }
    }

    private func begin() throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("earendel-dictation-\(UUID().uuidString).wav")
        let file = try AVAudioFile(forWriting: url, settings: format.settings, commonFormat: format.commonFormat, interleaved: format.isInterleaved)
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { buffer, _ in
            try? file.write(from: buffer)
        }
        engine.prepare()
        try engine.start()
        self.file = file
        self.url = url
        recording = true
    }

    /// Stops recording and transcribes; `completion` runs on the main queue.
    func stop(language: String? = nil, completion: @escaping (Result<String, DictationError>) -> Void) {
        guard recording, let url else { return completion(.failure(.recording(L("nessuna registrazione")))) }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        recording = false
        file = nil
        self.url = nil
        let audio = (try? Data(contentsOf: url)) ?? Data()
        try? FileManager.default.removeItem(at: url)
        let request = DictationRequest.request(audio: audio, filename: "dictation.wav", language: language)
        URLSession.shared.dataTask(with: request) { data, response, error in
            let result: Result<String, DictationError>
            if let error {
                result = .failure(.engine(L("Il motore non risponde: \(error.localizedDescription)")))
            } else {
                result = DictationRequest.text(status: (response as? HTTPURLResponse)?.statusCode ?? 0, data: data ?? Data())
            }
            DispatchQueue.main.async { completion(result) }
        }.resume()
    }

    func cancel() {
        guard recording else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        recording = false
        file = nil
        if let url { try? FileManager.default.removeItem(at: url) }
        url = nil
    }
}
