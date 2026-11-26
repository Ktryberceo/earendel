//! Dictation and voice conversation through the facade (`/v1/audio/*`): audio as WebKit records it
//! reaches the transcriber as 16 kHz mono WAV, a speech server starts on first use and stops once
//! idle, it never starts without the memory for it, and unknown audio is refused before anything
//! starts. The speech servers are fakes on loopback; macOS's afconvert is real.

mod common;

use common::scratch;
use earendel_engine::catalog::Catalog;
use earendel_engine::facade::{Facade, FacadeConfig};
use earendel_engine::http::{self, Request, Response};
use earendel_engine::store::Store;
use earendel_engine::voice::{self, Running, Service, Voice, VoiceConfig};
use serde_json::{json, Value};
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// A fake speech server: `answer` sees each request.
struct Fake {
    port: u16,
    stop: Arc<AtomicBool>,
    stopped: Arc<AtomicUsize>,
}

impl Running for Fake {
    fn port(&self) -> u16 {
        self.port
    }
    fn alive(&mut self) -> bool {
        !self.stop.load(Ordering::SeqCst)
    }
    fn stop(&mut self) {
        if !self.stop.swap(true, Ordering::SeqCst) {
            self.stopped.fetch_add(1, Ordering::SeqCst);
            let _ = TcpStream::connect(("127.0.0.1", self.port));
        }
    }
}

struct Counters {
    launched: Arc<AtomicUsize>,
    stopped: Arc<AtomicUsize>,
    seen: Arc<Mutex<Vec<Request>>>,
}

fn service(name: &'static str, need_gb: f64, answer: fn(&Request) -> Response) -> (Service, Counters) {
    let (launched, stopped, seen) = (Arc::new(AtomicUsize::new(0)), Arc::new(AtomicUsize::new(0)), Arc::new(Mutex::new(Vec::new())));
    let c = Counters { launched: launched.clone(), stopped: stopped.clone(), seen: seen.clone() };
    let launch: voice::Launch = Arc::new(move || {
        launched.fetch_add(1, Ordering::SeqCst);
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let stop = Arc::new(AtomicBool::new(false));
        let seen = seen.clone();
        let handler: http::Handler = Arc::new(move |req: Request| {
            if req.path() == "/" {
                return Response::raw(200, "text/plain", b"ok".to_vec());
            }
            let resp = answer(&req);
            seen.lock().unwrap().push(req);
            resp
        });
        let s = stop.clone();
        std::thread::spawn(move || http::serve(listener, handler, s));
        Ok(Box::new(Fake { port, stop, stopped: stopped.clone() }) as Box<dyn Running>)
    });
    (Service { name, need_gb, launch }, c)
}

fn stt_answer(req: &Request) -> Response {
    let verbose = voice::multipart(req.header("content-type").unwrap_or(""), &req.body)
        .is_some_and(|f| f.iter().any(|f| f.name == "response_format" && f.data == b"verbose_json"));
    if verbose {
        // whisper.cpp's verbose_json, trimmed to what the engine passes on.
        return Response::json(200, &json!({"task": "transcribe", "language": "italian", "duration": 2.0, "text": " ciao,\n a tutti ",
            "detected_language": "italian", "segments": [{"id": 0, "text": " ciao,", "start": 0.32, "end": 0.9, "tokens": [1, 2]},
                                                         {"id": 1, "text": " a tutti ", "start": 1.0, "end": 1.6, "words": []}]}));
    }
    // whisper.cpp's shape: a leading space, one line per segment.
    Response::json(200, &json!({"text": " ciao,\n a tutti "}))
}

fn tts_answer(_: &Request) -> Response {
    Response::raw(200, "audio/wav", wav(22050, 1, 2205))
}

struct World {
    port: u16,
    stt: Counters,
    tts: Counters,
    _facade: Facade,
}

fn world(available_gb: f64, idle: Duration) -> World {
    world_with(idle, move |c| c.available_memory = Some(Arc::new(move || Some(available_gb))))
}

