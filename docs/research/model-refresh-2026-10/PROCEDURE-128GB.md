# 128 GB Mac: procedure to measure the large models

For the founder, 25 October 2026. There is no SSH connection between the two Macs, so the measurement
runs on the 128 GB Mac by itself and at the end leaves **a zip file on the Desktop** to bring back
(AirDrop or a USB stick). Why these models and what we measure: [plan-128gb.md](plan-128gb.md).

Time: ≈ 1 hour of your preparation, then ≈ 3 days of the machine working without you (8 models,
each ≈ 7–10 hours). Disk space: ≈ 450 GB free (models ≈ 390 GB).

## 1. On the development Mac (64 GB): prepare the package

In Terminal:

```bash
cd ~/Repos/Formray/earendel
git bundle create ~/Desktop/earendel.bundle main
tar czf ~/Desktop/earendel-review-evidence.tgz output/ear-104/tool-loop output/ear-104/review-v2-runs output/ear-104/agents; ls -lh ~/Desktop/earendel.bundle ~/Desktop/earendel-review-evidence.tgz
```

Bring the two files to the 128 GB Mac (AirDrop), on the Desktop. The second one is needed only for
the reviewer trial; if it is missing, that trial is skipped.

## 2. On the 128 GB Mac: install the tools

1. **Earendel** (optional for the measurement, useful to try it by hand): `Earendel-0.2.23.zip` from
   the development Mac's `~/Downloads` (SHA-256 in `output/dist-0.2.23/Earendel-0.2.23.zip.sha256`),
   copied to Applications as usual.
2. **Ollama 0.40.9** (the same version as the development Mac) from <https://ollama.com/download>.
   Check with `ollama --version`.
3. In Terminal, the tools the bench uses to compile and verify:

```bash
xcode-select --install
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.15 node rust ffmpeg zip
```

4. Earendel's code from the package:

```bash
mkdir -p ~/Repos/Formray && cd ~/Repos/Formray
git clone ~/Desktop/earendel.bundle earendel && cd earendel
tar xzf ~/Desktop/earendel-review-evidence.tgz
git log --oneline -1
```

## 3. Download the models (exact tags)

```bash
ollama pull qwen3.6:35b-coding
ollama pull qwen3.8:27b
ollama pull gpt-oss:120b
ollama pull qwen3.5:122b-a10b-q4_K_M
ollama pull hf.co/unsloth/Mistral-Small-4-119B-2603-GGUF:UD-Q4_K_M
ollama pull hf.co/unsloth/Qwen3.8-Flash-Next-GGUF:UD-Q3_K_XL
ollama pull gemma4:31b-it-q4_K_M
ollama pull hf.co/NousResearch/Hermes-4.3-36B-GGUF:Q4_K_M
ollama list
```

The last one (Qwen3.8-Flash-Next) is **for measuring only**: its licence asks for a separate
agreement with Alibaba for products like Earendel, so we do not distribute it. The others are
Apache-2.0.

## 4. Start the measurement

First: quit the other heavy apps, plug in the power adapter, and in Settings → Battery prevent sleep
during the night. Then:

```bash
cd ~/Repos/Formray/earendel
caffeinate -i bash bench/tools/mac128_campaign.sh
```

For each model the script measures speed, the choice of the first action in the chat (52 requests),
code review (21 programs already judged), then the quick bench (15 real tasks). It writes progress
to `output/mac128/<date>/campaign.log`. If you need to stop, press Ctrl-C: the zip is created anyway
with what was measured.

To measure only some models: `caffeinate -i bash bench/tools/mac128_campaign.sh gpt-oss:120b`.

## 5. Bring the results back

At the end `earendel-mac128-<date>.zip` appears on the Desktop (results, logs, the projects
produced, the description of the machine). Bring it to the development Mac in `~/Downloads` and
write in the chat "I have the 128 GB results": a session reads them, adds them to
`bench/results.jsonl` marked "mac128" (speeds are not compared between the two Macs) and decides the
roles with the same rules as on 64 GB.

## If something goes wrong

- `model … is not installed`: that model's `pull` did not finish; repeat it.
- `another inference run is active`: another measurement is running on the same Mac; wait.
- The Mac shut down or restarted: run step 4 again; the bench trials already done stay in
  `bench/results.jsonl`, but the script starts again from the first model (you can pass it only the
  missing ones).
