# Test fixtures

`chatgpt-test-rsa.pk8`: a 2048-bit RSA private key (PKCS#8, DER) made for the tests on 2026-11-01
with `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -outform DER`. It signs the fake
OpenAI ID tokens in `tests/cloud.rs` and is trusted by nothing else. Not a secret.

`cloud-tools/` (2026-11-02, design docs/design/cloud-tools.md): `openwebui-turn-1.json` and
`openwebui-turn-2.json` are Ollama `/api/chat` bodies in the shape Open WebUI 0.11.4 sends with native
function calling (`utils/payload.py` `convert_messages_openai_to_ollama`: tool calls with `id` and
object arguments, tool results with `tool_call_id`); `search_web` and `fetch_url` carry the
descriptions Open WebUI derives from its built-in tools' docstrings (`tools/builtin.py`).
`MODEL` and `CALL_ID` are filled in by the test. `anthropic-search.sse`, `openai-search.sse` and
`chatgpt-search.sse` are provider streams calling `search_web`, written from each provider's
documented event format (Anthropic Messages streaming; OpenAI Chat Completions chunks, which xAI
also sends; the Responses API's `response.output_item.done`), not captured from a live call: no
provider was called. A live capture replaces them once the coordinator's live check has run.