fn world_with(idle: Duration, tweak: impl FnOnce(&mut FacadeConfig)) -> World {
    let dir = scratch("voice");
    let (stt, stt_c) = service("transcription", 1.0, stt_answer);
    let (tts, tts_c) = service("speech", 0.5, tts_answer);
    let mut vc = VoiceConfig::new(dir.join("work"));
    vc.stt = Some(stt);
    vc.tts = Some(tts);
    vc.idle = idle;
    vc.room_wait = Duration::from_millis(400);
    let mut cfg = FacadeConfig::new(Catalog::new(vec![]), Store::new(dir.join("own"), None), 1);
    cfg.listen_port = 0;
    cfg.registry = String::new();
    cfg.reaper_interval = Duration::from_millis(50);
    cfg.voice = Some(Arc::new(Voice::new(vc)));
    tweak(&mut cfg);
    let facade = Facade::start(cfg).unwrap();
    World { port: facade.port(), stt: stt_c, tts: tts_c, _facade: facade }
}

/// A PCM WAV of a 440 Hz tone.
fn wav(rate: u32, channels: u16, frames: u32) -> Vec<u8> {
    let data_len = frames * channels as u32 * 2;
    let mut b = Vec::new();
    b.extend_from_slice(b"RIFF");
    b.extend_from_slice(&(36 + data_len).to_le_bytes());
    b.extend_from_slice(b"WAVEfmt ");
    b.extend_from_slice(&16u32.to_le_bytes());
    b.extend_from_slice(&1u16.to_le_bytes());
    b.extend_from_slice(&channels.to_le_bytes());
    b.extend_from_slice(&rate.to_le_bytes());
    b.extend_from_slice(&(rate * channels as u32 * 2).to_le_bytes());
    b.extend_from_slice(&(channels * 2).to_le_bytes());
    b.extend_from_slice(&16u16.to_le_bytes());
    b.extend_from_slice(b"data");
    b.extend_from_slice(&data_len.to_le_bytes());
    for i in 0..frames {
        let v = ((i as f64 * 440.0 * std::f64::consts::TAU / rate as f64).sin() * 8000.0) as i16;
        for _ in 0..channels {
            b.extend_from_slice(&v.to_le_bytes());
        }
    }
    b
}

/// A PCM WAV of silence.
fn silence(rate: u32, frames: u32) -> Vec<u8> {
    let mut b = wav(rate, 1, frames);
    b.truncate(44);
    b.extend(std::iter::repeat_n(0u8, frames as usize * 2));
    b
}

/// What WebKit's MediaRecorder sends: AAC in an MP4 container.
fn webkit_recording(dir: &Path) -> Vec<u8> {
    let src = dir.join("tone.wav");
    let dst = dir.join("tone.m4a");
    std::fs::write(&src, wav(44100, 2, 44100)).unwrap();
    let ok = std::process::Command::new("/usr/bin/afconvert").args(["-f", "m4af", "-d", "aac"]).arg(&src).arg(&dst).status().unwrap();
    assert!(ok.success());
    std::fs::read(dst).unwrap()
}

fn multipart(fields: &[(&str, Option<&str>, &[u8])]) -> (String, Vec<u8>) {
    let boundary = "----test1234";
    let mut body = Vec::new();
    for (name, filename, data) in fields {
        match filename {
            Some(f) => write!(body, "--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{f}\"\r\nContent-Type: audio/wav\r\n\r\n").unwrap(),
            None => write!(body, "--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n").unwrap(),
        }
        body.extend_from_slice(data);
        body.extend_from_slice(b"\r\n");
    }
    write!(body, "--{boundary}--\r\n").unwrap();
    (format!("multipart/form-data; boundary={boundary}"), body)
}

