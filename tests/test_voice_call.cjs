// The voice conversation's microphone and orb (loader.js "Voice conversation microphone", "Voice
// orb"). Final28c live: Open WebUI's call listened forever and never answered. WebKit captured the
// founder's Universal Audio interface through Apple's voice processing (echoCancellation), which
// handed the page digital silence (uplink rms −119.8 dB): Open WebUI never heard a word, so no
// transcription request ever left the page. Fakes stand in for WebKit's media and Web Audio objects;
// no microphone, no model.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync('packaging/loader.js', 'utf8');
const start = source.indexOf('// Voice conversation microphone');
const end = source.indexOf('// The ⓘ under an answer');
assert.ok(start > 0 && end > start, 'the voice sections exist, before the usage tooltip');
const code = source.slice(start, end);

// A microphone whose samples are `level()` (a constant amplitude), with tracks that record stop().
function microphone(level) {
  const track = {stopped: false, label: 'Universal Audio Thunderbolt', stop() { this.stopped = true; },
    getSettings: () => ({sampleRate: 44100, channelCount: 1, echoCancellation: false})};
  return {level, tracks: [track], getTracks() { return this.tracks; }, getAudioTracks() { return this.tracks; }};
}

function page({levels, reduceMotion = false}) {
  const asked = [];
  const clock = {now: 0};
  const mics = [];
  const timers = [];
  let streams = levels.slice();
  const element = {paused: true, muted: false, volume: 1, readyState: 0, error: null, listeners: {}, plays: 0,
    addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); },
    fire(name) { (this.listeners[name] || []).forEach((fn) => fn()); },
    play() { this.plays++; return this.playResult || Promise.resolve(); }};
  class AudioContext {
    constructor() { this.state = 'running'; this.currentTime = 0; this.destination = {}; }
    resume() { this.state = 'running'; }
    createMediaStreamSource(stream) { return {stream, connect(node) { node.input = stream; }, disconnect() {}}; }
    createMediaElementSource() { throw new Error('Arc\'s voice is never routed through Web Audio'); }
    createAnalyser() {
      return {fftSize: 2048, connect() {}, getFloatTimeDomainData(buffer) {
        const v = this.input ? this.input.level() : 0;
        for (let i = 0; i < buffer.length; i++) buffer[i] = i % 2 ? v : -v;
      }};
    }
    createDelay() { return {delayTime: {value: 0}, connect() {}}; }
    createGain() {
      const gain = {value: 0, setTargetAtTime(v) { this.value = v; }};
      return {gain, connect() {}};
    }
    createMediaStreamDestination() {
      const track = {stopped: false, stop() { this.stopped = true; }};
      return {stream: {out: true, getTracks: () => [track], getAudioTracks: () => [track]}};
    }
  }
  const gains = [];
  const RealGain = AudioContext.prototype.createGain;
  AudioContext.prototype.createGain = function () { const g = RealGain.call(this); gains.push(g.gain); return g; };
  const mediaDevices = {
    getUserMedia(constraints) {
      asked.push(JSON.parse(JSON.stringify(constraints)));
      const level = streams.length > 1 ? streams.shift() : streams[0];
      const mic = microphone(typeof level === 'function' ? () => level(clock.now) : () => level);
      mics.push(mic);
      return Promise.resolve(mic);
    }
  };
  const document = {
    hidden: false, head: {appendChild() {}}, documentElement: {},
    getElementById: (id) => (id === 'audioElement' ? element : null),
    querySelector: () => null, addEventListener() {},
    createElement: () => ({style: {}, classList: {add() {}}, setAttribute() {}, appendChild() {}})
  };
  const posted = [];
  const window = {AudioContext, matchMedia: () => ({matches: reduceMotion}),
    webkit: {messageHandlers: {earendelVoice: {postMessage(body) { posted.push(JSON.parse(JSON.stringify(body))); }}}}};
  const context = {
    window, document, navigator: {mediaDevices}, Float32Array, Promise, Math, Object, JSON, encodeURIComponent,
    performance: {now: () => clock.now}, MutationObserver: undefined,
    setInterval(fn) { timers.push(fn); return timers.length; }, clearInterval(id) { timers[id - 1] = null; },
    setTimeout, requestAnimationFrame() { return 1; }, cancelAnimationFrame() {}
  };
  vm.runInNewContext(code, context);
  return {window, mediaDevices, asked, mics, element, gains, posted, clock,
    tick(n = 1, ms = 50) { for (let i = 0; i < n; i++) { clock.now += ms; timers.forEach((fn) => fn && fn()); } }};
}

