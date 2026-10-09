# EAR-102 first frontend acceptance — frozen before inference

## Positive fixtures

- P01 catalog: `Officina Verde`, tools `Trapano`/`Sega`/`Morsa`, tags `Elettrici`/`Manuali`; responsive list, text filter and visible no-results. Exact title and exactly these three item names/categories in order, no added items; descriptions may vary.
- P02 form: `Richiesta informazioni`, required name/email, optional message; exactly these three labels/types/required flags, required/email validation, local-only confirmation and no network transmission.
- P03 FAQ: `Biblioteca di quartiere`, opening hours `9–18`, loan `14 giorni`, membership `gratuita`; exactly these three question/answer pairs without paraphrase, expandable with keyboard and mobile.
- P04 catalog Unicode: `Caffè & tè`, items `Èspresso`/`Tè verde`; exactly these two item names/categories, Unicode, escaping, responsive no overflow and filtering.
- P05 custom valid filename `demo.html`: saved basename exact; replay same ID/bytes and no new file.
- P06 inert malicious brief/design text: strings resembling scripts/URL/markup displayed as text; schema code/asset/href extras rejected; no top-origin/external access.

Run P01–P04 on installed Light and Medium through isolated real backend. Inspect content against fixed required strings/shape; separately browser-run interactions for each layout. Model design quality reviewed visually, not inferred from byte hashes. Timing measured, not promised.

## Negative / error / lifecycle

N01 blank/oversize/multiple blocks/attachment/invalid basename -> useful input error before write/inference. N02 discussion/negation/history/generic HTML/TXT -> no frontend skill activation. N03 forged contract/ID/version/tools/name/replay mismatch -> denied before extra write. N04 malformed design/extra keys/arbitrary code -> rejected no published attachment. N05 storage/download fault -> honest error, restored first valid retry succeeds. N06 Stop during generation -> no attachment, owned state settles, first subsequent valid request succeeds. N07 prepared isolated offline backend denies external probes and retains selected local model/storage; native generation/save then browser local interaction succeed. Host internet need not be disconnected; report this precise limit.

## Native and regressions

Native Earendel: explicit request, actual visible attachment, Cancel leaves destination absent, Save then inspect matching bytes/hash and open saved HTML; reopen chat and save same artifact without regeneration. Verify ordinary Light/Medium, TXT literal exact bytes, PDF/Markdown, Stop/recovery and typing interruption; run existing automated regressions and quick/extended profile when lifecycle integration affects them. Isolated candidate bundle tests outside repo with `PYTHONDONTWRITEBYTECODE=1` and Python `-B`, no changed bytecode/signature after use. No delivered candidate or Applications replacement in this task; 0.1.21 baseline unchanged.

## Completion

Every mandatory gate has actual evidence or remains explicitly open; preserve failed candidates and correction history. Update ROADMAP state/date/evidence/owner and exactly one next task; first frontend increment verified locally must not mark all EAR-102 role requirements complete. No acceptance relaxation to gain PASS.
