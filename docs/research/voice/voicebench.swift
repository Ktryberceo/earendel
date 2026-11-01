// Measurement tool for the voice comparison (not shipped).
//   voicebench install <locale>
//   voicebench stt <manifest.jsonl> <locale> speech|dictation   -> JSON lines {id, text, ms}
//   voicebench tts <sentences.jsonl> <voice-identifier> <outdir> -> JSON lines {i, first_ms, total_ms, audio_s}
import AVFoundation
import Foundation
import Speech

func emit(_ obj: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}

func ms(since start: DispatchTime) -> Double {
    Double(DispatchTime.now().uptimeNanoseconds - start.uptimeNanoseconds) / 1e6
}

@available(macOS 26.0, *)
func module(_ kind: String, _ locale: Locale) -> any SpeechModule {
    kind == "dictation"
        ? DictationTranscriber(locale: locale, preset: .shortDictation)
        : SpeechTranscriber(locale: locale, preset: .transcription)
}

@available(macOS 26.0, *)
func install(_ locale: Locale) async throws {
    for kind in ["speech", "dictation"] {
        let m = module(kind, locale)
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [m]) {
            let start = DispatchTime.now()
            try await request.downloadAndInstall()
            emit(["installed": kind, "locale": locale.identifier, "ms": ms(since: start)])
        } else {
            emit(["installed": kind, "locale": locale.identifier, "already": true])
        }
    }
}

@available(macOS 26.0, *)
func transcribe(_ url: URL, _ kind: String, _ locale: Locale) async throws -> String {
    let file = try AVAudioFile(forReading: url)
    if kind == "dictation" {
        let t = DictationTranscriber(locale: locale, preset: .shortDictation)
        let analyzer = SpeechAnalyzer(modules: [t])
        async let text: String = t.results.reduce("") { $0 + String($1.text.characters) }
        try await analyzer.start(inputAudioFile: file, finishAfterFile: true)
        return try await text
    }
    let t = SpeechTranscriber(locale: locale, preset: .transcription)
    let analyzer = SpeechAnalyzer(modules: [t])
    async let text: String = t.results.reduce("") { $0 + String($1.text.characters) }
    try await analyzer.start(inputAudioFile: file, finishAfterFile: true)
    return try await text
}

final class Collector: NSObject, AVSpeechSynthesizerDelegate {}

func synthesize(_ text: String, voice: AVSpeechSynthesisVoice, to url: URL) async throws -> (Double, Double, Double) {
    let synth = AVSpeechSynthesizer()
    let utterance = AVSpeechUtterance(string: text)
    utterance.voice = voice
    let start = DispatchTime.now()
    var first: Double = -1
    var file: AVAudioFile?
    var frames: AVAudioFramePosition = 0
    var rate: Double = 22050
    await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
        var finished = false
        synth.write(utterance) { buffer in
            guard let pcm = buffer as? AVAudioPCMBuffer else { return }
            if pcm.frameLength == 0 {
                if !finished { finished = true; done.resume() }
                return
            }
            if first < 0 { first = ms(since: start) }
            if file == nil {
                rate = pcm.format.sampleRate
                file = try? AVAudioFile(forWriting: url, settings: pcm.format.settings, commonFormat: pcm.format.commonFormat, interleaved: pcm.format.isInterleaved)
            }
            try? file?.write(from: pcm)
            frames += AVAudioFramePosition(pcm.frameLength)
        }
    }
    return (first, ms(since: start), Double(frames) / rate)
}

@main
struct VoiceBench {
    static func main() async throws {
        let args = CommandLine.arguments
        guard args.count >= 3 else { print("usage: see source"); exit(2) }
        switch args[1] {
        case "voices":
            for v in AVSpeechSynthesisVoice.speechVoices() where v.language.hasPrefix(args[2]) && v.quality != .default {
                print(v.identifier)
            }
        case "install":
            guard #available(macOS 26.0, *) else { exit(3) }
            try await install(Locale(identifier: args[2]))
        case "stt":
            guard #available(macOS 26.0, *) else { exit(3) }
            let locale = Locale(identifier: args[3])
            let lines = try String(contentsOfFile: args[2], encoding: .utf8).split(separator: "\n")
            for line in lines {
                let row = try JSONSerialization.jsonObject(with: Data(line.utf8)) as! [String: Any]
                let start = DispatchTime.now()
                let text = try await transcribe(URL(fileURLWithPath: row["wav"] as! String), args[4], locale)
                emit(["id": row["id"]!, "text": text, "ms": ms(since: start), "seconds": row["seconds"]!])
            }
        case "tts":
            guard let voice = AVSpeechSynthesisVoice(identifier: args[3]) else { print("no voice \(args[3])"); exit(4) }
            let out = URL(fileURLWithPath: args[4])
            try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
            let lines = try String(contentsOfFile: args[2], encoding: .utf8).split(separator: "\n")
            for (i, line) in lines.enumerated() {
                let row = try JSONSerialization.jsonObject(with: Data(line.utf8)) as! [String: Any]
                let (first, total, seconds) = try await synthesize(row["text"] as! String, voice: voice, to: out.appendingPathComponent("\(i).caf"))
                emit(["i": i, "first_ms": first, "total_ms": total, "audio_s": seconds])
            }
        default:
            exit(2)
        }
    }
}
