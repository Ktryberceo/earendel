import Foundation

@main
enum DictationCheck {
    static func main() {
        // The body the engine's multipart reader takes: language first when given, then the file.
        let audio = Data([0x52, 0x49, 0x46, 0x46, 0x00, 0x0D, 0x0A])
        let body = DictationRequest.body(audio: audio, filename: "dictation.wav", language: "it", boundary: "B")
        let text = String(decoding: body, as: UTF8.self)
        assert(text.hasPrefix("--B\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\nit\r\n"))
        assert(text.contains("name=\"file\"; filename=\"dictation.wav\""))
        assert(text.hasSuffix("\r\n--B--\r\n"))
        assert(body.range(of: audio) != nil, "the audio goes as it is, bytes included")
        let auto = String(decoding: DictationRequest.body(audio: audio, filename: "a.wav", language: nil, boundary: "B"), as: UTF8.self)
        assert(!auto.contains("name=\"language\""), "no language: whisper detects it")

        let request = DictationRequest.request(audio: audio, filename: "a.wav", language: nil)
        // The engine's address (EngineAddress: EARENDEL_ENGINE_PORT, else the recorded port, else the default).
        assert(request.url?.absoluteString == "http://127.0.0.1:\(EngineAddress.port)/v1/audio/transcriptions")
        assert(request.httpMethod == "POST")
        assert(request.value(forHTTPHeaderField: "Content-Type")?.hasPrefix("multipart/form-data; boundary=") == true)

        // The engine's answers.
        assert(DictationRequest.text(status: 200, data: Data(#"{"text": " ciao a tutti "}"#.utf8)) == .success("ciao a tutti"))
        assert(DictationRequest.text(status: 503, data: Data(#"{"error": {"message": "Memoria del Mac insufficiente"}}"#.utf8)) == .failure(.engine("Memoria del Mac insufficiente")))
        assert(DictationRequest.text(status: 502, data: Data("x".utf8)) == .failure(.engine("Dettatura non riuscita.")))

        // The text joins what is already in the field; nothing is sent.
        assert(DictationRequest.insert("ciao", into: "") == "ciao")
        assert(DictationRequest.insert("ciao", into: "Scrivi") == "Scrivi ciao")
        assert(DictationRequest.insert("ciao", into: "Scrivi ") == "Scrivi ciao")
        assert(DictationRequest.insert("", into: "Scrivi") == "Scrivi")
        assert(DictationError.microphoneDenied.message.contains("Microfono"))

        print("ok")
    }
}
