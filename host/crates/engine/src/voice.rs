//! Speech on this Mac: OpenAI's `POST /v1/audio/transcriptions` and `POST /v1/audio/speech`, which
//! Open WebUI's "openai" speech engines call (dictation and voice conversation).
//!
//! Each side is a local server started when the first request needs it and stopped once idle for
//! [`VoiceConfig::idle`], so its model leaves memory when nobody speaks. The models run on the CPU
//! or the Neural Engine, never beside the chat models on the GPU: they are not counted in the GPU
//! budget, but a server starts only when the room ([`voice_room`]: the larger of the strict figure
//! and macOS's own, swap growing or not, since a voice server is a gigabyte or so) holds its memory
//! plus [`VOICE_MARGIN_GB`], decided under the same lock as the facade's other memory decisions. Without the room a request waits for it for at most
//! [`VoiceConfig::room_wait`], then is refused with a sentence the person reads; a voice model never
//! unloads a chat model.
//!
//! Audio comes as the page recorded it (WebKit: AAC in MP4, whatever the file is called, or since
//! macOS 27 Opus in WebM, moved into CAF here) and is decoded to 16 kHz mono PCM with macOS's own
//! `afconvert` before the transcriber sees it.

use crate::http;
use crate::policy::Reading;
use earendel_i18n::{tr, trf};
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

/// A running speech server on loopback.
pub trait Running: Send {
    fn port(&self) -> u16;
    /// Still serving (a crashed server is started again by the next request).
    fn alive(&mut self) -> bool;
    fn stop(&mut self);
}

/// Starts a server; the facade calls it only when the memory check passed.
pub type Launch = Arc<dyn Fn() -> Result<Box<dyn Running>, String> + Send + Sync>;

/// One side (transcription or speech).
pub struct Service {
    pub name: &'static str,
    /// GB the server takes once its model is loaded (measured, docs/voice-comparison.md).
    pub need_gb: f64,
    pub launch: Launch,
}

/// GB kept free beside a voice server when it starts. The models' margin
/// ([`crate::catalog::AVAILABLE_MARGIN_GB`], 5 GB) is for loads of 20–30 GB; with it a 1 GB speech
/// server asked for 6 GB and was refused on a 64 GB Mac working on Medium (prova guidata
/// 2026-11-27, defect 11).
pub const VOICE_MARGIN_GB: f64 = 1.0;

/// The room a voice server is judged by: the larger of the strict figure and macOS's own, whether
/// or not swap grows. The strict figure alone, while swap grows, guards loads of tens of GB from a
/// swap storm; a voice server is a gigabyte or so (`need_gb` in voice.json).
pub fn voice_room(r: &Reading) -> Option<f64> {
    match (r.strict_gb, r.macos_gb) {
        (Some(a), Some(b)) => Some(a.max(b)),
        (a, b) => a.or(b),
    }
}

pub struct VoiceConfig {
    pub stt: Option<Service>,
    pub tts: Option<Service>,
    pub idle: Duration,
    /// Scratch folder for the decoded audio, emptied of each request's files when it ends.
    pub work: PathBuf,
    pub afconvert: PathBuf,
    /// Longest wait for one transcription or one spoken sentence.
    pub request_timeout: Duration,
    /// Longest wait for room before a server starts (final28e: refused on the spot, every chunk).
    pub room_wait: Duration,
    /// A side's weights still downloading (`true`: transcription): how far, in per cent; `None` once
    /// they are there ([`crate::pieces`]).
    pub waiting: Option<Arc<dyn Fn(bool) -> Option<f64> + Send + Sync>>,
    /// The pieces the sides need, for the engine's background downloads.
    pub pieces: Vec<crate::pieces::Piece>,
}

impl VoiceConfig {
    pub fn new(work: PathBuf) -> VoiceConfig {
        VoiceConfig { stt: None, tts: None, idle: Duration::from_secs(300), work, afconvert: "/usr/bin/afconvert".into(), request_timeout: Duration::from_secs(120), room_wait: Duration::from_secs(15), waiting: None, pieces: Vec::new() }
    }
}

struct Slot {
    running: Option<(Box<dyn Running>, Instant)>,
    inflight: u32,
}

pub struct Voice {
    cfg: VoiceConfig,
    stt: Mutex<Slot>,
    tts: Mutex<Slot>,
    seq: AtomicU64,
}

