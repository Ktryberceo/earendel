"""Download the first-launch models and report honest, machine-readable progress.

Ollama owns partial blobs and resumes them on the next pull. Only startup warms
models; optional Heavy installation never competes with a chat for inference.
"""
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import resident_model as resident
import heavy_model

LIGHT, MEDIUM, HEAVY = resident.CHAT_MODELS
REQUIRED = (LIGHT, MEDIUM, "qwen3-embedding:4b", "qwen3-vl:8b")
LABELS = {LIGHT: "Arc Light", MEDIUM: "Arc Medium", HEAVY: "Arc Heavy",
          REQUIRED[2]: "Documenti", REQUIRED[3]: "Immagini"}
# Rounded-up sizes of the current weights, plus a separate working-space reserve.
SIZES = dict(zip((*REQUIRED, HEAVY), (6.7, 17.8, 2.6, 6.2, 22.7)))
# Light/Medium default tags are MLX nvfp4 weights. On M1/M2 GPUs Ollama 0.40.x's
# MLX runner panics or stalls mid-generation, so Earendel installs the GGUF
# (llama.cpp Metal) weights of the same models under the pinned names.
# Heavy too (M1.7, 2026-10-18): its MLX build panicked under long job sequences on Ollama
# 0.40.6; the GGUF build ran the measured hours of Heavy jobs without an engine error
# (docs/research/m1-7-heavy-engine/README.md).
SOURCES = {LIGHT: "qwen3.5:9b-q4_K_M", MEDIUM: "qwen3.8:27b-q4_K_M",
           HEAVY: "qwen3.6:35b-a3b-coding-mtp-q4_K_M"}


def report(phase, message, detail="", percent=None):
    print("EARENDEL_MODEL " + json.dumps(dict(phase=phase, message=message,
          detail=detail, percent=percent), ensure_ascii=False), flush=True)


def installed():
    """Installed model names mapped to their weight format (gguf, safetensors)."""
    with urllib.request.urlopen(resident.OLLAMA_URL + "/api/tags", timeout=10) as response:
        return {item.get("name"): (item.get("details") or {}).get("format")
                for item in json.load(response).get("models", [])}


def current(model, models):
    return model in models and (model not in SOURCES or models[model] == "gguf")


