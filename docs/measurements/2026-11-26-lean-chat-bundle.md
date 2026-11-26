# A leaner chat bundle (2026-11-26)

Source: the chat part (`Contents/Resources/open-webui`) of `dist-fix-02b1e52a/Earendel.app`, copied read-only.
Each step was rebuilt with `scripts/bundle-open-webui.sh` (ad hoc signed) and passed `tests/test_chat_bundle.py`,
with and without the voice: start as the host starts it, pin with the app's `earendel-setup pin-chat-models`,
sign-in, models, completions (plain, streamed, native tools with web search through the host's route and
write_file, a small file whole and a 208 KB file searched in Chroma), uploads of txt, md, html, csv, xlsx, xls,
docx, pptx, pdf and png, history search, and (voice run) dictation and speech through the engine's routes.

| step | commit | what goes | unpacked | zipped |
|---|---|---|---|---|
| shipped | — | — | 2325 MB | 712 MB |
| 1 | b54bf829 | frontend `*.map` (browser devtools only); the lock filtered by `packaging/open-webui/exclude.txt` | 2242 | 691 |
| 2 | 83d7352a | kubernetes, Postgres, OpenSearch, MySQL clients (only `DATABASE_URL`/`VECTOR_DB` reach them) | 2140 | 675 |
| 3 | c89c8ffd | torch, transformers, sentence-transformers, scikit-learn, scipy, pyarrow, faster-whisper, own deps | 979 | 357 |
| 4 | 4d68d5d4 | the distributions' own `tests/` folders | 917 | 341 |

The chat answers `/health` in about 5–7 s after step 3, 15–60 s before (same Mac, same harness).

## The 40 largest top-level entries of the shipped `site-packages`

MB on disk; "imported" means imported while the harness ran (`--trace-imports`).

| MB | imported | entry | what it is for | outcome |
|---|---|---|---|---|
| 619 | yes | torch | local models (sentence-transformers, Whisper, TTS); Open WebUI's MPS probe, in a try | removed (3) |
| 232 | yes | open_webui | the chat; `frontend/` 226 MB: `_app` 124 (50 without maps), pyodide 59, wasm 21, assets 21 | kept; maps removed (1) |
| 127 | no | cv2 | OpenCV for rapidocr (PDF image OCR) | kept: stop item |
| 114 | yes | pyarrow | pandas' optional Arrow back end, imported only because present | removed (3) |
| 99 | yes | scipy | scikit-learn, sentence-transformers | removed (3) |
| 87 | yes | transformers | local TTS, sentence-transformers; langchain_text_splitters imports it in a try | removed (3) |
| 79 | no | kubernetes | chromadb's distributed mode | removed (2) |
| 72 | no | onnxruntime | rapidocr's engine; chromadb's default embedder (unused: the engine embeds) | kept: stop item |
| 69 | yes | sympy | torch | removed (3) |
| 68 | yes | pandas | the .xls fallback in serve.py, Open WebUI's Excel loader | kept |
| 51 | yes | chromadb_rust_bindings | the vector store | kept |
| 47 | no | av | faster-whisper's audio decoding | removed (3) |
| 47 | yes | sklearn | sentence-transformers | removed (3) |
| 42 | yes | grpc | chromadb's telemetry exporter, imported at start | kept |
| 33 | no | rapidocr | Admin › Documents › PDF image OCR (its models ship inside, works offline) | kept: stop item |
| 33 | yes | numpy | chromadb, pandas | kept |
| 25 | yes | cryptography | auth, Fernet, OAuth libraries | kept |
| 21 | yes | botocore | the S3 storage provider, imported at start | kept |
| 20 | yes | lxml | bs4, docx and pptx readers | kept |
| 18 | yes | sqlalchemy | the database | kept |
| 17 | no | psycopg_binary | Postgres | removed (2) |
| 16 | no | networkx | torch | removed (3) |
| 15 | yes | PIL | images | kept |
| 13 | no | primp | ddgs: Admin › Web search › DuckDuckGo (works with internet) | kept: stop item |
| 11 | yes | google | Cloud Storage provider, protobuf | kept |
| 10 | yes | azure | Blob storage provider, imported at start | kept |
| 8.5 | yes | tokenizers | chromadb (required), transformers | kept |
| 8.5 | yes | pygments | rich | kept |
| 7.4 | yes | langsmith | langchain_core | kept |
| 7.4 | no | hf_xet | Hugging Face downloads (the chat is offline) | removed (3) |
| 7.2 | no | openai | an Open WebUI dependency, no import found | kept: small, lazy use not ruled out |
| 6.7 | yes | huggingface_hub | tokenizers, model paths | kept |
| 6.6 | no | shapely | rapidocr | kept: stop item |
| 6.1 | no | ctranslate2 | faster-whisper | removed (3) |
| 5.9 | yes | black's mypyc library | code formatting | kept |
| 5.8 | no | setuptools | torch; pkg_resources | kept: small, lazy use not ruled out |
| 5.4 | yes | chromadb | the vector store | kept |
| 5.4 | yes | wcwidth | ftfy | kept |
| 5.1 | yes | langchain_classic | retrievers | kept |
| 5.1 | yes | redis | the session store module, imported at start | kept |

## Why the torch stack could go: the Admin options already failed offline

Probe on the shipped chat and on step 3 (same harness, signed in as the admin), switching each option on:

| option | shipped bundle | step 3 |
|---|---|---|
| local embedding (sentence-transformers) | setting saved; loading fails: "Cannot find an appropriate cached snapshot folder … outgoing traffic has been disabled" | refused: 500 "Error updating embedding configuration" |
| reranking (CrossEncoder) | setting saved; "Error loading reranking model" (no cached snapshot) | the same |
| local Whisper | transcription 500: no cached snapshot (`HF_HUB_OFFLINE`) | transcription 500: no module `faster_whisper` |
| local TTS (transformers) | 500 | 500 |
| text splitter Token (Transformers) | upload fails: "couldn't connect to huggingface.co … cached files" | upload fails: no module `transformers` |

Torch's other import sites on the upload path (`routers/retrieval.py:531`, `:1196`) run only when the device is
CUDA, never on a Mac.
The host always sets `OFFLINE_MODE` and no weights ship, so none of these could work for a person. Earendel has
embedded with the engine since 0.1.0 (`RAG_EMBEDDING_ENGINE=ollama`) and speaks through the engine's voice.

## Stop items: visible features kept, with their cost

- PDF image OCR in Admin › Documents (rapidocr, OpenCV, onnxruntime, shapely, pyclipper): about 240 MB. Run
  offline on the shipped bundle and on step 4 with a scanned page: both read "HARBOUR CODE 4417". The host's OCR
  covers pages without text; this option also reads pictures inside text pages.
- pyodide (59 MB): the page's code worker (`$pyodideWorker`: Run on code blocks, code interpreter). Not run here.
- frontend/wasm (21 MB): onnxruntime-web for Kokoro, the browser TTS in Settings › Audio; it fetches its model
  from Hugging Face, so it needs internet. Not run here.
- ddgs and primp (13 MB): DuckDuckGo as a search engine in Admin (needs internet).

## Outside the harness

MCP tool servers (the connectors and the session search) are not running here; Open WebUI's MCP client module
is imported in the trace, but no tool server was called.

## Not done

- Bytecode without `.py` sources: tracebacks and `inspect.getsource` would break, for a gain not measured.
- Two OpenCV wheels share one `cv2/` folder; dropping one of them saves nothing.
