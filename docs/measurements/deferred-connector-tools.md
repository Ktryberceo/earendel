# Connector tools behind a search: prompt tokens before and after (2026-11-01)

What changed (host `connectors.rs`, `connectors/routes.rs`; app `packaging/ConnectorsPage.swift`):

- Before, the chat's MCP endpoint listed every tool of every connected service as `service__tool`
  with its full schema, on every turn.
- Now it lists two tools. `cerca_strumenti` names the connected services in its description and
  answers with the schemas of the tools that fit (at most 5, plus the names of other matches).
  `usa_strumento` runs one of them under the same policy: confirmation cards, sandbox and egress
  journal are unchanged.
- Open WebUI 0.11.4 calls `tools/list` once per request (`utils/middleware.py`,
  `connect_mcp_server` inside `process_chat_payload`). A schema found in the middle of a turn
  therefore cannot become a native tool in that turn. `usa_strumento` is how the model calls it.
- Each tool has a tick on the Connettori page (`connectors.json` → `tools.<service>.<tool>`). A
  read starts on and a write starts off. A tool that is off is never searched, listed to a job or
  run.

## Method (no inference)

- **Test connector.** GitHub's official server, the host's pinned 2.0.3 release (SHA-256 matches
  `install.rs`). `tools/list` was asked over stdio with a dummy token and the network denied by
  `sandbox-exec` (`scripts/list-mcp-tools.py`). It lists 46 tools, 27 of them `readOnlyHint`.
- **After.** The host's own output: the ignored test
  `connectors::tests::measure_what_the_chat_receives` serves those 46 tools from the fake MCP
  service and writes `chat_tools()` and five searches.
- **Before.** The old `chat_tools` format (commit `bda65c68^`), rebuilt from the same list.
- **Counting.** Both lists in Open WebUI's form (`earendel-connettori_<name>`, OpenAI `function`
  tools), rendered with the model's own `chat_template.jinja` and counted with its
  `tokenizer.json` (`scripts/measure-connector-tokens.py`, run with the bundle's Python, jinja2
  3.1.6, tokenizers 0.22.2). The messages were a one-line system prompt and "Ciao", so the
  difference is the connector tools alone.

## Result

| Prompt of every chat turn, GitHub connected | Qwen3.8-27B (Medium) | Qwen3.6-35B-A3B (Heavy) |
|---|---|---|
| no connector tools | 59 | 21 |
| before: all 46 tools | 14 786 (+14 727) | 14 748 (+14 727) |
| before, if only the 27 reads had been offered | 8 537 (+8 478) | 8 499 (+8 478) |
| **after: service names + 2 tools** | **506 (+447)** | **468 (+447)** |

That is −14 280 tokens, −97% of the connector cost, on every turn, whether or not it uses GitHub.
At Medium's measured prefill this is the difference between a prompt that fits a short context
and one that does not.

A search costs tokens only in the turn that makes it. The result is cut to 5 schemas:

| `cosa` | result tokens | first three |
|---|---|---|
| list issues | 1 374 | list_issues, list_issue_fields, list_issue_types |
| create pull request | 1 429 | list_pull_requests, pull_request_read, search_pull_requests (`create_pull_request` is a write, off by default) |
| search code | 1 729 | search_code, search_commits, search_issues |
| get file contents | 857 | get_file_contents, get_commit, get_label |
| notifications | 182 | none: the names in scope instead |

## Not measured here

- Whether the local model calls the right tool with correct parameters through
  `cerca_strumenti` → `usa_strumento`. That needs inference and belongs to the live trial.
- Linear, Atlassian, Sentry and Notion need an account to list their tools. They were not
  measured; the saving grows with the number of their tools.
