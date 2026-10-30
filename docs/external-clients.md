# External clients: MCP and ACP

Earendel can be reached from other programs on this Mac. Nothing leaves the Mac: every
transport is stdio or a socket on `127.0.0.1`, and Arc runs the same local models, routing,
jobs and checks as in the app.

- **MCP server** (`earendel-host mcp`): Arc's tools for Claude Desktop, Claude Code, Cursor,
  Hermes Agent and any other MCP client.
- **ACP agent** (`earendel-host acp`): Arc as the coding agent of an editor that speaks the Agent
  Client Protocol (Zed, JetBrains).

The binary is inside the app: `/Applications/Earendel.app/Contents/Resources/earendel-host`.

## Approval: one token per client

The first time a client asks Arc for something, Earendel creates a token for it, under the
name the client gives (`clientInfo.name`). The token works only after the person approves it in
the app, in Impostazioni › App collegate. Until then every Arc tool answers with what to approve.

- A stdio client keeps its token in
  `~/Library/Application Support/Earendel/external-clients/<name>.token` (mode 0600).
- The app keeps only the token's SHA-256, in `external-clients.json`.
- The app's login, which the client acts as, stays in memory. After a restart, the app binds it
  again when it is opened.
- Revoking a client in the app stops its next request.
- A client token reaches only the chat, documents, sessions, artifacts, routines (list and run),
  agents and stop. It never reaches capabilities, verification or project controls, and it can
  never approve itself.

The build tools (`start_build`, `build_status`) run in the MCP server's own process, as before.

## MCP

| Tool | What it does |
|---|---|
| `chat` | Talk to Arc; `model` is light, medium or heavy (default heavy); `chat_id` continues a chat |
| `chat_status` | The reply to a message, with live progress while it runs |
| `ask_document` | A question about a local file (`path`, absolute) or one sent as `content_base64` |
| `project_start` / `project_continue` / `project_correct` | Build, extend or correct a project; returns at once |
| `project_status` | Progress and Earendel's verdict; accepted only when Earendel's own checks accepted it |
| `list_sessions`, `list_artifacts`, `get_artifact` | Chats, delivered files and their content |
| `list_routines`, `run_routine` | Routines; a run starts in its chat in the app |
| `agents_status`, `stop` | What the agents are doing; stop a chat's job or one agent |
| `start_build`, `build_status` | A verified build in a fresh folder, without the app |

Protocol: MCP revisions 2025-11-25, 2025-06-18 and 2025-03-26, negotiated in `initialize`.
Revision 2026-07-28 drops `initialize`; its clients fall back to these.

### Claude Desktop

`~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "earendel": {
      "command": "/Applications/Earendel.app/Contents/Resources/earendel-host",
      "args": ["mcp"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add earendel -- /Applications/Earendel.app/Contents/Resources/earendel-host mcp
```

### Cursor

`~/.cursor/mcp.json` (stdio):

```json
{
  "mcpServers": {
    "earendel": {
      "command": "/Applications/Earendel.app/Contents/Resources/earendel-host",
      "args": ["mcp"]
    }
  }
}
```

Or over HTTP. Start the server and pair the client, then approve "Cursor" in the app:

```bash
/Applications/Earendel.app/Contents/Resources/earendel-host mcp --http 127.0.0.1:47330
```

```bash
/Applications/Earendel.app/Contents/Resources/earendel-host mcp pair --name Cursor
```

`pair` prints the token and waits for the approval. Then configure:

```json
{
  "mcpServers": {
    "earendel": {
      "url": "http://127.0.0.1:47330/mcp",
      "headers": { "Authorization": "Bearer erc_…" }
    }
  }
}
```

### Hermes Agent

`~/.hermes/config.yaml`:

```yaml
mcp_servers:
  earendel:
    command: /Applications/Earendel.app/Contents/Resources/earendel-host
    args: ["mcp"]
    timeout: 120
```

Or over HTTP, with the token from `mcp pair --name Hermes`:

```yaml
mcp_servers:
  earendel:
    url: http://127.0.0.1:47330/mcp
    headers:
      Authorization: "Bearer erc_…"
```

### HTTP transport rules

- One endpoint, `POST /mcp`, one JSON-RPC message per request, answered as `application/json`.
- Notifications get `202`; `GET` and `DELETE` get `405`. No session id: each request stands alone.
- The socket is bound to a loopback address only, and other peers are refused.
- An `Origin` header must be a page of this Mac, against DNS rebinding.
- Every request carries `Authorization: Bearer <token>`, and the token is checked with the app on
  each request.

## ACP (Zed, JetBrains)

Pinned: ACP protocol version 1, as in `agent-client-protocol-schema` 1.12.0 (Apache-2.0,
2026-10-16). Implemented from the published spec; no ACP code is copied.

### Zed

`settings.json`:

```json
{
  "agent_servers": {
    "Earendel": {
      "command": "/Applications/Earendel.app/Contents/Resources/earendel-host",
      "args": ["acp"]
    }
  }
}
```

### JetBrains

AI Assistant › Agents › Add custom agent, with command
`/Applications/Earendel.app/Contents/Resources/earendel-host` and arguments `acp`.

### What a prompt does

1. The editor's folder is copied into a staging folder, under
   `~/Library/Application Support/Earendel/Projects/acp/`. Hidden folders, `target`,
   `node_modules`, build output, binary files and files over 1 MB are left out.
2. Earendel's developer job, the one the app and Arc Bench run, works on the copy. Its progress
   reaches the editor as a plan and as a tool call with the job's lines.
3. Only if Earendel's own checks accepted the result does each changed file go to the editor as a
   diff with a permission request: Applica, Applica tutte, Salta, Salta tutte.
4. An allowed change is written through the editor (`fs/write_text_file`), so unsaved buffers and
   undo stay right. Without that capability, the agent writes the file itself, only after the
   permission. Deletions are not proposed.
5. If the result is not accepted, nothing is proposed, and the reason is said.

Limits:

- One job at a time on this Mac.
- The editor's Stop (`session/cancel`) stops the job itself. It sets the job's cancellation event,
  the one the app's Stop sets, which ends the job's tool loop and the processes it runs. The turn
  ends `cancelled` with nothing proposed.
- `loadSession`, images and audio are not offered.