def ollama(path, body, method="POST"):
    request = urllib.request.Request(resident.OLLAMA_URL + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(request, timeout=120) as response:
        response.read()


def pull(model):
    if model == HEAVY:
        with heavy_model.ownership():
            heavy_model.write_state("checking")
            try:
                return _pull(model)
            except Exception as error:
                heavy_model.write_state("error", detail=str(error))
                raise
    return _pull(model)


def _pull(model):
    label = LABELS[model]
    models = installed()
    if current(model, models):
        if model == HEAVY:
            heavy_model.write_state("installed")
        report("downloaded", f"Download già completato: {label}.")
        return
    # Re-evaluate each model, including after a failed or interrupted installation.
    needed = int((SIZES[model] + 5) * 1_000_000_000)
    location = Path.home()
    if model == HEAVY:
        metadata = heavy_model.download_metadata()
        needed = metadata['required_free_bytes']
        location = heavy_model.disk_location()
        report("checking", "Dimensione verificata dal catalogo Ollama.",
               f"Download: {metadata['download_bytes'] / 1e9:.2f} GB; margine Earendel: 5 GB. "
               f"Spazio libero richiesto: {needed / 1e9:.2f} GB. I file già presenti vengono riutilizzati.")
    if shutil.disk_usage(location).free < needed:
        raise RuntimeError(f"Spazio insufficiente per {label}. Servono circa {needed / 1e9:.0f} GB liberi; "
                           "libera spazio e premi Riprova. I dati già scaricati vengono riutilizzati.")
    if model == HEAVY:
        heavy_model.write_state("downloading")
    source = SOURCES.get(model, model)
    if model in models:
        # Earendel-pinned name with incompatible MLX weights: replace, never keep both.
        report("downloading", f"Sostituisco {label} con la versione compatibile…",
               "I pesi MLX precedenti non sono affidabili su questo Mac.")
        ollama("/api/delete", {"model": model}, method="DELETE")
    report("downloading", f"Scarico {label}…", "La prima preparazione richiede Internet. Il tempo dipende dalla connessione.")
    request = urllib.request.Request(resident.OLLAMA_URL + "/api/pull",
        data=json.dumps({"model": source, "stream": True}).encode(),
        headers={"Content-Type": "application/json"})
    success, last = False, 0.0
    with urllib.request.urlopen(request, timeout=120) as response:
        for line in response:
            event = json.loads(line)
            if event.get("error"):
                raise RuntimeError(f"Download di {label} non riuscito: {event['error']}")
            if event.get("status") == "success":
                success = True
            total, completed = event.get("total", 0), event.get("completed", 0)
            now = time.monotonic()
            if now - last >= 0.5 or success:
                percent = min(100, max(0, 100 * completed / total)) if total else None
                detail = (f"Parte corrente: {completed / 1e9:.2f} / {total / 1e9:.2f} GB"
                          if total else "Verifica e installazione dei file scaricati…")
                if model == HEAVY:
                    heavy_model.write_state("downloading", detail=detail, percent=percent)
                report("downloading", f"Scarico {label}…", detail, percent)
                last = now
    if success and source != model:
        # Same blobs under the pinned name; the source tag is only an alias.
        ollama("/api/copy", {"source": source, "destination": model})
        ollama("/api/delete", {"model": source}, method="DELETE")
    if not success or not current(model, installed()):
        raise RuntimeError(f"Download di {label} incompleto. Premi Riprova per riprenderlo.")
    if model == HEAVY:
        heavy_model.write_state("installed")
    report("downloaded", f"Download completato: {label}.")


def ollama_reason(error):
    """Ollama's own error text (HTTP errors carry it as JSON), or the exception itself."""
    try:
        return json.loads(error.read()).get("error") or str(error)
    except Exception:
        return str(getattr(error, "reason", None) or error)


def prepare():
    for model in REQUIRED:
        pull(model)
    replace_installed_heavy()
    dual = resident.dual_residency()
    medium_error = False
    # Light is last: if Ollama only has one usable slot, the default chat wins.
    for model in ((MEDIUM, LIGHT) if dual else (LIGHT,)):
        report("loading", f"Carico {LABELS[model]} in memoria…",
               "I download sono terminati. Lo carico e controllo che risponda a una domanda breve.")
        try:
            resident.warm(model)
        except Exception as error:
            if model == LIGHT:
                raise RuntimeError(f"Arc Light non si è caricato: {ollama_reason(error)}. "
                                   "Controlla Ollama e premi Riprova.") from None
            medium_error = True
            continue
        # Loaded is not ready: one short known answer proves it generates (Hermes's rule).
        try:
            resident.touch(model)
        except Exception as error:
            if model == LIGHT:
                raise RuntimeError(f"Arc Light si è caricato ma non risponde: {ollama_reason(error)}. "
                                   "Controlla Ollama e premi Riprova.") from None
            medium_error = True
    # A preload answered by Ollama means the weights load on this Mac. Another Ollama client
    # (a bench, another app) may evict them a moment later; Ollama reloads Light on the first
    # reply, so that is ready, said as it is, not a failed startup (2026-10-24 21:35).
    try:
        loaded = set(resident.loaded_names())
    except Exception as error:
        raise RuntimeError(f"Ollama non risponde dopo aver caricato Arc Light: {ollama_reason(error)}. "
                           "Controlla Ollama e premi Riprova.") from None
    if LIGHT not in loaded:
        others = [LABELS.get(name, name) for name in sorted(loaded)]
        holder = (f"ora Ollama tiene in memoria {', '.join(others)} per un'altra richiesta"
                  if others else "poi Ollama lo ha tolto dalla memoria")
        report("ready", "Arc Light pronto. Arc Medium scaricato.",
               f"Light si è caricato correttamente, {holder}. Verrà ricaricato alla prima "
               "risposta: qualche secondo in più.", 100)
    elif dual and not medium_error and MEDIUM in loaded:
        report("ready", "Arc Light e Arc Medium pronti.", "Entrambi sono scaricati e caricati in memoria.", 100)
    else:
        report("ready", "Arc Light pronto. Arc Medium scaricato.",
               ("Medium non è pronto in questo avvio. Verrà caricato quando lo scegli." if medium_error else
                "La memoria disponibile consente di tenere pronto Light. Medium verrà caricato quando lo scegli."), 100)


def replace_installed_heavy():
    """Heavy is optional, but an installed build with the wrong weights is replaced at startup,
    as Light and Medium are. A failure never blocks startup: Light and Medium stay usable and
    "Scarica Arc Heavy" retries."""
    try:
        models = installed()
        if HEAVY not in models or current(HEAVY, models):
            return
        pull(HEAVY)
    except Exception as error:
        report("checking", "Arc Heavy non aggiornato in questo avvio.",
               f"{error} Light e Medium restano utilizzabili; riprova da Scarica Arc Heavy.")


def main():
    try:
        if sys.argv[1:] == ["heavy"]:
            pull(HEAVY)
            report("installed", "Arc Heavy scaricato.", "Aggiorno il menu dei modelli. Non lo carico in memoria.")
        elif sys.argv[1:] == ["startup"]:
            prepare()
        else:
            raise RuntimeError("Uso: prepare_models.py startup|heavy")
        return 0
    except Exception as error:
        report("error", "Preparazione dei modelli interrotta.", str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