/// Why a request was not answered: HTTP status and the message Open WebUI shows.
#[derive(Debug, PartialEq)]
pub struct Refusal(pub u16, pub String);

impl Voice {
    pub fn new(cfg: VoiceConfig) -> Voice {
        Voice { cfg, stt: Mutex::new(Slot { running: None, inflight: 0 }), tts: Mutex::new(Slot { running: None, inflight: 0 }), seq: AtomicU64::new(0) }
    }

    fn side(&self, stt: bool) -> (Option<&Service>, &Mutex<Slot>) {
        if stt {
            (self.cfg.stt.as_ref(), &self.stt)
        } else {
            (self.cfg.tts.as_ref(), &self.tts)
        }
    }

    /// The server's port, started first when needed. `room` is the facade's memory-decision lock;
    /// `reading` what macOS reads now, asked again while the request waits for room.
    fn acquire(&self, stt: bool, room: &Mutex<()>, reading: &dyn Fn() -> Reading) -> Result<u16, Refusal> {
        let (service, slot) = self.side(stt);
        let Some(service) = service else { return Err(Refusal(503, earendel_i18n::tr("La voce non è installata in questa versione di Earendel.").into())) };
        if let Some(percent) = self.cfg.waiting.as_ref().and_then(|w| w(stt)) {
            return Err(Refusal(503, still_downloading(stt, percent)));
        }
        let arrived = Instant::now();
        let mut pause = Duration::from_millis(100);
        let mut waited = false;
        let (mut s, _one) = loop {
            let mut s = slot.lock().unwrap_or_else(|e| e.into_inner());
            let alive = s.running.as_mut().map(|(r, _)| if r.alive() { Some(r.port()) } else { None });
            if let Some(alive) = alive {
                if let Some(port) = alive {
                    s.inflight += 1;
                    return Ok(port);
                }
                eprintln!("[earendel-engine] voice: {} had stopped; starting it again", service.name);
                s.running = None;
            }
            let one = room.lock().unwrap_or_else(|e| e.into_inner());
            let r = reading();
            let Some(a) = voice_room(&r) else { break (s, one) };
            let need = service.need_gb + VOICE_MARGIN_GB;
            if need <= a {
                if waited {
                    eprintln!("[earendel-engine] voice: {} starts after waiting {:.1} s for room", service.name, arrived.elapsed().as_secs_f64());
                }
                break (s, one);
            }
            let figure = format!("strict {:.1} GB, macOS {:.1} GB{}", r.strict_gb.unwrap_or(0.0), r.macos_gb.unwrap_or(0.0), if r.swap_growth_gb.is_some() { ", swap growing" } else { "" });
            if arrived.elapsed() + pause > self.cfg.room_wait {
                eprintln!("[earendel-engine] voice: {} not started ({need:.1} GB needed with the margin, {a:.1} GB free: {figure})", service.name);
                let why = if stt {
                    tr("Arc non riesce ad ascoltare adesso: la memoria del Mac è piena. Riprova tra poco, o scrivi il messaggio.")
                } else {
                    tr("Arc non riesce a parlare adesso: la memoria del Mac è piena. La risposta resta scritta nella chat.")
                };
                return Err(Refusal(503, why.into()));
            }
            if !waited {
                eprintln!("[earendel-engine] voice: {} waits for room ({need:.1} GB needed with the margin, {a:.1} GB free: {figure})", service.name);
                waited = true;
            }
            drop(one);
            drop(s);
            std::thread::sleep(pause);
            pause = (pause * 2).min(Duration::from_secs(2));
        };
        let started = Instant::now();
        let r = (service.launch)().map_err(|e| {
            eprintln!("[earendel-engine] voice: {} did not start: {e}", service.name);
            Refusal(503, earendel_i18n::tr("Il motore vocale non è partito: riprova tra poco.").into())
        })?;
        eprintln!("[earendel-engine] voice: {} started in {:.1} s", service.name, started.elapsed().as_secs_f64());
        let port = r.port();
        s.running = Some((r, Instant::now()));
        s.inflight += 1;
        Ok(port)
    }

