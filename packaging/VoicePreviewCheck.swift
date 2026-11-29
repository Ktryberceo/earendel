import Foundation

/// Checks of the voice preview (VoicePreview.swift; tests/test_voice_native.py compiles and runs it):
/// the request the «Ascolta» button sends to the engine, the sentence in the voice's own language,
/// the engine's answers, and the button's states with the network and the player replaced.
@main
enum VoicePreviewCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        // The same engine route and body Open WebUI's read-aloud uses (host chat_server.rs AUDIO_TTS_*).
        let request = VoicePreviewRequest.request(voice: "im_nicola")
        // The engine's address (EngineAddress: EARENDEL_ENGINE_PORT, else the recorded port, else the default).
        expect(request.url?.absoluteString == "http://127.0.0.1:\(EngineAddress.port)/v1/audio/speech", "\(request.url!)")
        expect(request.httpMethod == "POST" && request.value(forHTTPHeaderField: "Content-Type") == "application/json", "POST JSON")
        let body = try! JSONSerialization.jsonObject(with: request.httpBody!) as! [String: Any]
        expect(body["voice"] as? String == "im_nicola" && body["model"] as? String == "earendel" && body["speed"] as? Double == 1,
               "body: \(body)")
        expect(body["input"] as? String == "Ciao, sono Arc. Così leggo le tue risposte.", "Italian voice, Italian sentence")
        for id in ["it", "im_nicola"] { expect(VoicePreviewRequest.sentence(voice: id).hasPrefix("Ciao"), id) }
        for id in ["af_heart", "am_michael"] {
            expect(VoicePreviewRequest.sentence(voice: id) == "Hi, I'm Arc. This is how I read your answers.", id)
        }
        // Every voice in the popup has a sentence it can say.
        for voice in VoiceSettings.voices { expect(!VoicePreviewRequest.sentence(voice: voice.id).isEmpty, voice.id) }

        // The engine's answers: audio, its own message (the memory rule, engine voice.rs), or ours.
        let wav = Data("RIFF....WAVE".utf8)
        expect(VoicePreviewRequest.audio(status: 200, data: wav) == .success(wav), "audio")
        let full = Data(#"{"error": {"message": "Arc non riesce a parlare adesso: la memoria del Mac è piena."}}"#.utf8)
        expect(VoicePreviewRequest.audio(status: 503, data: full) == .failure(.engine("Arc non riesce a parlare adesso: la memoria del Mac è piena.")), "memory")
        expect(VoicePreviewRequest.audio(status: 200, data: Data("x".utf8)) == .failure(.engine(VoicePreviewError.failed.message)), "not audio")
        expect(VoicePreviewRequest.audio(status: 0, data: Data()) == .failure(.unreachable), "no engine")
        expect(VoicePreviewError.unreachable.message.contains("motore vocale"), VoicePreviewError.unreachable.message)

        // The button: loading → playing → stopped by a second press; a failure says why.
        var sent: [URLRequest] = []
        var answer: ((Int, Data) -> Void)?
        var played: [Data] = []
        var stopped = 0
        var finish: (() -> Void)?
        var states: [VoicePreview.State] = []
        let preview = VoicePreview(send: { request, done in sent.append(request); answer = done },
                                   play: { data, ended in played.append(data); finish = ended; return true },
                                   stop: { stopped += 1 })
        preview.onChange = { states.append($0) }
        preview.toggle(voice: "af_heart")
        expect(preview.state == .loading && sent.count == 1, "loading")
        answer?(200, wav)
        expect(preview.state == .playing && played == [wav], "playing")
        preview.toggle(voice: "af_heart")
        expect(preview.state == .idle && stopped == 1 && sent.count == 1, "a second press stops")
        finish?()
        expect(states.last == .idle, "an old ending changes nothing")

        // A press while loading cancels; the late answer is not played.
        preview.toggle(voice: "it")
        preview.toggle(voice: "it")
        answer?(200, wav)
        expect(preview.state == .idle && played.count == 1, "cancelled while loading")

        // Another voice while one plays: the new one starts (the popup's own preview).
        preview.play(voice: "it")
        answer?(200, wav)
        preview.play(voice: "im_nicola")
        expect(preview.state == .loading && stopped >= 2, "the old sample stops")
        answer?(503, full)
        expect(preview.state == .failed("Arc non riesce a parlare adesso: la memoria del Mac è piena."), "the engine's reason: \(preview.state)")

        // The sample ends by itself.
        preview.play(voice: "it")
        answer?(200, wav)
        finish?()
        expect(preview.state == .idle, "ended")
        print("ok")
    }
}
