import Foundation
import WebKit

/// Checks of the voice call's log (VoiceLog.swift; tests/test_voice_native.py compiles and runs
/// it): a page in a WKWebView that is never shown posts the messages loader.js sends, and the file
/// gets one line each with only the known keys; anything else is dropped; the file is bounded.
@main
enum VoiceLogCheck {
    static func expect(_ condition: Bool, _ message: String) {
        if !condition {
            FileHandle.standardError.write(Data("FAIL: \(message)\n".utf8))
            exit(1)
        }
    }

    static func main() {
        expect(VoiceLog.line(["event": "level", "gain": 1e100])?.contains("gain=") == true, "large finite telemetry is logged")
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("voice-log-check-\(getpid())")
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = directory.appendingPathComponent("voice.log")
        let log = VoiceLog(url: url)
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.userContentController.add(log, name: VoiceLog.name)
        let page = WKWebView(frame: NSRect(x: 0, y: 0, width: 200, height: 100), configuration: configuration)
        page.loadHTMLString("""
        <!doctype html><title>t</title><script>
        const post = (m) => window.webkit.messageHandlers.earendelVoice.postMessage(m);
        post({event: 'open', plain: false, label: 'Universal Audio Thunderbolt', channels: 1, rate: 44100, context: 48000});
        post({event: 'level', rms: -71.3, peak: -60, floor: -88.2, gain: 89.1, sent: -32.3, open: true, plain: true,
              dead: false, speaking: false, running: true, transcript: 'ciao Arc', note: 'x'});
        post({event: 'secret', rms: -1});
        post('no');
        post({event: 'stop', label: 'a\\nb"c'});
        post({event: 'dead', refused: false});
        post({event: 'out', what: 'rejected', name: 'NotAllowedError: x<y>', code: 0, volume: 1, ready: 4, muted: false, paused: true});
        post({event: 'out', what: 'whatever', name: 'n'});
        post({event: 'dead', refused: true});
        </script>
        """, baseURL: URL(string: "http://127.0.0.1:9/"))
        let deadline = Date().addingTimeInterval(20)
        var lines: [String] = []
        while Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            log.flush()
            lines = ((try? String(contentsOf: url, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
            if lines.last?.contains("dead refused=1") == true { break }
        }
        expect(lines.count == 7, "seven lines: \(lines)")
        let body = lines.map { String($0.dropFirst(24)) }
        expect(body[0] == "open channels=1 rate=44100 context=48000 plain=0 input=\"Universal Audio Thunderbolt\"", body[0])
        expect(body[1] == "level rms=-71.3 peak=-60 floor=-88.2 gain=89.1 sent=-32.3 plain=1 open=1 dead=0 speaking=0 running=1", body[1])
        expect(!lines.joined().contains("ciao") && !lines.joined().contains("secret"), "only the known keys")
        expect(body[2] == "stop input=\"abc\"", body[2])
        expect(body[3] == "dead refused=0", body[3])
        // Prova guidata 2026-11-27: «Read aloud» was silent and nothing said why. Arc's voice element
        // reports what WebKit did with each sentence; only a known event name and an error's name.
        expect(body[4] == "out code=0 volume=1 ready=4 muted=0 paused=1 what=rejected name=NotAllowedErrorxy", body[4])
        expect(body[5] == "out name=n", body[5])
        expect(lines[0].range(of: #"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} "#, options: .regularExpression) != nil, lines[0])

        // Bounded: past the limit the file moves to voice.log.1 and starts again.
        try? Data(repeating: 0x61, count: VoiceLog.limit + 1).write(to: url)
        log.append("x")
        log.flush()
        let size = ((try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? Int) ?? -1
        expect(size == 2, "a new file: \(size)")
        expect(FileManager.default.fileExists(atPath: url.path + ".1"), "the old one kept once")
        try? FileManager.default.removeItem(at: directory)
        print("ok")
    }
}