    fn release(&self, stt: bool) {
        let mut s = self.side(stt).1.lock().unwrap_or_else(|e| e.into_inner());
        s.inflight = s.inflight.saturating_sub(1);
        if let Some((_, used)) = &mut s.running {
            *used = Instant::now();
        }
    }

    /// Stops a server idle for longer than [`VoiceConfig::idle`]: its model leaves memory.
    pub fn reap(&self) {
        for stt in [true, false] {
            let (service, slot) = self.side(stt);
            let mut s = slot.lock().unwrap_or_else(|e| e.into_inner());
            let idle = s.inflight == 0 && s.running.as_ref().is_some_and(|(_, used)| used.elapsed() >= self.cfg.idle);
            if idle {
                if let Some((mut r, _)) = s.running.take() {
                    r.stop();
                    eprintln!("[earendel-engine] voice: {} stopped after {} s idle", service.map_or("?", |s| s.name), self.cfg.idle.as_secs());
                }
            }
        }
    }

    /// Whether each side's server is running now: (transcription, speech).
    pub fn loaded(&self) -> (bool, bool) {
        let up = |m: &Mutex<Slot>| m.lock().unwrap_or_else(|e| e.into_inner()).running.is_some();
        (up(&self.stt), up(&self.tts))
    }

    pub fn stop_all(&self) {
        for m in [&self.stt, &self.tts] {
            if let Some((mut r, _)) = m.lock().unwrap_or_else(|e| e.into_inner()).running.take() {
                r.stop();
            }
        }
    }

    /// `POST /v1/audio/transcriptions`: multipart `file` (+ `language`) → `{"text"}`; with
    /// `response_format=verbose_json` (an attached recording, earendel-media) also whisper's
    /// `language`, `duration` and `segments` (`start`, `end` in seconds, `text`).
    pub fn transcribe(&self, content_type: &str, body: &[u8], room: &Mutex<()>, reading: &dyn Fn() -> Reading) -> Result<Value, Refusal> {
        let fields = multipart(content_type, body).ok_or_else(|| Refusal(400, "multipart form expected".into()))?;
        let audio = fields.iter().find(|f| f.name == "file").ok_or_else(|| Refusal(400, "file missing".into()))?;
        let language = fields.iter().find(|f| f.name == "language").map(|f| String::from_utf8_lossy(&f.data).trim().to_string()).and_then(|l| whisper_language(&l));
        let verbose = fields.iter().any(|f| f.name == "response_format" && f.data.trim_ascii() == b"verbose_json");
        let n = self.seq.fetch_add(1, Ordering::SeqCst);
        let wav = decode(&self.cfg.afconvert, &self.cfg.work, n, &audio.data)?;
        let port = self.acquire(true, room, reading)?;
        let out = transcribe_with(port, &wav, language.as_deref(), verbose, self.cfg.request_timeout);
        self.release(true);
        out.map_err(|e| {
            eprintln!("[earendel-engine] voice: transcription failed: {e}");
            Refusal(502, earendel_i18n::tr("Trascrizione non riuscita.").into())
        })
    }

    /// `POST /v1/audio/speech`: `{"input", "voice", "speed"}` → WAV.
    pub fn speak(&self, body: &Value, room: &Mutex<()>, reading: &dyn Fn() -> Reading) -> Result<Vec<u8>, Refusal> {
        let text = body["input"].as_str().unwrap_or("").trim();
        if text.is_empty() {
            return Err(Refusal(400, "input missing".into()));
        }
        let request = json!({"text": text, "voice": body["voice"].as_str().unwrap_or(""), "speed": body["speed"].as_f64().unwrap_or(1.0)});
        let port = self.acquire(false, room, reading)?;
        let out = http::call(port, "POST", "/speech", Some(request.to_string().as_bytes()), Some(self.cfg.request_timeout)).and_then(|r| {
            let status = r.status;
            r.read_all().map(|b| (status, b))
        });
        self.release(false);
        match out {
            Ok((200, audio)) if audio.starts_with(b"RIFF") => Ok(audio),
            Ok((status, b)) => {
                eprintln!("[earendel-engine] voice: speech answered {status}: {}", String::from_utf8_lossy(&b[..b.len().min(200)]));
                Err(Refusal(502, earendel_i18n::tr("Sintesi vocale non riuscita.").into()))
            }
            Err(e) => {
                eprintln!("[earendel-engine] voice: speech failed: {e}");
                Err(Refusal(502, earendel_i18n::tr("Sintesi vocale non riuscita.").into()))
            }
        }
    }
}