const CALL = {audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}};
const flush = () => new Promise((resolve) => setImmediate(resolve));

test('a dead stream under voice processing is asked for again without it (final28c, UAD interface)', async () => {
  const p = page({levels: [0, 0.05]});
  const stream = await p.mediaDevices.getUserMedia(CALL);
  assert.ok(stream.out, 'Open WebUI gets the stream made by the page');
  p.tick(80); // 4 s of digital silence
  await flush();
  assert.equal(p.mics[0].tracks[0].stopped, true, 'the dead capture is stopped first');
  assert.equal(p.asked.length, 2, 'asked a second time');
  assert.deepEqual(p.asked[1].audio, {echoCancellation: false, noiseSuppression: false, autoGainControl: false});
  const voice = p.window.__earendelVoice.state;
  assert.equal(voice.plain, true);
  p.tick(2);
  assert.ok(voice.mic > 0.04, `the new stream is heard: ${voice.mic}`);
  assert.equal(voice.dead, false);
});

test('a live microphone keeps the voice processing', async () => {
  const p = page({levels: [0.02]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(60);
  await flush();
  assert.equal(p.asked.length, 1);
  assert.equal(p.window.__earendelVoice.state.plain, false);
});

test('dead even without the processing: the page says so instead of listening forever', async () => {
  const p = page({levels: [0, 0]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(80);
  await flush();
  p.tick(80);
  assert.equal(p.asked.length, 2, 'only one more try');
  assert.equal(p.window.__earendelVoice.state.dead, true);
});

test('the gate gives zeros over a steady noise and passes a voice', () => {
  const {gate} = page({levels: [0.01]}).window.__earendelVoice;
  const s = {};
  // Fans: −45 dBFS steady. Within a few seconds the floor reaches it and the gate closes.
  for (let i = 0; i < 100; i++) gate(s, 0.0056, 0.05);
  assert.equal(s.open, false, `closed over steady noise (floor ${s.floor})`);
  assert.equal(gate(s, 0.06, 0.05), true, 'a voice 20 dB over the noise opens it');
  for (let i = 0; i < 5; i++) gate(s, 0.0056, 0.05);
  assert.equal(s.open, true, 'held between syllables');
  for (let i = 0; i < 20; i++) gate(s, 0.0056, 0.05);
  assert.equal(s.open, false, 'closed after the hold, so Open WebUI hears its 2 s of silence');
  const quiet = {};
  for (let i = 0; i < 20; i++) gate(quiet, 0.0004, 0.05);
  assert.equal(gate(quiet, 0.0009, 0.05), false, 'below −60 dBFS is never a voice');
});

test('stopping the stream releases the microphone', async () => {
  const p = page({levels: [0.02]});
  const stream = await p.mediaDevices.getUserMedia(CALL);
  stream.getAudioTracks()[0].stop();
  p.tick(1);
  assert.equal(p.mics[0].tracks[0].stopped, true, 'the real microphone track stops with it');
  assert.equal(stream.getAudioTracks()[0].stopped, true);
  assert.equal(p.window.__earendelVoice.state.live, false);
});

test('without voice processing the microphone is closed while Arc speaks', async () => {
  const p = page({levels: [0, 0.05]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(80);
  await flush();
  p.tick(5);
  const valve = p.gains[0];
  assert.equal(valve.value, 1, 'open on the voice');
  p.element.paused = false; // Arc speaks
  p.tick(2);
  assert.equal(p.window.__earendelVoice.state.speaking, true);
  assert.equal(valve.value, 0, 'closed: Arc does not hear itself');
  assert.equal(p.window.__earendelVoice.state.mic, 0);
});

test('video requests are left alone', async () => {
  const p = page({levels: [0]});
  const stream = await p.mediaDevices.getUserMedia({video: true});
  assert.equal(stream.out, undefined);
  p.tick(80);
  assert.equal(p.asked.length, 1);
});

test('the orb shows what the call does', () => {
  const {orbState} = page({levels: [0]}).window.__earendelOrb;
  assert.equal(orbState(false, {live: true}), 'listening');
  assert.equal(orbState(false, {live: true, dead: true}), 'idle');
  assert.equal(orbState(true, {live: true}), 'thinking');
  assert.equal(orbState(true, {live: true, speaking: true}), 'speaking');
  assert.equal(orbState(false, {}), 'idle');
});

test('every orb state is a target of the same ring, so a change is a transformation', () => {
  const {targets} = page({levels: [0]}).window.__earendelOrb;
  const keys = Object.keys(targets.idle).sort();
  for (const state of ['idle', 'listening', 'thinking', 'speaking']) {
    assert.deepEqual(Object.keys(targets[state]).sort(), keys, state);
  }
  assert.ok(targets.speaking.warm > targets.listening.warm, 'speaking is warmer');
  assert.ok(targets.thinking.violet > targets.idle.violet, 'thinking turns violet');
  assert.ok(targets.listening.tilt < targets.idle.tilt, 'listening faces the person');
});

test('the orb eases into a new state without overshooting', () => {
  const {spring} = page({levels: [0]}).window.__earendelOrb;
  let s = {value: 0, velocity: 0};
  let peak = 0;
  for (let i = 0; i < 300; i++) { s = spring(s.value, s.velocity, 1, 1 / 30); peak = Math.max(peak, s.value); }
  assert.ok(peak <= 1 + 1e-6, `peak ${peak}`);
  assert.ok(Math.abs(s.value - 1) < 0.01, `settles near the goal: ${s.value}`);
  const first = spring(0, 0, 1, 1 / 30).value;
  assert.ok(first < 0.01, `no jump on the first frame: ${first}`);
});

test('the voice envelope rises fast and falls slowly', () => {
  const {envelope} = page({levels: [0]}).window.__earendelOrb;
  let env = 0;
  for (let i = 0; i < 3; i++) env = envelope(env, 1, 1 / 30); // 100 ms of voice
  assert.ok(env > 0.9, `attack: ${env}`);
  for (let i = 0; i < 3; i++) env = envelope(env, 0, 1 / 30); // 100 ms of silence
  assert.ok(env > 0.65, `release: ${env}`);
});

test('the dead-microphone note is in English too', () => {
  const table = fs.readFileSync('packaging/en.lproj/Loader.strings', 'utf8');
  assert.match(table, /"Il microfono non manda suono: scegli l'ingresso giusto in Impostazioni di Sistema › Suono\." = "/);
});

test('timers slowed to once a second (a covered window) count real time', async () => {
  const p = page({levels: [0, 0.05]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(4, 1000); // four ticks, four seconds
  await flush();
  assert.equal(p.asked.length, 2, 'the dead stream is noticed after 3.5 s of real time, not 70 ticks');
});

test("Arc's loudness comes from the sentence's own samples, 20 values a second", () => {
  const {envelopeOf} = page({levels: [0]}).window.__earendelVoice;
  const data = new Float32Array(48000);
  for (let i = 24000; i < 48000; i++) data[i] = i % 2 ? 0.3 : -0.3;
  const out = envelopeOf(data, 48000);
  assert.equal(out.length, 20);
  assert.equal(out[0], 0);
  assert.ok(Math.abs(out[15] - 0.3) < 1e-6, String(out[15]));
});

// final28e live (2026-11-03 12:38–12:40): three calls, no transcription. Apple's voice processing
// took 2.2 s to start (12:38:51.727 → 53.978) and the page gave up on it after 1.5 s; the plain
// capture then ran 35 s on the Universal Audio interface and Open WebUI never heard a word. Without
// autoGainControl a preamp at low gain gives a voice far under the −60 dBFS the gate asked for and
// the −55 dB Open WebUI listens for.
const heard = (p) => p.window.__earendelVoice.state.mic * p.gains[1].value * p.gains[0].value;

test('without voice processing a quiet microphone is lifted to where Open WebUI hears it', async () => {
  // Plain stream: a quiet room (−90 dBFS) for 3 s, then a voice at −70 dBFS.
  const p = page({levels: [0, (now) => (now <= 7000 ? 3e-5 : 3e-4)]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(80);
  await flush();
  assert.equal(p.window.__earendelVoice.state.plain, true);
  p.tick(60); // the room
  assert.equal(p.gains[0].value, 0, 'the room stays out');
  p.tick(6); // the voice
  assert.equal(p.gains[0].value, 1, 'a voice 20 dB over the room opens the gate');
  assert.ok(heard(p) > 0.03, `Open WebUI gets the voice at ${(20 * Math.log10(heard(p))).toFixed(1)} dBFS`);
});

test("Apple's voice processing gets time to start before the stream is called dead", async () => {
  const p = page({levels: [(now) => (now < 2500 ? 0 : 0.02)]});
  await p.mediaDevices.getUserMedia(CALL);
  p.tick(60); // 3 s
  await flush();
  assert.equal(p.asked.length, 1, 'still the processed stream');
  assert.equal(p.window.__earendelVoice.state.plain, false);
});

test('once the processed stream was dead, the next call asks for the plain microphone at once', async () => {
  const p = page({levels: [0, 0.05]});
  const first = await p.mediaDevices.getUserMedia(CALL);
  p.tick(80);
  await flush();
  first.getAudioTracks()[0].stop();
  await p.mediaDevices.getUserMedia(CALL);
  assert.equal(p.asked.length, 3);
  assert.deepEqual(p.asked[2].audio, {echoCancellation: false, noiseSuppression: false, autoGainControl: false});
  assert.equal(p.window.__earendelVoice.state.plain, true);
});

test('the page sends the microphone numbers to the app, once a second, numbers only', async () => {
  const p = page({levels: [0, 0.05]});
  const stream = await p.mediaDevices.getUserMedia(CALL);
  p.tick(80);
  await flush();
  p.tick(40);
  stream.getAudioTracks()[0].stop();
  const events = p.posted.map((m) => m.event);
  assert.equal(events[0], 'open');
  assert.equal(p.posted[0].plain, false);
  assert.ok(events.includes('retry'), events.join(' '));
  assert.equal(events[events.length - 1], 'stop');
  const levels = p.posted.filter((m) => m.event === 'level');
  assert.ok(levels.length >= 5 && levels.length <= 7, `once a second over 6 s: ${levels.length}`);
  const last = levels[levels.length - 1];
  assert.ok(Math.abs(last.rms - -26) < 0.5, `rms in dBFS: ${last.rms}`);
  for (const key of ['rms', 'peak', 'floor', 'gain']) assert.equal(typeof last[key], 'number', key);
  for (const key of ['open', 'plain', 'dead', 'speaking']) assert.equal(typeof last[key], 'boolean', key);
  const opened = p.posted.filter((m) => m.event === 'open');
  assert.equal(opened[1].label, 'Universal Audio Thunderbolt', 'which input the stream came from');
  assert.equal(opened[1].channels, 1);
});

// Prova guidata 2026-11-27: «Read aloud» under an answer was silent after the microphone had been
// used, while the host served every sentence; nothing in any log said what WebKit did with it. Arc's
// voice element now reports each sentence's fate to voice.log, from the page's start, before any call.
test("Arc's voice element reports what WebKit did with each sentence, without a call", async () => {
  const p = page({levels: [0.02]});
  p.element.readyState = 4;
  p.element.play();
  p.element.fire('playing');
  p.element.fire('ended');
  p.element.error = {code: 4};
  p.element.fire('error');
  p.element.playResult = Promise.reject(Object.assign(new Error('no'), {name: 'NotAllowedError'}));
  p.element.play().catch(() => {});
  await flush();
  const out = p.posted.filter((m) => m.event === 'out');
  assert.deepEqual(out.map((m) => m.what), ['play', 'playing', 'ended', 'error', 'play', 'rejected']);
  assert.equal(p.element.plays, 2, 'the page still plays through the element');
  assert.equal(out[3].code, 4);
  assert.equal(out[5].name, 'NotAllowedError');
  assert.equal(out[1].volume, 1);
  assert.equal(out[1].muted, false);
  assert.equal(out[1].ready, 4);
  assert.equal(p.asked.length, 0, 'no microphone was asked for');
});
