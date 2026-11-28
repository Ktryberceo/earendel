"""H-030 (live, final28p): after «Termina» and ⌘N, voice.log had no «stop»: the page's microphone
wrapper (packaging/loader.js) closed the microphone only when Open WebUI stopped that very track.
It now also stops every open microphone when the page leaves the chat (⌘N, another session) or is
hidden, and logs «stop» once. Run in Node with stub audio objects."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = '(function () {\n  if (typeof navigator === "undefined" || !navigator.mediaDevices'
END = '\n// Voice orb'

HARNESS = r"""
var events = [], rawStopped = 0, listeners = {}, intervals = [];
global.setInterval = function (f) { intervals.push(f); return intervals.length; };
global.clearInterval = function () {};
function track() { return {stop: function () { rawStopped++; }, getSettings: function () { return {}; }, label: "mic"}; }
var raw = {getTracks: function () { return [this.t]; }, getAudioTracks: function () { return [this.t]; }, t: track()};
function node() { return {connect: function () {}, disconnect: function () {}, gain: {value: 0, setTargetAtTime: function () {}}, delayTime: {value: 0}}; }
var out = {stop: function () {}};
global.window = {webkit: {messageHandlers: {earendelVoice: {postMessage: function (m) { events.push(m.event); }}}},
  addEventListener: function (name, f) { (listeners[name] = listeners[name] || []).push(f); },
  AudioContext: function () {
    this.state = "running"; this.sampleRate = 48000; this.currentTime = 0;
    this.createAnalyser = function () { var n = node(); n.getFloatTimeDomainData = function () {}; return n; };
    this.createDelay = node; this.createGain = node;
    this.createMediaStreamSource = node;
    this.createMediaStreamDestination = function () { return {stream: {getAudioTracks: function () { return [out]; }}}; };
  }};
global.location = {pathname: "/"};
global.history = {pushState: function (s, t, url) { location.pathname = url; }, replaceState: function (s, t, url) { location.pathname = url; }};
Object.defineProperty(globalThis, "navigator", {configurable: true, value: {mediaDevices: {getUserMedia: function () { return Promise.resolve(raw); }}}});
global.document = {getElementById: function () { return null; }};
__VOICE__
navigator.mediaDevices.getUserMedia({audio: true}).then(function () {
  // The call's first question saves the new chat: «/» becomes «/c/one», the same chat.
  history.replaceState({}, "", "/c/one");
  var saved = rawStopped;
  history.pushState({}, "", "/c/one");
  var before = rawStopped;
  var closed = window.__earendelVoice.state.closed;
  history.pushState({}, "", "/");
  var after = rawStopped;
  var closedAfter = window.__earendelVoice.state.closed;
  (listeners.pagehide || []).forEach(function (f) { f(); });
  console.log(JSON.stringify({saved: saved, closed: closed, closedAfter: closedAfter, before: before, after: after, stops: events.filter(function (e) { return e === "stop"; }).length,
                              pagehide: (listeners.pagehide || []).length}));
});
"""


@unittest.skipUnless(shutil.which('node'), 'node missing')
class VoiceStops(unittest.TestCase):
    def test_leaving_the_chat_stops_an_open_microphone_once(self):
        loader = (ROOT / 'packaging/loader.js').read_text()
        start = loader.index(START)
        end = loader.index(END, start)
        ran = subprocess.run(['node', '-e', HARNESS.replace('__VOICE__', loader[start:end])], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        got = json.loads(ran.stdout.strip().splitlines()[-1])
        # Defect 13 (prova guidata 2026-11-28): the call's first question in a new chat moved «/» to
        # «/c/<id>» and this rule closed the call's microphone; Open WebUI kept listening on a dead track.
        self.assertEqual(got['saved'], 0, 'a new chat saved under its id keeps the call\'s microphone')
        self.assertFalse(got['closed'])
        self.assertTrue(got['closedAfter'], 'a microphone closed under the call is said, not «Listening…»')
        self.assertEqual(got['before'], 0, 'the same chat keeps its microphone')
        self.assertGreaterEqual(got['after'], 1, 'another chat closes it')
        self.assertEqual(got['stops'], 1, 'one «stop» in voice.log')
        self.assertGreaterEqual(got['pagehide'], 1, 'a hidden page closes it too')


if __name__ == '__main__':
    unittest.main()