fn post(port: u16, path: &str, content_type: &str, body: &[u8]) -> (u16, String, Vec<u8>) {
    let mut s = TcpStream::connect(("127.0.0.1", port)).unwrap();
    write!(s, "POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len()).unwrap();
    s.write_all(body).unwrap();
    let mut out = Vec::new();
    s.read_to_end(&mut out).unwrap();
    let at = out.windows(4).position(|w| w == b"\r\n\r\n").unwrap();
    let head = String::from_utf8_lossy(&out[..at]).to_string();
    let status = head.split_whitespace().nth(1).unwrap().parse().unwrap();
    let ctype = head.lines().find_map(|l| l.strip_prefix("Content-Type: ")).unwrap_or("").to_string();
    (status, ctype, out[at + 4..].to_vec())
}

fn transcribe(w: &World, audio: &[u8], language: &str) -> (u16, Value) {
    let (ctype, body) = multipart(&[("file", Some("recording.wav"), audio), ("language", None, language.as_bytes())]);
    let (status, _, body) = post(w.port, "/v1/audio/transcriptions", &ctype, &body);
    (status, serde_json::from_slice(&body).unwrap())
}

#[test]
fn a_webkit_recording_reaches_the_transcriber_as_16k_mono_wav() {
    let w = world(40.0, Duration::from_secs(300));
    let audio = webkit_recording(&scratch("voice-audio"));
    assert_eq!(&audio[4..8], b"ftyp", "the fixture is MP4, as WebKit records");
    let (status, v) = transcribe(&w, &audio, "it-IT");
    assert_eq!(status, 200, "{v}");
    assert_eq!(v["text"], "ciao, a tutti", "one line for the text field");
    let seen = w.stt.seen.lock().unwrap();
    assert_eq!(seen.len(), 1);
    let fields = voice::multipart(seen[0].header("content-type").unwrap(), &seen[0].body).unwrap();
    let language = fields.iter().find(|f| f.name == "language").unwrap();
    assert_eq!(language.data, b"it");
    let file = &fields.iter().find(|f| f.name == "file").unwrap().data;
    assert_eq!(&file[..4], b"RIFF");
    assert_eq!(u16::from_le_bytes([file[22], file[23]]), 1, "mono");
    assert_eq!(u32::from_le_bytes([file[24], file[25], file[26], file[27]]), 16000, "16 kHz");
    // About one second of audio, 16-bit: the decoded tone, not an empty file.
    assert!(file.len() > 28_000, "{} bytes", file.len());
}

/// An attached recording (earendel-media) asks for whisper's times and language; dictation does not.
#[test]
fn verbose_json_gives_segments_with_times_and_the_language() {
    let w = world(40.0, Duration::from_secs(300));
    let audio = wav(16000, 1, 16000);
    let (ctype, body) = multipart(&[("file", Some("piece.wav"), &audio), ("response_format", None, b"verbose_json")]);
    let (status, _, out) = post(w.port, "/v1/audio/transcriptions", &ctype, &body);
    let v: Value = serde_json::from_slice(&out).unwrap();
    assert_eq!(status, 200, "{v}");
    assert_eq!(v, json!({"text": "ciao, a tutti", "language": "italian", "duration": 2.0,
                         "segments": [{"start": 0.32, "end": 0.9, "text": "ciao,"}, {"start": 1.0, "end": 1.6, "text": "a tutti"}]}));
    let seen = w.stt.seen.lock().unwrap();
    let fields = voice::multipart(seen[0].header("content-type").unwrap(), &seen[0].body).unwrap();
    let field = |name: &str| fields.iter().find(|f| f.name == name).map(|f| String::from_utf8_lossy(&f.data).to_string());
    assert_eq!(field("response_format").as_deref(), Some("verbose_json"));
    assert_eq!(field("no_timestamps").as_deref(), Some("false"), "the server runs with -nt; a request turns times back on");
    assert_eq!(field("language").as_deref(), Some("auto"));
    drop(seen);
    let (status, plain) = transcribe(&w, &audio, "");
    assert_eq!((status, plain), (200, json!({"text": "ciao, a tutti"})), "dictation keeps its one line");
}

#[test]
fn the_transcriber_starts_on_first_use_and_stops_once_idle() {
    // Two seconds of idle: two requests one after the other always fall within it, also on a busy
    // Mac (with 300 ms the reaper stopped the server between them under the full suite's load, and
    // the second request rightly started it again).
    let w = world(40.0, Duration::from_secs(2));
    let audio = wav(16000, 1, 8000);
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 0, "nothing loads before it is needed");
    assert_eq!(transcribe(&w, &audio, "").0, 200);
    assert_eq!(transcribe(&w, &audio, "").0, 200);
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 1, "one start for two requests");
    let deadline = Instant::now() + Duration::from_secs(10);
    while w.stt.stopped.load(Ordering::SeqCst) == 0 && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(50));
    }
    assert_eq!(w.stt.stopped.load(Ordering::SeqCst), 1, "unloaded once idle");
    assert_eq!(w.tts.launched.load(Ordering::SeqCst), 0, "speech was never asked for");
    assert_eq!(transcribe(&w, &audio, "").0, 200);
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 2, "started again when needed");
}

