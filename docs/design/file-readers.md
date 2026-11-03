# File readers: recordings, videos, scans and the other files people keep on a Mac

Status: 2026-11-03, branch `ai/final27-file-readers` (from `ai/big-tables`, which contains
`ai/final27`). Items 1–3 are built and tested; items 4–7 are designed here and not built yet.
Measurements in §5 come from the tests in `host/crates/media/tests/`, `host/crates/documents/tests/`
and a by-hand run noted there. No model, app or live suite was run: whisper and the vision model are
fakes in every test.

## Riassunto per Giuseppe

- Arc ora legge **registrazioni audio** (mp3, m4a, wav, aac, flac, aiff, caf): le decodifica con
  AVFoundation di macOS, le taglia in pezzi da 2 minuti nei momenti di silenzio e le fa trascrivere
  dal whisper.cpp già incluso nell'app. Risultato: trascrizione con i tempi `[mm:ss]` e la lingua.
- Arc legge **video** (mp4, mov, m4v): la traccia audio come sopra, più fino a 8 fotogrammi chiave
  presi dove l'immagine cambia, descritti dal modello visivo locale (qwen3-vl). Nessun ffmpeg: solo
  AVFoundation.
- Arc legge i **PDF scansionati**: una pagina senza testo passa al riconoscimento del testo di macOS
  (Vision, italiano e inglese). Anche `view_image` nei lavori ora dà il testo esatto dell'immagine.
- Tutto resta sul Mac, niente da scaricare: un piccolo programma Swift (`earendel-media`) usa i
  framework di Apple. Un file viene letto una volta sola e la lettura resta in cache.
- In chat l'allegato arriva già trascritto; nei lavori `read_file` restituisce la trascrizione per
  pagine. Stessa lettura per modelli locali e cloud (è testo).
- Poi (§6): posta e calendari (.eml, .mbox, .ics, .vcf), vecchi formati di testo con `textutil`
  di macOS (.doc, .rtf, .odt, .webarchive) ed ePub, archivi zip/tar.gz (elenco e file leggibili, con
  limiti), JSON/JSONL/Parquet/SQLite come tabelle per `query_table`.

## 1. What the reference agents read today

- **Claude Code** (tools reference, read 2026-11-02, `tool-parity.md` §2): `Read` returns text,
  images (shown to the model), PDFs by page range and notebooks. No audio or video; other formats
  through `Bash` and whatever programs are installed.
- **Codex CLI** (`tool-parity.md` §2): `view_image` for a local image; everything else through
  `exec_command`. No audio, video or OCR of its own.
- **Anthropic's skills** (SKILL.md files of the installed skills, read 2026-11-03): `pdf` reads text
  and tables with pypdf and pdfplumber and OCRs scanned PDFs with pytesseract over pdf2image
  ("Extract Text from Scanned PDFs"); `docx` reads with `pandoc -t markdown`; `xlsx` with
  `markitdown`, openpyxl and pandas; `pptx` with its `slide_text.py` (python-pptx). None reads audio
  or video.

So Earendel already matched them on text, PDF, Office, notebooks and images (via the local vision
model, so text-only and cloud models can use an image). Audio, video and scanned PDFs go beyond them;
on a Mac they can be read offline with what the system ships.

## 2. Choices per type

| Type | Reader | License | Version | Offline | Why this one |
|---|---|---|---|---|---|
| Audio decode | AVFoundation `AVAssetReader` (16 kHz mono PCM) in `earendel-media`; `afconvert` stays in the engine | macOS system framework | macOS 13+ | yes | every format listed, no dependency; ffmpeg would add an LGPL/GPL binary for nothing |
| Speech | whisper.cpp `whisper-server` already bundled (large-v3-turbo q5_0, Core ML encoder, Silero VAD) through the engine's `/v1/audio/transcriptions` | MIT | v1.9.5, commit `d1be6fde`, model rev `5359861c` (scripts/bundle-voice.sh, checksums there) | yes | the dictation's own model; `verbose_json` with `no_timestamps=false` gives segments with times and the detected language |
| Video frames | AVFoundation `AVAssetImageGenerator`, scene change from 32×32 grey thumbnails | system | macOS 13+ | yes | no ffmpeg; reads H.264/HEVC/ProRes as the system does |
| Frame description | `qwen3-vl:8b` (already installed) through the engine's `/api/chat`, same 256K context as the chat's image filter so it never reloads | Apache-2.0 | registry tag `qwen3-vl:8b` | yes | the vision model Earendel already uses |
| OCR | Vision `VNRecognizeTextRequest` (accurate, it-IT + en-US, language correction); PDF pages drawn by PDFKit at ~200 dpi | system | macOS 13+ | yes | better than Tesseract on Italian print in Apple's own tests, nothing to download; Tesseract (Apache-2.0) would need models and a build |
| Mail (§6) | own RFC 5322/MIME parser in Rust (`mail-parser` crate, Apache-2.0/MIT, considered) | — | not chosen yet | yes | — |
| `.doc .rtf .odt .webarchive .html` (§6) | `/usr/bin/textutil -convert txt` | system | macOS | yes | ships with macOS; ePub is a zip of XHTML (zip + quick-xml, already pinned) |