/// Whisper's language code from what Open WebUI sends ("it", "it-IT", "Italian"); `None` lets the
/// model detect it.
pub fn whisper_language(value: &str) -> Option<String> {
    let v = value.trim().to_ascii_lowercase();
    let code = v.split(['-', '_']).next().unwrap_or("");
    match code {
        "" | "auto" => None,
        "italian" | "italiano" => Some("it".into()),
        "english" | "inglese" => Some("en".into()),
        c if c.len() == 2 && c.bytes().all(|b| b.is_ascii_lowercase()) => Some(c.into()),
        _ => None,
    }
}

pub struct Field {
    pub name: String,
    pub filename: Option<String>,
    pub data: Vec<u8>,
}

/// The parts of a `multipart/form-data` body; `None` when it is not one.
pub fn multipart(content_type: &str, body: &[u8]) -> Option<Vec<Field>> {
    let lower = content_type.to_ascii_lowercase();
    if !lower.starts_with("multipart/form-data") {
        return None;
    }
    let at = lower.find("boundary=")? + "boundary=".len();
    let boundary = content_type[at..].split(';').next()?.trim().trim_matches('"');
    if boundary.is_empty() {
        return None;
    }
    let delimiter = format!("--{boundary}").into_bytes();
    let mut fields = Vec::new();
    let mut parts = split(body, &delimiter).into_iter().skip(1);
    for part in parts.by_ref() {
        if part.starts_with(b"--") {
            break;
        }
        let part = part.strip_prefix(b"\r\n").unwrap_or(part);
        let head_end = find(part, b"\r\n\r\n")?;
        let head = String::from_utf8_lossy(&part[..head_end]);
        let mut data = &part[head_end + 4..];
        data = data.strip_suffix(b"\r\n").unwrap_or(data);
        let disposition = head.lines().find(|l| l.to_ascii_lowercase().starts_with("content-disposition:"))?;
        let param = |key: &str| {
            disposition.split(';').map(str::trim).find_map(|p| p.strip_prefix(key).map(|v| v.trim_matches('"').to_string()))
        };
        fields.push(Field { name: param("name=")?, filename: param("filename="), data: data.to_vec() });
    }
    Some(fields)
}

fn find(hay: &[u8], needle: &[u8]) -> Option<usize> {
    hay.windows(needle.len()).position(|w| w == needle)
}

fn split<'a>(hay: &'a [u8], delimiter: &[u8]) -> Vec<&'a [u8]> {
    let mut out = Vec::new();
    let mut rest = hay;
    while let Some(at) = find(rest, delimiter) {
        out.push(&rest[..at]);
        rest = &rest[at + delimiter.len()..];
    }
    out.push(rest);
    out
}

/// The container `afconvert` reads, from the first bytes: the name the browser gave is not
/// trusted (Open WebUI's voice conversation calls WebKit's MP4 "recording.wav").
pub fn container(bytes: &[u8]) -> Option<&'static str> {
    if bytes.len() < 12 {
        return None;
    }
    match (&bytes[..4], &bytes[4..8], &bytes[8..12]) {
        (b"RIFF", _, b"WAVE") => Some("wav"),
        (_, b"ftyp", _) => Some("m4a"),
        (b"caff", _, _) => Some("caf"),
        (b"FORM", _, b"AIFF") | (b"FORM", _, b"AIFC") => Some("aiff"),
        (b"fLaC", _, _) => Some("flac"),
        (b"ID3\x03" | b"ID3\x04" | b"ID3\x02", _, _) => Some("mp3"),
        _ if bytes[0] == 0xFF && bytes[1] & 0xE0 == 0xE0 => Some("mp3"),
        _ => None,
    }
}

/// WebM's first bytes (the EBML header): WebKit records `audio/webm; codecs=opus` since macOS 27.
fn is_webm(bytes: &[u8]) -> bool {
    bytes.starts_with(&[0x1A, 0x45, 0xDF, 0xA3])
}

