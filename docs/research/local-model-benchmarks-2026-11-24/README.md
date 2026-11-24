# Earendel local model benchmarks · 24 November 2026

On a 64 GB M2 Max MacBook Pro, eleven model families attempted the same Python sensor-stream decoder at a 32,768-token context. Six first attempts passed all six hidden streams, three failed the verifier and two timed out. Seven matched MTP trials brought the total to 18 attempts, with nine passes, six failures and three timeouts. Light, Medium and Heavy are roles. The tables identify the model and weight quantization used in each run.

## Evidence index

| File | Coverage |
| --- | --- |
| [Historical 256K](Historical-256K-first-attempts.csv) | 48 first attempts across six configurations and eight different tasks. Inkling 2 Mini Q8_0 solved 7/8, its IQ4_NL variant 4/8. |
| [Single-model 32K](Benchmark-32K-EN.csv) | Eleven initial decoder attempts and seven variants. Generation starts when the ready server receives the request. Total time, where available, includes load and verification. |
| [Matched MTP](MTP-evidence-EN.csv) | The seven pairs from the 32K series, with runtime evidence of multi-token prediction, draft counts when available, verdicts and load qualifications. |
| [Routing](Routing-evidence-EN.csv) | Three Light routers each saw an extraction and the decoder. All six routes were correct. Five final answers passed. The decoder worker was Gemma 4 26B-A4B Q8_0 with MTP at 256K. The extraction used Light chat at 32K. |
| [Light + Heavy](Light-Heavy-EN.csv) | Four further attempts with two 256K workers, alone and alongside Qwen3.5 4B Q8_0 with MTP at 8K. |
| [Published artifact checksums](ARTIFACTS.sha256) | SHA-256 of the complete research ZIP and the 67-page PDF. The ZIP contains receipts, nine saved baseline programs, the original verifier and the full RAM matrix. |

[Research page and interactive RAM appendix](https://earendel.io/research/local-models/) · [Data ZIP](https://earendel.io/research/local-models/Benchmark-data-EN.zip) · [Research PDF](https://earendel.io/research/local-models/Earendel-local-benchmarks-EN.pdf) · [Formray article](https://formray.io/blog/articles/earendel-local-model-benchmarks).

## Protocol and limits

The machine was a MacBook Pro Mac14,6 with a 12-core CPU, 38-core integrated GPU and 64 GB unified memory, running macOS 27.0.1 (26A434). The engine was llama.cpp b12649 at commit `1f8baae28d096624bd47d33d2d179ec479d47720` using Metal. The 32K protocol used one resident model, one slot, batch 512, microbatch 128, Q8_0 K/V caches, seed 724, model-specific sampling and up to 24,576 generated tokens. Each model saw the [same request](../../../bench/tasks/hw-sensor-frames-python/request.txt). The independent [verifier](../../../bench/tasks/hw-sensor-frames-python/verify.py) ran the returned program on six seeded streams. The 900-second generation limit was introduced after the first four runs, all of which had already finished within it. A timeout has no completed program or oracle verdict.

In matched 32K runs, Gemma 4 12B Q8_0 passed in 749.5 s with MTP off and 381.8 s with MTP on. Gemma 4 26B-A4B Q8_0 passed in 272.6 and 199.6 s respectively. Gemma 4 31B Q8_0 passed with MTP off and failed with it on. There was one generation per condition. Preserve the load qualification when comparing times. A router can add an assignment to the worker prompt, changing its output as well as elapsed time.

In the four Light + Heavy runs, Qwen3.6 35B-A3B coding Q4_K_M with MTP passed when routed (168.36 s including routing) and failed alone (197.60 s). Inkling 2 Mini UD-Q8_K_XL without MTP passed alone (711.40 s) and timed out when routed. The historical 7/8 belongs to Inkling 2 Mini Q8_0 in the separate eight-task series. [Light + Heavy receipts and results](https://earendel.io/research/local-models/#light-heavy).

The public RAM matrix covers 4,860 combinations of asset, window and drafting mode. Of these, 3,036 have estimates of engine buffers and 1,824 are inapplicable. Of the 243 catalog entries, 242 are primary weight variants and one is an auxiliary drafter. Metal and host buffers are reported separately. The research page describes how the complete MTP estimate includes the head and counts shared model weights once. Real throughput and correctness were measured only in the trials listed above.

## Recheck the public evidence

From the repository root, run the following on macOS with Python 3.11 or later and `/usr/bin/sandbox-exec`. The replay uses the original macOS sandbox to run the nine saved programs. It requires no model download, GPU work or build. The two baseline timeouts have receipts without runnable files.

```sh
study="$PWD/docs/research/local-model-benchmarks-2026-11-24"
replay_dir="$(mktemp -d)"
cd "$replay_dir"
base=https://earendel.io/research/local-models
curl -fLsS "$base/Benchmark-data-EN.zip" -o Benchmark-data-EN.zip
curl -fLsS "$base/Earendel-local-benchmarks-EN.pdf" -o Earendel-local-benchmarks-EN.pdf
shasum -a 256 -c "$study/ARTIFACTS.sha256"
python3 -B "$study/check_csv.py" Benchmark-data-EN.zip
unzip -q Benchmark-data-EN.zip Earendel-32K-evidence.zip
unzip -q Earendel-32K-evidence.zip
cd Earendel-32K-evidence
shasum -a 256 -c SHA256SUMS
python3 -B replay.py --keep replay-output
```

The expected replay is six passes, three failures and two recorded timeouts. The harness exits zero if each saved program reproduces its recorded verdict. The seven MTP variants and routed trials have separate published records. Running `python3 -B "$study/check_csv.py"` alone checks the five local CSV files on any platform with Python 3.11 or later.