The only new crate is `base64 =0.22.1` (MIT/Apache-2.0), already in Cargo.lock through other crates.

## 3. How it works

- `host/crates/media` (Rust) runs the Swift helper `earendel-media` (source
  `host/crates/media/swift/earendel-media.swift`, built and signed by `build-mac-app.sh` into
  `Resources/`, found beside the running program or by `EARENDEL_MEDIA_BIN`). Commands: `probe`,
  `audio`, `frames`, `ocr`, `ocr-pdf`. Each run is a child with a time limit derived from the
  file's length; a hostile file costs a process.
- Audio: one WAV of the whole track (32 KB a second; 4 hours = 460 MB on disk, at most), cut into
  pieces of at most 120 s at the quietest tenth of a second in each piece's last 8 s, each sent to
  the engine with `response_format=verbose_json`. Segment times are moved by the piece's start;
  `[BLANK_AUDIO]`-like fillers are dropped; the language is the one spoken longest. Progress is a
  callback per piece and per frame (host and job log lines).
- Video: the same for its sound, then up to 8 keyframes: about 6 candidates per wanted frame spread
  over the length, the first one and those after the largest visual changes kept, never two closer
  than 1/16 of the length and never one that barely changed (a still talk gives one frame).
- A reading is cached by the file's sha256 in `Application Support/Earendel/media` (format
  versioned). A reading with a part missing because a model did not answer is not cached.
- Text for the model: a header (`riunione.m4a: registrazione audio, 12:04, lingua italiano.
  Trascrizione (whisper, sul Mac) con i tempi:`), then one line per segment and per keyframe in time
  order (`[03:12] …`, `[03:15] [fotogramma] …`), then what is missing and why. Italian or English by
  Earendel's language.
- Scanned PDFs: `earendel-documents::extract` OCRs the pages with fewer than 20 characters of text
  layer after the parser ran; the page header says `text read from the scanned image (OCR)`.

Where it is used:

- **Job** (local and cloud models alike, the tool table is shared): `read_file` on an audio or video
  file in `build/in/` or the project returns the transcript by page, like a document; an attached
  recording up to 512 MB is kept for it (not copied into `build/in/`, whose limit is 1 MiB). The
  opening lists it as «an audio file; read_file returns its transcript with times». `view_image`
  adds `text`, the image's exact text by OCR. Scanned PDFs read through OCR in `read_file`.
- **Chat**: `serve.py` replaces Open WebUI's upload transcription with the host's route
  `POST /earendel/media` (`media_route.rs`, local key, uploads folder only) and adds the video types
  to `AUDIO_STT_SUPPORTED_CONTENT_TYPES`, so a video is read like a recording; the stored document
  is the transcript, which `context_budget.py` handles like any document. Open WebUI's PDF loader
  asks the same route to OCR the pages that came out empty. What the host cannot read goes to Open
  WebUI's own path, as before.
- The chat's routing rules were not changed: a question about an attached recording or video still
  reaches the classifier (rule tests and the bench routing guard expect it).

## 4. Limits

- Media file at most 4 GB; audio transcribed up to 4 hours (noted when cut); 8 keyframes; 200 OCR
  pages per document.
- Speech needs the engine's whisper (the voice bundle); without it the reading says
  «trascrizione non riuscita» and is not cached. Keyframes need the vision model; without it they are
  left out and said so.
- Open WebUI's upload waits for the reading: a long recording keeps the attachment spinning for
  minutes (about 1 minute per 20 minutes of speech, estimated from LEARNINGS 2026-11-01, not measured
  on a long file). There is no progress bar in the chat yet, only host log lines.
- Not done: OCR of images attached in chat (the vision model already reads their text); mixed PDF
  pages with a short text layer over a scan (only pages under 20 characters are OCRed).