/// An EBML variable-length integer at `at`: (value, length). `mark` keeps the length marker (an
/// element id); without it the value is a size, `None` for "unknown" (all ones, a live recording).
fn vint(b: &[u8], at: usize, mark: bool) -> Option<(Option<u64>, usize)> {
    let first = *b.get(at)?;
    let len = first.leading_zeros() as usize + 1;
    if len > 8 || at + len > b.len() {
        return None;
    }
    let mut v = if mark { first as u64 } else { (first as u64) & (0xFF >> len) };
    for k in 1..len {
        v = (v << 8) | b[at + k] as u64;
    }
    let unknown = !mark && v == (1u64 << (7 * len)) - 1;
    Some((if unknown { None } else { Some(v) }, len))
}

/// The samples at 48 kHz one Opus packet holds, from its TOC byte (RFC 6716 §3.1).
fn opus_frames(packet: &[u8]) -> u32 {
    let Some(&toc) = packet.first() else { return 0 };
    let config = toc >> 3;
    let per_frame = match config {
        0..=11 => [480, 960, 1920, 2880][(config & 3) as usize],
        12..=15 => [480, 960][(config & 1) as usize],
        _ => [120, 240, 480, 960][(config & 3) as usize],
    };
    let count = match toc & 3 {
        0 => 1,
        1 | 2 => 2,
        _ => packet.get(1).map_or(0, |c| (c & 0x3F) as u32),
    };
    per_frame * count
}

/// The Opus packets of a WebM recording and its `OpusHead`: the first track, which must be
/// `A_OPUS`; `None` for anything else, or blocks laced together (no recorder laces Opus).
fn webm_opus(b: &[u8]) -> Option<(Vec<u8>, Vec<&[u8]>)> {
    // Segment, Tracks, TrackEntry, Cluster, BlockGroup: looked into. Sizes may be unknown.
    const MASTERS: [u64; 5] = [0x18538067, 0x1654AE6B, 0xAE, 0x1F43B675, 0xA0];
    let (mut codec, mut head, mut track, mut packets) = (None, None, None, Vec::new());
    let mut at = 0;
    while at < b.len() {
        let (Some(id), l1) = vint(b, at, true)? else { return None };
        let (size, l2) = vint(b, at + l1, false)?;
        at += l1 + l2;
        if MASTERS.contains(&id) {
            // Its children follow; a known size changes nothing for a flat walk.
            continue;
        }
        let size = size? as usize;
        let body = b.get(at..at + size)?;
        at += size;
        match id {
            0x86 if codec.is_none() => codec = Some(body),
            0x63A2 if head.is_none() => head = Some(body.to_vec()),
            0xD7 if track.is_none() => track = Some(body.iter().fold(0u64, |v, &x| (v << 8) | x as u64)),
            // SimpleBlock / Block: track number (vint), timecode (2), flags (1), the packet.
            0xA3 | 0xA1 => {
                let (Some(number), l) = vint(body, 0, false)? else { return None };
                let flags = *body.get(l + 2)?;
                if flags & 0x06 != 0 {
                    return None;
                }
                if Some(number) == track {
                    packets.push(body.get(l + 3..)?);
                }
            }
            _ => {}
        }
    }
    let head = head.filter(|h| h.len() >= 19 && h.starts_with(b"OpusHead"))?;
    (codec == Some(&b"A_OPUS"[..]) && !packets.is_empty()).then_some((head, packets))
}

/// CAF's variable-length integer (pakt entries): big-endian groups of seven bits.
fn caf_varint(out: &mut Vec<u8>, mut v: u64) {
    let mut groups = vec![(v & 0x7F) as u8];
    v >>= 7;
    while v > 0 {
        groups.push(0x80 | (v & 0x7F) as u8);
        v >>= 7;
    }
    out.extend(groups.iter().rev());
}