#[test]
fn without_the_memory_for_it_no_speech_server_starts() {
    // 1 GB needed + the 5 GB margin, 4 available.
    let w = world(4.0, Duration::from_secs(300));
    let (status, v) = transcribe(&w, &wav(16000, 1, 8000), "it");
    assert_eq!(status, 503);
    assert!(v["error"]["message"].as_str().unwrap().starts_with("Arc non riesce ad ascoltare adesso"), "{v}");
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 0);
}

/// final28e, 12:55–13:00: «voice: transcription not started (1.5 GB needed, 0.0 GB available)» for
/// every chunk while a job ran on Heavy and macOS read 62 % of memory free: the voice read only the
/// strict figure. With swap steady macOS's own figure counts, as for every model load.
#[test]
fn with_swap_steady_the_voice_counts_macos_s_own_figure() {
    let w = world_with(Duration::from_secs(300), |c| {
        c.available_memory = Some(Arc::new(|| Some(0.0)));
        c.macos_available = Some(Arc::new(|| Some(40.0)));
        c.swap = Some(Arc::new(|| Some((25.0, 26.6))));
    });
    let (status, v) = transcribe(&w, &wav(16000, 1, 8000), "it");
    assert_eq!(status, 200, "{v}");
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 1);
}

/// Memory short for a moment: the chunk waits for room instead of an instant 503, and the transcriber
/// starts once it is there.
#[test]
fn a_chunk_waits_briefly_for_room_and_the_transcriber_starts_once_it_is_there() {
    let available = Arc::new(Mutex::new(0.0));
    let read = available.clone();
    let w = world_with(Duration::from_secs(300), move |c| {
        c.available_memory = Some(Arc::new(move || Some(*read.lock().unwrap())));
    });
    let freed = std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(150));
        *available.lock().unwrap() = 40.0;
    });
    let (status, v) = transcribe(&w, &wav(16000, 1, 8000), "it");
    freed.join().unwrap();
    assert_eq!(status, 200, "{v}");
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 1);
}

/// While swap grows only the strict figure counts, and a refusal reaches the person as a sentence.
#[test]
fn while_swap_grows_the_voice_waits_on_the_strict_figure_and_says_why() {
    let swap = Arc::new(Mutex::new(20.0));
    let read = swap.clone();
    let w = world_with(Duration::from_secs(300), move |c| {
        c.available_memory = Some(Arc::new(|| Some(2.0)));
        c.macos_available = Some(Arc::new(|| Some(40.0)));
        c.swap = Some(Arc::new(move || Some((*read.lock().unwrap(), 26.6))));
        c.swap_window = Duration::from_secs(5);
    });
    std::thread::sleep(Duration::from_millis(150));
    *swap.lock().unwrap() = 22.0;
    let (status, v) = transcribe(&w, &wav(16000, 1, 8000), "it");
    assert_eq!(status, 503, "{v}");
    let message = v["error"]["message"].as_str().unwrap();
    assert!(message.starts_with("Arc non riesce ad ascoltare adesso") && !message.contains("http"), "{message}");
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 0);
}