## 5. Measurements (M2 Max, test builds)

From `cargo test -p earendel-media --test media -- --nocapture` and `-p earendel-documents`:

| What | Time |
|---|---|
| Decode a 3.4 s spoken sentence: aiff, m4a (AAC), flac, wav, aac (ADTS), caf (IMA4) | 0.17–0.22 s each (helper start included) |
| A 252 s WAV, 3 pieces, fake whisper | 0.60 s (decode, cut, three requests) |
| A 6 s video: probe, sound, 3 keyframes, fake whisper and vision | 0.42 s |
| OCR, one 1400×600 image | 0.26 s (the first call in a session took 25.7 s once: Vision loading its model) |
| OCR, two scanned A4 pages at 200 dpi | 0.52 s |
| A 2-page scanned PDF through `earendel-documents::extract` | included in a 4.0 s test with two Swift compiles |

### 5.1 Long files (by hand, release-like `swiftc -O` helper, generated files)

| What | Time | Peak memory |
|---|---|---|
| Decode 1 h of AAC (8.5 MB .m4a) to a 115 MB 16 kHz WAV | 0.85 s | 24 MB |
| Keyframes of a 10 min 320×240 video (scenes change at 200 s and 400 s) | 0.46 s, frames at 6.3, 206.3, 406.3 s | 41 MB |

whisper's own time on a long file was not measured here (no model runs in this work): about 20x
real time is expected from LEARNINGS 2026-11-01, so one hour ≈ 3 minutes in 30 pieces.

## 6. Mail, calendars, old text formats, ePub, archives and data files (built 2026-11-03)

Branch `ai/final28-file-readers-2`. All in `earendel-documents` (`src/more.rs`) except item 7, in
`earendel-tables` (`src/records.rs`); the job's `read_file` and `query_table` and the chat (host route
`POST /earendel/media`, `serve.py` document loader) use them. Tests: `host/crates/documents/tests/more.rs`,
`host/crates/tables/tests/tables.rs`, `tests/test_file_readers_chat.py`; every fixture made in the test.

4. **Mail and calendars**: `.eml` as From/To/Cc/Date/Subject (RFC 2047 words decoded), the
   attachments listed by name, type and decoded size, then the body (plain text preferred, else HTML
   as text; base64, quoted-printable, any charset through encoding_rs); `.mbox` one message per page
   (`>From ` unescaped); `.ics` events and to-dos in time order with time zone, place, repeat rule,
   organizer and notes; `.vcf` one line per contact (vCard 2.1 quoted-printable too). Own parsers: a
   few hundred lines, no new crate (`base64` and `encoding_rs` were already in Cargo.lock).
5. **textutil formats**: `.doc`, `.rtf`, `.odt`, `.webarchive` through `/usr/bin/textutil -noload
   -nostore -convert txt` (format sniffed from the bytes, never the name; nothing fetched). `.html`
   is left out on purpose: in a project it is source code and read as such. **ePub**: the spine's
   XHTML in reading order, one chapter per page, the title first.
6. **Archives**: `.zip`, `.tar`, `.tar.gz`, `.tgz`: a listing (path, size, why a member is not opened)
   then up to 40 readable members (the documents above and text files) each under its path; no
   archive inside an archive. A member with `..`, an absolute path, a drive letter or a link is listed
   and never opened; every byte inflated counts against the 64 MB budget whatever the archive declares
   (an 80 MB zip bomb of zeros is refused); nothing is written to disk.
7. **JSON, JSON Lines, Parquet, SQLite as tables**: `query_table` and the chat's table path accept
   `.json` (a top-level array, else the longest array of objects inside, nested fields as `a.b`),
   `.jsonl`/`.ndjson` (streamed twice: fields, then rows), `.parquet` (DuckDB's Parquet reader compiled
   in with the crate's `parquet` feature, no extension loaded at run time) and SQLite `.sqlite`,
   `.sqlite3`, `.db` (rusqlite `=0.40.0` read-only, the same build earendel-web uses; every table, the
   file never written). Each becomes a CSV in the work folder and is typed by the existing importer,
   so cards, decimals, dates and the read-only query rules are the same as for a CSV. In chat a plain
   `.json` stays text (a config file is read, not queried); `.jsonl`, Parquet and SQLite go to the
   host's card.

Measured: 5,000 JSON lines carded and queried in 0.20 s; the four textutil formats 0.1–0.3 s each
(debug test build).