/// The Opus of a WebM recording moved, unchanged, into a CAF file, which `afconvert` decodes
/// (it reads no WebM): `desc` (48 kHz Opus, the channels and pre-skip of `OpusHead`), `pakt` (each
/// packet's size, and its samples when they differ), `data`. No re-encoding, no library.
pub fn webm_to_caf(bytes: &[u8]) -> Option<Vec<u8>> {
    let (head, packets) = webm_opus(bytes)?;
    let channels = head[9] as u32;
    let pre_skip = u16::from_le_bytes([head[10], head[11]]) as i64;
    let frames: Vec<u32> = packets.iter().map(|p| opus_frames(p)).collect();
    if channels == 0 || frames.contains(&0) {
        return None;
    }
    let fixed = frames.iter().all(|&f| f == frames[0]);
    let total: i64 = frames.iter().map(|&f| f as i64).sum();
    let chunk = |out: &mut Vec<u8>, kind: &[u8; 4], body: &[u8]| {
        out.extend_from_slice(kind);
        out.extend_from_slice(&(body.len() as i64).to_be_bytes());
        out.extend_from_slice(body);
    };
    let mut desc = 48000f64.to_be_bytes().to_vec();
    desc.extend_from_slice(b"opus");
    for v in [0, 0, if fixed { frames[0] } else { 0 }, channels, 0] {
        desc.extend_from_slice(&v.to_be_bytes());
    }
    let mut pakt = Vec::new();
    pakt.extend_from_slice(&(packets.len() as i64).to_be_bytes());
    pakt.extend_from_slice(&(total - pre_skip).max(0).to_be_bytes());
    pakt.extend_from_slice(&(pre_skip as i32).to_be_bytes());
    pakt.extend_from_slice(&0i32.to_be_bytes());
    for (p, &f) in packets.iter().zip(&frames) {
        caf_varint(&mut pakt, p.len() as u64);
        if !fixed {
            caf_varint(&mut pakt, f as u64);
        }
    }
    let mut data = vec![0u8; 4];
    for p in &packets {
        data.extend_from_slice(p);
    }
    let mut out = b"caff\x00\x01\x00\x00".to_vec();
    chunk(&mut out, b"desc", &desc);
    chunk(&mut out, b"pakt", &pakt);
    chunk(&mut out, b"data", &data);
    Some(out)
}

/// 16 kHz mono 16-bit WAV of `bytes`, through macOS's `afconvert`; a WebM recording goes through
/// [`webm_to_caf`] first.
pub fn decode(afconvert: &Path, work: &Path, n: u64, bytes: &[u8]) -> Result<Vec<u8>, Refusal> {
    let remuxed;
    let bytes = if is_webm(bytes) {
        remuxed = webm_to_caf(bytes).ok_or_else(|| Refusal(415, earendel_i18n::tr("Formato audio non supportato.").into()))?;
        &remuxed[..]
    } else {
        bytes
    };
    let Some(ext) = container(bytes) else { return Err(Refusal(415, earendel_i18n::tr("Formato audio non supportato.").into())) };
    std::fs::create_dir_all(work).map_err(|e| Refusal(500, e.to_string()))?;
    let tag = format!("{}-{n}", std::process::id());
    let input = work.join(format!("in-{tag}.{ext}"));
    let output = work.join(format!("out-{tag}.wav"));
    let result = (|| {
        std::fs::write(&input, bytes).map_err(|e| Refusal(500, e.to_string()))?;
        let out = Command::new(afconvert)
            .args(["-f", "WAVE", "-d", "LEI16@16000", "-c", "1"])
            .arg(&input)
            .arg(&output)
            .stdin(Stdio::null())
            .output()
            .map_err(|e| Refusal(500, format!("afconvert: {e}")))?;
        if !out.status.success() {
            eprintln!("[earendel-engine] voice: afconvert failed: {}", String::from_utf8_lossy(&out.stderr).trim());
            return Err(Refusal(415, earendel_i18n::tr("Audio non leggibile.").into()));
        }
        std::fs::read(&output).map_err(|e| Refusal(500, e.to_string()))
    })();
    let _ = std::fs::remove_file(&input);
    let _ = std::fs::remove_file(&output);
    result
}