#[test]
fn speech_answers_the_servers_wav() {
    let w = world(40.0, Duration::from_secs(300));
    let body = json!({"model": "earendel", "input": "Ciao, sono Arc.", "voice": "it"}).to_string();
    let (status, ctype, audio) = post(w.port, "/v1/audio/speech", "application/json", body.as_bytes());
    assert_eq!(status, 200);
    assert_eq!(ctype, "audio/wav");
    assert_eq!(&audio[..4], b"RIFF");
    let seen = w.tts.seen.lock().unwrap();
    let sent: Value = serde_json::from_slice(&seen[0].body).unwrap();
    assert_eq!(sent["text"], "Ciao, sono Arc.");
    assert_eq!(sent["voice"], "it");
    let (status, _, _) = post(w.port, "/v1/audio/speech", "application/json", json!({"input": "  "}).to_string().as_bytes());
    assert_eq!(status, 400);
}

#[test]
fn unknown_audio_is_refused_before_anything_starts() {
    let w = world(40.0, Duration::from_secs(300));
    // A WebM header (Chrome's recording): afconvert cannot read it.
    let (status, _) = transcribe(&w, &[0x1A, 0x45, 0xDF, 0xA3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], "it");
    assert_eq!(status, 415);
    assert_eq!(w.stt.launched.load(Ordering::SeqCst), 0);
}

#[test]
fn languages_open_webui_sends() {
    assert_eq!(voice::whisper_language("it-IT").as_deref(), Some("it"));
    assert_eq!(voice::whisper_language("en_US").as_deref(), Some("en"));
    assert_eq!(voice::whisper_language("Italian").as_deref(), Some("it"));
    assert_eq!(voice::whisper_language(""), None);
    assert_eq!(voice::whisper_language("auto"), None);
    assert_eq!(voice::whisper_language("x-klingon"), None);
}

#[test]
fn the_bundled_manifest_names_each_side() {
    let dir = scratch("voice-manifest");
    std::fs::write(dir.join("voice.json"), json!({
        "idle_seconds": 120,
        "stt": {"name": "whisper.cpp", "program": "bin/whisper-server", "args": ["-m", "{dir}/model.bin", "--port", "{port}"], "need_gb": 1.5},
    }).to_string()).unwrap();
    let cfg = voice::from_manifest(&dir, dir.join("work"), &dir).unwrap();
    assert_eq!(cfg.idle, Duration::from_secs(120));
    assert_eq!(cfg.stt.as_ref().unwrap().need_gb, 1.5);
    assert!(cfg.tts.is_none(), "a side not in the manifest is off");
    // A program that is not there fails to start, it does not hang.
    assert!((cfg.stt.unwrap().launch)().is_err());
    assert!(voice::from_manifest(&scratch("voice-none"), dir.join("work"), &dir).is_none());
}

/// The real servers through the facade, when their files are on this Mac (otherwise skipped):
/// `EARENDEL_VOICE_TEST_WHISPER` = whisper.cpp's whisper-server, `EARENDEL_VOICE_TEST_WHISPER_MODEL`
/// = a ggml model; `EARENDEL_VOICE_TEST_SHERPA` = libsherpa-onnx-c-api.dylib,
/// `EARENDEL_VOICE_TEST_KOKORO` = a Kokoro v1.0 folder. Each test loads a model: run them alone.
fn real(key: &str) -> Option<std::path::PathBuf> {
    std::env::var(key).ok().map(std::path::PathBuf::from).filter(|p| p.exists())
}

