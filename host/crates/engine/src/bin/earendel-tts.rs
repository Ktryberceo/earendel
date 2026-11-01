//! `earendel-tts`: Arc's voice, a Kokoro v1.0 model through sherpa-onnx's C API (Apache-2.0),
//! loaded with `dlopen` from the folder the app bundles it in. The engine starts it on the first
//! `/v1/audio/speech` and stops it when idle (`earendel_engine::voice`).
//!
//!   earendel-tts --port N --lib <libsherpa-onnx-c-api.dylib> --model <dir> [--threads N] [--provider cpu|coreml]
//!
//! `GET /` answers 200 once the server listens; `POST /speech` `{"text", "voice", "speed"}`
//! answers a 16-bit mono WAV. One model per language is loaded when first asked for (the
//! language is a model setting in sherpa-onnx, read with espeak-ng).

use earendel_engine::http::{self, Request, Response};
use earendel_engine::tts::{kokoro_voice, speakable, wav};
use serde_json::Value;
use std::collections::HashMap;
use std::ffi::{c_char, c_void, CString};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::sync::{Arc, Mutex};

// sherpa-onnx v1.13.8 c-api.h, field for field.
#[repr(C)]
struct Vits { model: *const c_char, lexicon: *const c_char, tokens: *const c_char, data_dir: *const c_char, noise_scale: f32, noise_scale_w: f32, length_scale: f32, dict_dir: *const c_char }
#[repr(C)]
struct Matcha { acoustic_model: *const c_char, vocoder: *const c_char, lexicon: *const c_char, tokens: *const c_char, data_dir: *const c_char, noise_scale: f32, length_scale: f32, dict_dir: *const c_char }
#[repr(C)]
struct Kokoro { model: *const c_char, voices: *const c_char, tokens: *const c_char, data_dir: *const c_char, length_scale: f32, dict_dir: *const c_char, lexicon: *const c_char, lang: *const c_char }
#[repr(C)]
struct Kitten { model: *const c_char, voices: *const c_char, tokens: *const c_char, data_dir: *const c_char, length_scale: f32 }
#[repr(C)]
struct Zipvoice { tokens: *const c_char, encoder: *const c_char, decoder: *const c_char, vocoder: *const c_char, data_dir: *const c_char, lexicon: *const c_char, feat_scale: f32, t_shift: f32, target_rms: f32, guidance_scale: f32 }
#[repr(C)]
struct Pocket { lm_flow: *const c_char, lm_main: *const c_char, encoder: *const c_char, decoder: *const c_char, text_conditioner: *const c_char, vocab_json: *const c_char, token_scores_json: *const c_char, voice_embedding_cache_capacity: i32 }
#[repr(C)]
struct Supertonic { duration_predictor: *const c_char, text_encoder: *const c_char, vector_estimator: *const c_char, vocoder: *const c_char, tts_json: *const c_char, unicode_indexer: *const c_char, voice_style: *const c_char }
#[repr(C)]
struct ModelConfig { vits: Vits, num_threads: i32, debug: i32, provider: *const c_char, matcha: Matcha, kokoro: Kokoro, kitten: Kitten, zipvoice: Zipvoice, pocket: Pocket, supertonic: Supertonic }
#[repr(C)]
struct TtsConfig { model: ModelConfig, rule_fsts: *const c_char, max_num_sentences: i32, rule_fars: *const c_char, silence_scale: f32 }
#[repr(C)]
struct Generated { samples: *const f32, n: i32, sample_rate: i32 }

type Create = unsafe extern "C" fn(*const TtsConfig) -> *const c_void;
type Generate = unsafe extern "C" fn(*const c_void, *const c_char, i32, f32) -> *const Generated;
type FreeAudio = unsafe extern "C" fn(*const Generated);

struct Lib {
    create: Create,
    generate: Generate,
    free_audio: FreeAudio,
}

fn load(path: &Path) -> Result<Lib, String> {
    let c = CString::new(path.as_os_str().as_encoded_bytes()).map_err(|e| e.to_string())?;
    // SAFETY: dlopen/dlsym with NUL-terminated names; the symbols' types are c-api.h's.
    unsafe {
        let h = libc::dlopen(c.as_ptr(), libc::RTLD_NOW | libc::RTLD_LOCAL);
        if h.is_null() {
            return Err(format!("dlopen {}", path.display()));
        }
        let sym = |name: &str| {
            let n = CString::new(name).unwrap();
            let p = libc::dlsym(h, n.as_ptr());
            if p.is_null() { Err(format!("{name} missing")) } else { Ok(p) }
        };
        Ok(Lib {
            create: std::mem::transmute::<*mut c_void, Create>(sym("SherpaOnnxCreateOfflineTts")?),
            generate: std::mem::transmute::<*mut c_void, Generate>(sym("SherpaOnnxOfflineTtsGenerate")?),
            free_audio: std::mem::transmute::<*mut c_void, FreeAudio>(sym("SherpaOnnxDestroyOfflineTtsGeneratedAudio")?),
        })
    }
}

/// One loaded model (a language). sherpa-onnx's object is used by one request at a time.
struct Model(*const c_void);
unsafe impl Send for Model {}

struct Server {
    lib: Lib,
    dir: PathBuf,
    threads: i32,
    provider: String,
    models: Mutex<HashMap<&'static str, Model>>,
}

