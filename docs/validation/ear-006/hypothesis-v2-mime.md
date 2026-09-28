# EAR-006 v2: consistent file media metadata

Fresh baseline completed 81/90 with released cleanup; all three file cases failed three times. A single development-only diagnostic with the unchanged candidate-1 source observes the Markdown tool call before finalization: content exactly `# Prova\n\nCodice SIRIO-628.`, successful write, size 26, SHA-256 `ee196efffebb9ef53d276f2cdaf6e557b6f10abeb52fa4862d449b8a2287a774`. The receipt media type is `application/octet-stream`, while authenticated file metadata is null. The existing verifier correctly refuses this disagreement. This is a storage metadata bug, not a failure to follow the content instruction.

Single additional factor: use the same fallback media type in stored metadata as in the existing receipt when Python has no registered type for an extension. Keep file verification, inference, recovery/idempotency, model settings and byte rendering unchanged. Host regression exercises actual store and receipt with an incomplete MIME registry; 103 tests passed.

Freeze candidate 2 with the retained format-clause fix and this metadata correction, then evaluate the entire development corpus. Diagnostic is outside acceptance and remains recorded under output/ear-006-v2/diagnostic-markdown-candidate1. Reserved cases remain unexecuted.
