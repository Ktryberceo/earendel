# Optional Arc Heavy discovery

The native app adds **Arc Heavy** beside Open WebUI's chat model selector. It always opens the existing optional-download panel, including when Heavy is absent. Light and Medium keep their ordinary selector and chat path. The application menu opens the same panel. No cloud inference or runtime migration is involved.

## Observations, not promises

The authenticated local `/earendel/models/heavy` endpoint reads Ollama's real inventory. Missing inventory means **Disponibilità non verificata**, not absent or ready. An installed manifest means **Installato**; only a positive `/api/ps` observation adds **Pronto in memoria**. The integration has no reliable loading-progress signal and does not invent a loading state from selection alone. Status refreshes every three seconds in the model area and while the native panel is visible.

An absent Heavy action opens download controls without selecting Heavy or sending a completion. The production completion handler also fails closed for missing/unobservable Heavy before context tools, residency management or provider dispatch. A stale pinned Heavy link checks availability first. The check cannot prevent an external process from removing a model after admission; the provider then reports its own failure.

## Download and recovery

The optional path continues to use `setup-runner.py` → `mac-setup.sh --install-heavy` → `prepare_models.py`. The public Ollama manifest supplies layer/config byte counts. Earendel requires that total plus an explicitly labelled 5 GB safety margin on the model-storage volume. This is conservative: cached/partial bytes are reused by Ollama but are not deducted from the threshold. `OLLAMA_MODELS` is respected when supplied; otherwise the native Ollama default `~/.ollama/models` is used. An independently configured daemon's custom storage location cannot be discovered through Ollama's API.

Unavailable manifest metadata is an explicit error and prevents a new pull; an already-installed model does not require network metadata or a pull. Progress is the current part's actual `completed/total`, never a made-up whole-download estimate. An indeterminate indicator covers manifest/verification phases without byte progress.

A nonblocking process lock serializes Earendel Heavy pulls across windows/processes. It does not control unrelated download clients. The owner atomically records progress/error state. Terminating the setup runner closes its owned pull stream and releases the process lock; a surviving partial state is shown as interrupted. Retry rechecks inventory, metadata and disk space. Ollama owns/reuses partial files. No model files are deleted by Earendel. A `success` event without a corresponding real inventory entry is failure.

Download completion neither selects nor preloads Heavy. **Apri chat Heavy** explicitly opens a new selected chat without submitting a message. If installation succeeded but chat configuration did not finish, **Completa configurazione** retries that step through the same existing flow without pulling installed weights again. Native polling reuses the current authentication session.

## Verification boundaries

Automatic tests use a temporary state directory, synthetic HTTP streams and child-process interruption; they never modify personal models. Release evidence separately identifies actual native UI actions, real backend inventory, isolated cached/partial pulls, ordinary runtime regressions and final package integrity. Reusing existing weights for a successful pull is not a full network-download test. See the [EAR-005 observations](archive/codex-2026/validation/ear-005/observations.md). Task state and the delivered baseline are recorded only in [ROADMAP.md](../ROADMAP.md).