fn s(p: &Path) -> CString {
    CString::new(p.as_os_str().as_encoded_bytes()).unwrap_or_default()
}

impl Server {
    fn model(&self, lang: &'static str, models: &mut HashMap<&'static str, Model>) -> Result<*const c_void, String> {
        if let Some(m) = models.get(lang) {
            return Ok(m.0);
        }
        let d = &self.dir;
        let (model, voices, tokens, data, dict, lexicon) =
            (s(&[d.join("model.int8.onnx"), d.join("model.onnx")].into_iter().find(|p| p.is_file()).unwrap_or_else(|| d.join("model.onnx"))), s(&d.join("voices.bin")), s(&d.join("tokens.txt")), s(&d.join("espeak-ng-data")), s(&d.join("dict")), s(&d.join("lexicon-us-en.txt")));
        let (lang_c, cpu) = (CString::new(lang).unwrap(), CString::new(self.provider.as_str()).unwrap_or_default());
        // SAFETY: every field is a pointer, int or float, for which zero is "unset" in sherpa-onnx.
        let mut cfg: TtsConfig = unsafe { std::mem::zeroed() };
        cfg.model.kokoro = Kokoro { model: model.as_ptr(), voices: voices.as_ptr(), tokens: tokens.as_ptr(), data_dir: data.as_ptr(), length_scale: 1.0, dict_dir: if d.join("dict").is_dir() { dict.as_ptr() } else { std::ptr::null() }, lexicon: if d.join("lexicon-us-en.txt").is_file() { lexicon.as_ptr() } else { std::ptr::null() }, lang: lang_c.as_ptr() };
        cfg.model.num_threads = self.threads;
        cfg.model.provider = cpu.as_ptr();
        cfg.max_num_sentences = 1;
        cfg.silence_scale = 0.2;
        let started = std::time::Instant::now();
        // SAFETY: cfg and the strings it points to live until the call returns.
        let tts = unsafe { (self.lib.create)(&cfg) };
        if tts.is_null() {
            return Err(format!("model not loaded from {}", d.display()));
        }
        eprintln!("[earendel-tts] {lang} loaded in {:.1} s", started.elapsed().as_secs_f64());
        models.insert(lang, Model(tts));
        Ok(tts)
    }

    fn speech(&self, body: &Value) -> Result<Vec<u8>, String> {
        let text = speakable(body["text"].as_str().unwrap_or(""));
        if text.is_empty() {
            return Err("nothing to say".into());
        }
        let voice = kokoro_voice(body["voice"].as_str().unwrap_or(""));
        let speed = body["speed"].as_f64().unwrap_or(1.0).clamp(0.5, 2.0) as f32;
        let mut models = self.models.lock().unwrap_or_else(|e| e.into_inner());
        let tts = self.model(voice.lang, &mut models)?;
        let text = CString::new(text).map_err(|e| e.to_string())?;
        // SAFETY: tts is a live object; the audio is copied before it is freed.
        unsafe {
            let audio = (self.lib.generate)(tts, text.as_ptr(), voice.sid, speed);
            if audio.is_null() || (*audio).n <= 0 {
                return Err("no audio generated".into());
            }
            let samples = std::slice::from_raw_parts((*audio).samples, (*audio).n as usize).to_vec();
            let rate = (*audio).sample_rate as u32;
            (self.lib.free_audio)(audio);
            Ok(wav(&samples, rate))
        }
    }
}

fn arg(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let (Some(port), Some(lib), Some(dir)) = (arg(&args, "--port").and_then(|p| p.parse::<u16>().ok()), arg(&args, "--lib"), arg(&args, "--model")) else {
        eprintln!("usage: earendel-tts --port N --lib <libsherpa-onnx-c-api> --model <dir> [--threads N]");
        std::process::exit(2);
    };
    let lib = match load(Path::new(&lib)) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("[earendel-tts] {e}");
            std::process::exit(1);
        }
    };
    let threads = arg(&args, "--threads").and_then(|t| t.parse().ok()).unwrap_or(4);
    let server = Arc::new(Server { lib, dir: PathBuf::from(dir), threads, provider: arg(&args, "--provider").unwrap_or_else(|| "cpu".into()), models: Mutex::new(HashMap::new()) });
    // Italian loaded before the first request: the first sentence should not wait for it.
    if let Err(e) = server.model("it", &mut server.models.lock().unwrap()) {
        eprintln!("[earendel-tts] {e}");
        std::process::exit(1);
    }
    let listener = match TcpListener::bind(("127.0.0.1", port)) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("[earendel-tts] 127.0.0.1:{port}: {e}");
            std::process::exit(1);
        }
    };
    let handler: http::Handler = Arc::new(move |req: Request| match (req.method.as_str(), req.path()) {
        ("GET", "/") => Response::raw(200, "text/plain", b"ok".to_vec()),
        ("POST", "/speech") => match serde_json::from_slice::<Value>(&req.body).map_err(|e| e.to_string()).and_then(|b| server.speech(&b)) {
            Ok(audio) => Response::raw(200, "audio/wav", audio),
            Err(e) => Response::error(400, &e),
        },
        _ => Response::error(404, "not found"),
    });
    http::serve(listener, handler, Arc::new(AtomicBool::new(false)));
}