/// whisper.cpp's server: `POST /inference` multipart (`file`, `language`, `response_format`,
/// `temperature`) → `{"text"}`, or with `verbose` its segments with times (the server runs with
/// `-nt`; `no_timestamps=false` turns times on for this request) and the language it detected.
fn transcribe_with(port: u16, wav: &[u8], language: Option<&str>, verbose: bool, timeout: Duration) -> std::io::Result<Value> {
    let boundary = format!("earendel{:x}", std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos()));
    let mut body = Vec::new();
    let format = if verbose { "verbose_json" } else { "json" };
    for (k, v) in [("language", language.unwrap_or("auto")), ("response_format", format), ("temperature", "0.0")] {
        write!(body, "--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n")?;
    }
    if verbose {
        write!(body, "--{boundary}\r\nContent-Disposition: form-data; name=\"no_timestamps\"\r\n\r\nfalse\r\n")?;
    }
    write!(body, "--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n")?;
    body.extend_from_slice(wav);
    write!(body, "\r\n--{boundary}--\r\n")?;
    let mut s = TcpStream::connect_timeout(&([127, 0, 0, 1], port).into(), Duration::from_secs(5))?;
    s.set_read_timeout(Some(timeout))?;
    write!(s, "POST /inference HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: multipart/form-data; boundary={boundary}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len())?;
    s.write_all(&body)?;
    let mut r = BufReader::new(s);
    let mut status = String::new();
    r.read_line(&mut status)?;
    let mut length = None;
    loop {
        let mut line = String::new();
        if r.read_line(&mut line)? == 0 || line == "\r\n" {
            break;
        }
        if let Some((k, v)) = line.split_once(':') {
            if k.trim().eq_ignore_ascii_case("content-length") {
                length = v.trim().parse::<usize>().ok();
            }
        }
    }
    let mut payload = Vec::new();
    match length {
        Some(n) => r.take(n as u64).read_to_end(&mut payload)?,
        None => r.read_to_end(&mut payload)?,
    };
    if status.split_whitespace().nth(1) != Some("200") {
        return Err(std::io::Error::other(format!("{} {}", status.trim(), String::from_utf8_lossy(&payload[..payload.len().min(200)]))));
    }
    let v: Value = serde_json::from_slice(&payload).map_err(std::io::Error::other)?;
    // One line for a text field: whisper puts each segment on a line of its own.
    let line = |t: &Value| t.as_str().unwrap_or("").split_whitespace().collect::<Vec<_>>().join(" ");
    if !verbose {
        return Ok(json!({"text": line(&v["text"])}));
    }
    let segments: Vec<Value> = v["segments"].as_array().into_iter().flatten()
        .map(|s| json!({"start": s["start"].as_f64().unwrap_or(0.0), "end": s["end"].as_f64().unwrap_or(0.0), "text": line(&s["text"])}))
        .collect();
    Ok(json!({"text": line(&v["text"]), "language": v["language"], "duration": v["duration"], "segments": segments}))
}

/// A speech server as a child process on a free loopback port: `{port}` in `args` is replaced by
/// it; ready when `GET ready_path` answers 200.
pub struct ChildServer {
    child: Child,
    port: u16,
}