fn real_world(stt: Option<Service>, tts: Option<Service>) -> (u16, Facade) {
    let dir = scratch("voice-real");
    let mut vc = VoiceConfig::new(dir.join("work"));
    vc.stt = stt;
    vc.tts = tts;
    let mut cfg = FacadeConfig::new(Catalog::new(vec![]), Store::new(dir.join("own"), None), 1);
    cfg.listen_port = 0;
    cfg.registry = String::new();
    cfg.voice = Some(Arc::new(Voice::new(vc)));
    let facade = Facade::start(cfg).unwrap();
    (facade.port(), facade)
}

fn child(program: std::path::PathBuf, args: Vec<String>, log: std::path::PathBuf) -> voice::Launch {
    Arc::new(move || voice::ChildServer::spawn(&program, &args, "/", &log, Duration::from_secs(300)).map(|c| Box::new(c) as Box<dyn Running>))
}

#[test]
fn kokoro_speaks_an_italian_sentence() {
    let (Some(lib), Some(model)) = (real("EARENDEL_VOICE_TEST_SHERPA"), real("EARENDEL_VOICE_TEST_KOKORO")) else { return eprintln!("skipped: no Kokoro on this Mac") };
    let args = vec!["--port".into(), "{port}".into(), "--lib".into(), lib.display().to_string(), "--model".into(), model.display().to_string()];
    let tts = Service { name: "speech", need_gb: 0.5, launch: child(env!("CARGO_BIN_EXE_earendel-tts").into(), args, scratch("tts-log").join("tts.log")) };
    let (port, _f) = real_world(None, Some(tts));
    let body = json!({"input": "Ho letto il file e ho trovato tre errori.", "voice": "it"}).to_string();
    let (status, ctype, audio) = post(port, "/v1/audio/speech", "application/json", body.as_bytes());
    assert_eq!((status, ctype.as_str()), (200, "audio/wav"));
    let rate = u32::from_le_bytes([audio[24], audio[25], audio[26], audio[27]]);
    let seconds = (audio.len() - 44) as f64 / 2.0 / rate as f64;
    assert!((1.5..8.0).contains(&seconds), "{seconds} s for a nine-word sentence");
}

#[test]
fn whisper_transcribes_a_known_italian_recording() {
    let (Some(server), Some(model)) = (real("EARENDEL_VOICE_TEST_WHISPER"), real("EARENDEL_VOICE_TEST_WHISPER_MODEL")) else { return eprintln!("skipped: no whisper.cpp on this Mac") };
    // A known sentence spoken by macOS's Italian voice, as WebKit would send it (AAC in MP4).
    let dir = scratch("voice-known");
    let sentence = "Domani alle nove c'è la riunione con il fornitore.";
    assert!(std::process::Command::new("/usr/bin/say").args(["-v", "Alice", "-o"]).arg(dir.join("s.aiff")).arg(sentence).status().unwrap().success());
    assert!(std::process::Command::new("/usr/bin/afconvert").args(["-f", "m4af", "-d", "aac"]).arg(dir.join("s.aiff")).arg(dir.join("s.m4a")).status().unwrap().success());
    let args = vec!["-m".into(), model.display().to_string(), "--port".into(), "{port}".into(), "-ng".into(), "-t".into(), "4".into()];
    let stt = Service { name: "transcription", need_gb: 1.5, launch: child(server, args, dir.join("stt.log")) };
    let (port, _f) = real_world(Some(stt), None);
    let (ctype, body) = multipart(&[("file", Some("recording.wav"), &std::fs::read(dir.join("s.m4a")).unwrap()), ("language", None, b"it")]);
    let (status, _, out) = post(port, "/v1/audio/transcriptions", &ctype, &body);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&out));
    let text = serde_json::from_slice::<Value>(&out).unwrap()["text"].as_str().unwrap().to_lowercase();
    for word in ["domani", "riunione", "fornitore"] {
        assert!(text.contains(word), "{word} missing from {text:?}");
    }
    assert!(text.contains("nove") || text.contains('9'), "the hour is missing from {text:?}");
}

