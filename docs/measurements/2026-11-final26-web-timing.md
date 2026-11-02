# Where the time goes in a chat answer that uses the web (build final26, 2026-11-01)

Two live requests on build final26 (36003a4d), Arc Heavy (`qwen3.6:35b-coding`), effort «Profondo».
macOS swap was almost full during the run (36 of 37 GB). Answers were correct. Read only, no new
inference: the numbers below come from three files written by that run.

- `D` = `~/Library/Application Support/Earendel/RuntimeDiagnostics/events.jsonl` (the chat filter's
  events, epoch seconds plus `elapsed_ms` from the request).
- `L` = `~/Library/Application Support/Earendel/engine/llama-server.log` (llama.cpp router; lines
  without a `[pid]` prefix use the router's clock, `[53864]` lines are Heavy's own clock, `[57495]`
  Light's, `[51413]` the documents model's).
- `E` = `~/Library/Application Support/Earendel/engine.log` (the engine's own lines, no timestamps).

## Aligning the clocks

- Router clock to wall clock: request event `1793572941.381` (D) and router `24.34.382 proxying
  request to model qwen3.5-9b` (L:488) give origin 1793571466.999; route event `1793572953.875`
  (D) and the end of that Light call (`[57495] 24.21.380` release, router 1486.728) give
  1793571467.147. Origin taken as 1793571467.1, error about 0.15 s.
- Heavy's clock: router `24.48.611` proxy (L:499) vs `[53864] 8.30.263` slot selection; router
  `25.01.330` vs `8.42.875`; router `25.14.474` vs `8.56.015`. Heavy = router − 978.45 s.
- Times below are seconds from the filter's `request` event of each question.

## Request A: «Che versione stabile di PostgreSQL è uscita per ultima, e in che data? Controlla in rete.»

Request id `2947b9a2…` (D), first word at 109.2 s.

| t (s) | what | tokens / speed | source |
|---|---|---|---|
| 0.1 → 12.4 | routing call on Light | prompt 31 tok in 3.27 s (9.5 tok/s); 226 tok generated in 9.07 s | L:488-498 (task 132); D route `elapsed_ms 12494` |
| 12.4 → 14.3 | Open WebUI between routing and the first Heavy call | — | D forward 12.54; L:499 |
| 14.3 → 26.0 | Heavy round 1 | prompt 31 tok in **8.54 s (3.6 tok/s)**; 131 tok in 3.0 s | L:499-508 (task 461) |
| 26.0 → 27.1 | tool round 1 (1 call) | — | gap L:508 → L:509 |
| 27.1 → 37.8 | Heavy round 2 | prompt 374 tok in 0.95 s (394 tok/s); 274 tok in 9.80 s | L:509-521 (task 512) |
| 37.8 → 40.2 | tool round 2 (2 calls) | — | gap L:521 → L:522 |
| 40.2 → 45.1 | Heavy round 3 | prompt 19 tok in 0.48 s; 163 tok in 4.44 s | L:522-532 (task 629) |
| 45.1 → 46.7 | tool round 3 (2 calls) | — | gap L:532 → L:533 |
| 46.7 → 55.7 | Heavy round 4 | prompt 565 tok in 1.20 s (471 tok/s); 280 tok in 7.79 s | L:533-544 (task 695) |
| 55.7 → 57.8 | tool round 4 (2 calls) + slot save 0.77 s | — | L:545-547; E `save … save_ms 766` |
| 57.8 → 64.0 | final call, prompt | **2787 tok in 6.21 s (449 tok/s)**, whole prompt again | L:548-570 (task 807) |
| 64.0 → 109.2 | final call, reasoning before the first word | ≈1530 tok at 33.9 tok/s | L:571; D `first_content 109170` |
| 109.2 → 115.8 | the answer itself | ≈220 tok | L:571-576; D stop 116.39 |

E also says `4 tool rounds in this turn: answering without tools`: the fifth call went out without
tools (facade.rs `answer_now`). The tool schema is part of the prompt's start, so that call's
prompt shares nothing with the cached one: the engine treats it as another chat, saves the slot
(0.77 s) and Heavy processes the whole 2787-token prompt again (6.2 s).

Totals to the first word (109.2 s):

| part | seconds | share |
|---|---|---|
| routing (Light) | 12.4 | 11 % |
| Open WebUI before the first Heavy call | 1.9 | 2 % |
| Heavy prompt processing (5 calls) | 17.4, of which 8.5 s is one 31-token prompt at 3.6 tok/s (swap) | 16 % |
| Heavy generation in the tool rounds (thinking + tool calls, 848 tok) | 25.0 | 23 % |
| tools: Open WebUI running search_web / fetch_url, one after the other | 7.2 (incl. 0.8 s slot save) | 7 % |
| final reasoning before the first word | 45.2 | 41 % |

Model time ≈ 100 s (92 %); tool and network time ≈ 7 s; Open WebUI ≈ 2 s. Prompt growth from
tool results is small here: the four tool rounds added 374 + 19 + 565 = 958 tokens (≈2.6 s). Round
3's two results added only 19 tokens, so at least two calls (which ones is not in these logs)
returned almost nothing.

## Request B: «Mi suggerisci due estensioni utili per l'editor che uso di solito?»

Request id `89daf44f…` (D), first word at 95.1 s.

| t (s) | what | tokens / speed | source |
|---|---|---|---|
| 0.2 → 4.6 | routing call on Light | prompt 26 tok in 0.66 s; 105 tok in 3.69 s | L:667-676 (task 458); D route 4.81 |
| 5.1 → 8.4 | an embedding request (21 tok) on the CPU documents model | 3.3 s | L:677-680; caller not in these logs |
| 8.6 → 21.0 | Heavy round 1 | prompt 536 tok in 2.30 s (233 tok/s); 275 tok in 10.11 s | L:681-692 (task 1547) |
| 21.0 → 22.1 | tool 1 | — | gap L:692 → L:693 |
| 22.1 → 28.3 | Heavy round 2 | prompt 231 tok in 1.01 s; 141 tok in 5.15 s | L:693-703 (task 1665) |
| 28.3 → 30.5 | tool 2 | — | gap L:703 → L:704 |
| 30.5 → 40.6 | final call, prompt | **3718 tok in 10.01 s (371 tok/s)** | L:704-731 (task 1724) |
| 40.6 → 95.1 | final call, reasoning before the first word | ≈1540 tok at 28.3 tok/s | L:732; D `first_content 95068` |
| 95.1 → 101.8 | the answer itself | ≈190 tok | L:732-737; D stop 103.66 |

The «tools finished at 42.9 s» in D is when the filter first saw the next stream (it logs tool
completion and `thinking` at the same instant, 42.89 s); the engine log shows the tools were done at
30.5 s and the following 10 s were prompt processing. The 64.5 s between the last tool and the first
word are 10.0 s of prompt and 54.5 s of reasoning.

The final prompt is 6189 tokens (7919 at release − 1730 generated) against 3628 before it: **the
second tool result added ≈2560 tokens**, which matches one page cut at 8000 characters
(`WEB_FETCH_MAX_CONTENT_LENGTH`, ≈3.1 characters per token). The cached prefix also diverged at
≈2953 tokens (`f_sim_best = 0.477, f_keep = 0.814`, L:705), inside round 1's own output, so ≈700
earlier tokens were processed again; the cause is not established from these logs (candidates:
Open WebUI re-rendering the earlier round, or the source rewrite it applies after a fetch_url).

Totals to the first word (95.1 s): routing 4.4 s; before Heavy 4.0 s (3.3 s embedding); Heavy
prompt 13.3 s (10.0 s of it the final prompt with the page); Heavy generation in tool rounds 15.3 s;
tools 3.4 s; final reasoning 54.5 s. Model time ≈ 87 s (92 %), tool and network ≈ 3.4 s.

## What this says

- The tools themselves are fast: 1–2.4 s per round, 3.4–7.2 s per answer. Network is not where
  the minute goes.
- The person sees nothing new for long stretches: 14–30 s before the first tool, then up to 55 s
  of reasoning after the last one. Progress lines at each search and page read fill only the tool
  part; the reasoning part needs the adaptive effort (another session).
- One fetched page cost ≈10 s of prompt (B) and enlarges what the final reasoning works over.
  Before this change nothing limited the pages per answer: four rounds of two fetches could add up
  to eight pages of 8000 characters ≈ 20k tokens ≈ 55 s of prompt at 371 tok/s.
- Swap was real: a 31-token prompt took 8.5 s on Heavy and 3.3 s on Light (both normally < 0.5 s).
- Removing the tools for the forced last answer costs ≈7 s (full prompt again plus a slot save).

## Limits chosen (host/crates/host/src/chat_server.rs)

Heavy processed new prompt text at 371–471 tok/s in these runs; the slowest, 371 tok/s, is the
basis. The fetched text of one answer is held to about 7 s of prompt: 7 s × 371 tok/s ≈ 2600
tokens ≈ 8000 characters at 3.1 characters per token, split as

- `CHAT_PAGES_PER_ANSWER = 2` pages read per answer (one source plus one check; the chat's
  instructions already ask for one page after one or two searches), and
- `CHAT_PAGE_CHARS = 4000` characters kept per page (Open WebUI's `WEB_FETCH_MAX_CONTENT_LENGTH`,
  and the engine cuts again in case a saved setting differs).

After two pages the engine stops offering fetch_url for the rest of the turn; a third page fetched
in the same round is replaced by a short note before it reaches the model.

Not measured (needs inference in a corrective build): whether the shorter pages shorten the final
reasoning, the time with free memory (no swap), and how often 4000 characters miss the fact asked.