impl ChildServer {
    pub fn spawn(program: &Path, args: &[String], ready_path: &str, log: &Path, wait: Duration) -> Result<ChildServer, String> {
        let port = TcpListener::bind(("127.0.0.1", 0)).and_then(|l| l.local_addr()).map_err(|e| e.to_string())?.port();
        let args: Vec<String> = args.iter().map(|a| a.replace("{port}", &port.to_string())).collect();
        let log = std::fs::OpenOptions::new().create(true).append(true).open(log).map_err(|e| format!("{}: {e}", log.display()))?;
        let child = Command::new(program)
            .args(&args)
            .stdin(Stdio::null())
            .stdout(log.try_clone().map_err(|e| e.to_string())?)
            .stderr(log)
            .spawn()
            .map_err(|e| format!("{}: {e}", program.display()))?;
        let mut server = ChildServer { child, port };
        let deadline = Instant::now() + wait;
        loop {
            if let Ok(r) = http::call(port, "GET", ready_path, None, Some(Duration::from_secs(2))) {
                if r.status == 200 {
                    return Ok(server);
                }
            }
            if !server.alive() {
                return Err(format!("{} exited before it was ready", program.display()));
            }
            if Instant::now() > deadline {
                server.stop();
                return Err(format!("{} not ready after {} s", program.display(), wait.as_secs()));
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }
}

impl Running for ChildServer {
    fn port(&self) -> u16 {
        self.port
    }
    fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
    fn stop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for ChildServer {
    fn drop(&mut self) {
        self.stop();
    }
}

/// What a side says while its weights download (`percent` of the piece).
pub fn still_downloading(stt: bool, percent: f64) -> String {
    let p = percent.clamp(0.0, 100.0).floor() as u64;
    if stt {
        trf!("La voce si sta ancora scaricando ({}%): per ora scrivi il messaggio.", p)
    } else {
        trf!("La voce si sta ancora scaricando ({}%): la risposta resta scritta nella chat.", p)
    }
}

/// [`from_manifest_in`] with the person's support folder and no download progress.
pub fn from_manifest(dir: &Path, work: PathBuf, logs: &Path) -> Option<VoiceConfig> {
    from_manifest_in(dir, work, logs, &crate::settings::support_dir(), None)
}

/// The voice the app ships, from `<dir>/voice.json` (written by `scripts/bundle-voice.sh`):
/// `{"idle_seconds", "stt": Side, "tts": Side}`, a missing side being off. A side is
/// `{"name", "program", "args", "ready", "need_gb", "start_timeout_s", "piece"?}`: `program` relative
/// to `dir`, `{dir}` and `{port}` replaced in `args`, and `{stt}`/`{tts}` by the folder its `piece`
/// (its weights, [`crate::pieces`]) is used from: `support`'s verified copy, else the app's. Each
/// server's output goes to `<logs>/voice-<stt|tts>.log`. `percent(piece id)` is how far its download
/// is. `None` when the file is missing or unreadable (logged).
pub fn from_manifest_in(dir: &Path, work: PathBuf, logs: &Path, support: &Path, percent: Option<Arc<dyn Fn(&str) -> Option<f64> + Send + Sync>>) -> Option<VoiceConfig> {
    let path = dir.join("voice.json");
    let text = std::fs::read_to_string(&path).ok()?;
    let v: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(e) => {
            eprintln!("[earendel-engine] voice: {}: {e}", path.display());
            return None;
        }
    };
    let mut cfg = VoiceConfig::new(work);
    if let Some(s) = v["idle_seconds"].as_u64() {
        cfg.idle = Duration::from_secs(s.max(10));
    }
    let side = |key: &'static str, name: &'static str| -> (Option<Service>, Option<crate::pieces::Piece>) {
        let s = &v[key];
        let Some(program) = s["program"].as_str().map(|p| dir.join(p)) else { return (None, None) };
        let Some(raw) = s["args"].as_array().map(|a| a.iter().filter_map(|a| a.as_str()).map(|a| a.replace("{dir}", &dir.display().to_string())).collect::<Vec<String>>()) else { return (None, None) };
        let piece = crate::pieces::from_voice_side(s, dir);
        let ready = s["ready"].as_str().unwrap_or("/").to_string();
        let wait = Duration::from_secs(s["start_timeout_s"].as_u64().unwrap_or(120));
        let log = logs.join(format!("voice-{key}.log"));
        eprintln!("[earendel-engine] voice: {key} is {} ({})", s["name"].as_str().unwrap_or(name), program.display());
        let (p, support, folder) = (piece.clone(), support.to_path_buf(), dir.to_path_buf());
        let launch: Launch = Arc::new(move || {
            let place = match &p {
                Some(p) => p.located(&support).ok_or_else(|| format!("{} is not on this Mac yet", p.id))?,
                None => folder.clone(),
            };
            let args: Vec<String> = raw.iter().map(|a| a.replace(&format!("{{{key}}}"), &place.display().to_string())).collect();
            ChildServer::spawn(&program, &args, &ready, &log, wait).map(|c| Box::new(c) as Box<dyn Running>)
        });
        (Some(Service { name, need_gb: s["need_gb"].as_f64().unwrap_or(2.0), launch }), piece)
    };
    let (stt, stt_piece) = side("stt", "transcription");
    let (tts, tts_piece) = side("tts", "speech");
    cfg.stt = stt;
    cfg.tts = tts;
    cfg.pieces = stt_piece.iter().chain(tts_piece.iter()).cloned().collect();
    if !cfg.pieces.is_empty() {
        let support = support.to_path_buf();
        cfg.waiting = Some(Arc::new(move |stt: bool| {
            let piece = if stt { stt_piece.as_ref() } else { tts_piece.as_ref() }?;
            if piece.missing(&support) && !piece.wanted(&support) {
                if let Err(e) = crate::pieces::Piece::choose_voice(&support) {
                    eprintln!("[earendel-engine] voice: the person's choice not written: {e}");
                }
            }
            piece.missing(&support).then(|| percent.as_ref().and_then(|f| f(&piece.id)).unwrap_or(0.0))
        }));
    }
    Some(cfg)
}