/// The app's own `voice/` folder (`EARENDEL_VOICE_TEST_BUNDLE`, made by scripts/bundle-voice.sh):
/// its manifest starts both servers, a known Italian recording is transcribed and Arc's reply is
/// spoken. Loads two models: run it alone.
#[test]
fn the_bundled_voice_listens_and_speaks() {
    let Some(dir) = real("EARENDEL_VOICE_TEST_BUNDLE") else { return eprintln!("skipped: no bundled voice") };
    let logs = scratch("voice-bundle");
    let vc = voice::from_manifest(&dir, logs.join("work"), &logs).expect("voice.json");
    let mut cfg = FacadeConfig::new(Catalog::new(vec![]), Store::new(logs.join("own"), None), 1);
    cfg.listen_port = 0;
    cfg.registry = String::new();
    cfg.voice = Some(Arc::new(Voice::new(vc)));
    let facade = Facade::start(cfg).unwrap();
    let port = facade.port();
    let sentence = "Domani alle nove c'è la riunione con il fornitore.";
    assert!(std::process::Command::new("/usr/bin/say").args(["-v", "Alice", "-o"]).arg(logs.join("s.aiff")).arg(sentence).status().unwrap().success());
    assert!(std::process::Command::new("/usr/bin/afconvert").args(["-f", "m4af", "-d", "aac"]).arg(logs.join("s.aiff")).arg(logs.join("s.m4a")).status().unwrap().success());
    let (ctype, body) = multipart(&[("file", Some("recording.wav"), &std::fs::read(logs.join("s.m4a")).unwrap())]);
    let (status, _, out) = post(port, "/v1/audio/transcriptions", &ctype, &body);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&out));
    let text = serde_json::from_slice::<Value>(&out).unwrap()["text"].as_str().unwrap().to_lowercase();
    assert!(text.contains("riunione") && text.contains("fornitore"), "no language given, Italian detected: {text:?}");
    // Dictation stopped without a word: no text (whisper alone wrote "Thank you." for silence).
    let (ctype, body) = multipart(&[("file", Some("recording.wav"), &silence(16000, 48000))]);
    let (status, _, out) = post(port, "/v1/audio/transcriptions", &ctype, &body);
    assert_eq!(status, 200, "{}", String::from_utf8_lossy(&out));
    assert_eq!(serde_json::from_slice::<Value>(&out).unwrap()["text"], "", "silence gave text");
    let body = json!({"input": "Va bene, ho segnato la riunione di domani.", "voice": "it"}).to_string();
    let (status, ctype, audio) = post(port, "/v1/audio/speech", "application/json", body.as_bytes());
    assert_eq!((status, ctype.as_str()), (200, "audio/wav"));
    assert!(audio.len() > 48_000, "{} bytes", audio.len());
}

#[test]
fn a_native_float_recording_is_decoded_too() {
    // Quick Entry records the microphone's own format: 32-bit float WAV at 48 kHz.
    let w = world(40.0, Duration::from_secs(300));
    let dir = scratch("voice-float");
    std::fs::write(dir.join("tone.wav"), wav(48000, 1, 48000)).unwrap();
    let ok = std::process::Command::new("/usr/bin/afconvert").args(["-f", "WAVE", "-d", "LEF32@48000"]).arg(dir.join("tone.wav")).arg(dir.join("float.wav")).status().unwrap();
    assert!(ok.success());
    let (status, v) = transcribe(&w, &std::fs::read(dir.join("float.wav")).unwrap(), "");
    assert_eq!(status, 200, "{v}");
    let seen = w.stt.seen.lock().unwrap();
    let fields = voice::multipart(seen[0].header("content-type").unwrap(), &seen[0].body).unwrap();
    let file = &fields.iter().find(|f| f.name == "file").unwrap().data;
    assert_eq!(u32::from_le_bytes([file[24], file[25], file[26], file[27]]), 16000);
    assert_eq!(u16::from_le_bytes([file[34], file[35]]), 16, "16-bit samples");
}

