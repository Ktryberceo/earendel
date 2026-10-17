# Progress — registro delle sessioni

Una voce per sessione, la più recente in alto, al massimo dieci righe: data, task, cosa è
cambiato, risultato misurato, prossimo passo.

## 2026-10-17 — Riorganizzazione del progetto (Claude)

- Nuovo sistema di lavoro per qualunque AI: AGENTS.md (manuale), ROADMAP per capacità misurate
  (M0–M9, obiettivo 2027-10), LEARNINGS (memoria), Arc Bench (banco di prova), prompt per fase.
- Archiviati in `docs/archive/codex-2026/` roadmap, AGENTS, pianificazione, validazioni e hub
  delle sessioni dell'era Codex; note di rilascio in `docs/releases/`.
- Pulizia disco: da 87 a 140 GB liberi (pesi MLX duplicati, immagini e cache Docker vecchie).
- Prossimo: M0.1 (confronto dei loop, sessione in corso), poi M0.2 consolidamento su `main`.

## 2026-10-16 — Subentro a Codex, release 0.1.25 (Claude)

- Trovate le cause reali del mese perso: crash MLX su M2, SDK senza accesso allo schermo,
  classificatore di intenti, limiti di tempo impossibili, nessuna copia sul Desktop.
- 0.1.25 firmata e notarizzata. Medium GGUF costruisce un'app Rust che conta i colori dello
  schermo (2423 osservati); la rete neurale resta assente nel vecchio loop.
- Avviata la sessione del tool loop: U04 (Kohonen) e U05 (MLP) corretti su Heavy e Medium.