/// 2026-11-26 (founder: the app stays a reasonable size): the voice's weights download after the
/// first chat. Until they are there each side says so, with how far, and starts nothing; once they
/// are, it works as before.
#[test]
fn while_its_weights_download_the_voice_says_how_far_and_starts_nothing() {
    let dir = scratch("voice-pending");
    let (stt, stt_c) = service("transcription", 1.0, stt_answer);
    let (tts, tts_c) = service("speech", 0.5, tts_answer);
    let mut vc = VoiceConfig::new(dir.join("work"));
    vc.stt = Some(stt);
    vc.tts = Some(tts);
    let pending: Arc<Mutex<Option<f64>>> = Arc::new(Mutex::new(Some(62.4)));
    let p = pending.clone();
    vc.waiting = Some(Arc::new(move |_stt: bool| *p.lock().unwrap()));
    let mut cfg = FacadeConfig::new(Catalog::new(vec![]), Store::new(dir.join("own"), None), 1);
    cfg.listen_port = 0;
    cfg.registry = String::new();
    cfg.available_memory = Some(Arc::new(|| Some(40.0)));
    cfg.voice = Some(Arc::new(Voice::new(vc)));
    let facade = Facade::start(cfg).unwrap();
    let w = World { port: facade.port(), stt: stt_c, tts: tts_c, _facade: facade };
    let (status, v) = transcribe(&w, &wav(16000, 1, 8000), "it");
    assert_eq!(status, 503);
    assert_eq!(v["error"]["message"], "La voce si sta ancora scaricando (62%): per ora scrivi il messaggio.", "{v}");
    let body = json!({"input": "Ciao.", "voice": "it"}).to_string();
    let (status, _, said) = post(w.port, "/v1/audio/speech", "application/json", body.as_bytes());
    assert_eq!(status, 503);
    let said: Value = serde_json::from_slice(&said).unwrap();
    assert_eq!(said["error"]["message"], "La voce si sta ancora scaricando (62%): la risposta resta scritta nella chat.", "{said}");
    assert_eq!((w.stt.launched.load(Ordering::SeqCst), w.tts.launched.load(Ordering::SeqCst)), (0, 0), "nothing starts without its weights");
    *pending.lock().unwrap() = None;
    assert_eq!(transcribe(&w, &wav(16000, 1, 8000), "it").0, 200, "arrived: it works");
}

/// The manifest's sides point at their piece: `{stt}`/`{tts}` in the args are the folder the piece
/// is used from (the support folder's verified copy, else the app's), resolved when the server starts.
#[test]
fn a_side_with_a_piece_starts_on_the_copy_it_finds() {
    let dir = scratch("voice-piece-manifest");
    let support = scratch("voice-piece-support");
    std::fs::write(dir.join("model.bin"), b"shipped").unwrap();
    std::fs::write(dir.join("voice.json"), json!({
        "stt": {"name": "whisper.cpp", "program": "bin/missing-server", "args": ["-m", "{stt}/model.bin", "--port", "{port}"], "need_gb": 1.5,
                "piece": {"id": "voice-stt", "label": "x", "bundled": ".", "needs": ["model.bin"],
                          "files": [{"name": "model.bin", "url": "http://127.0.0.1:1/model.bin", "size": 7, "sha256": "ab".repeat(32)}]}},
    }).to_string()).unwrap();
    let cfg = voice::from_manifest_in(&dir, dir.join("work"), &dir, &support, None).unwrap();
    assert_eq!(cfg.pieces.iter().map(|p| p.id.as_str()).collect::<Vec<_>>(), ["voice-stt"]);
    assert_eq!(cfg.waiting.as_ref().map(|w| w(true)), Some(None), "the app's copy is there: nothing to wait for");
    std::fs::remove_file(dir.join("model.bin")).unwrap();
    assert_eq!(cfg.waiting.as_ref().map(|w| w(true)), Some(Some(0.0)), "neither copy: still downloading");
}
