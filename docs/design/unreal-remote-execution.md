# Plan: Unreal Engine connector through Python Remote Execution (not built yet)

Status: plan only (2026-11-01, coordinator's request). Research and the reasons third-party plugins
are excluded: [docs/research/desktop-connectors.md](../research/desktop-connectors.md#unreal-engine--no-acceptable-third-party-plugin-deferred).

## Why this way

No third-party code. Unreal's own Python Editor Script Plugin ships with the engine and has a
documented remote-execution protocol (`Engine/Plugins/Experimental/PythonScriptPlugin/Content/Python/remote_execution.py`,
read on this Mac in UE 5.2). Earendel speaks it from Rust: nothing to download, nothing to compile,
no plugin added to the engine; the only change to the person's files is two settings in one
project's config, after a plan they confirm.

## The protocol (from Epic's `remote_execution.py`, UE 5.2)

- Messages are JSON: `{"version": 1, "magic": "ue_py", "type": …, "source": <node id>, "dest": <node id>?, "data": {…}?}`.
- Discovery over UDP multicast: group `239.0.0.1:6766` (setting *Multicast Group Endpoint*), bind
  address `0.0.0.0` by default (*Multicast Bind Address*), TTL `0` (this host only). The client sends
  `ping` every second; each editor answers `pong` with its node id and data (engine version, project
  name and path…); a node silent for 5 s is gone.
- Command channel over TCP, opened by the editor towards the client: the client listens (default
  `127.0.0.1:6776`) and sends `open_connection` with `{"command_ip", "command_port"}` to the chosen
  node; `close_connection` ends it.
- On TCP: `command` with `{"command": <python>, "unattended": true, "exec_mode": "ExecuteFile" |
  "ExecuteStatement" | "EvaluateStatement"}`; the answer is `command_result` with `success`,
  `result` and `output` (lines of the log).

## What Earendel would build

1. `connectors/desktop/unreal.rs`, a Rust client of the protocol above (UDP multicast with
   `socket2`-style options through `std::net::UdpSocket`: join group, loop on, TTL 0, bind
   `127.0.0.1`; TCP listener on `127.0.0.1:0`, a free port, never 6776 fixed). A pure state machine
   tested against a fake editor in the tests (ping/pong, open, command, result, timeouts, a node that
   disappears, two editors open).
2. An MCP server for it inside the host, like the connectors' own endpoint (no separate process):
   tools modelled on runreal/unreal-mcp 0.1.4 (MIT, credited), each a short Python program written
   by Earendel:
   - read (run at once): `elenca_asset`, `info_asset`, `riferimenti_asset`, `mappa_corrente`,
     `outliner`, `info_progetto`, `cerca_asset`, `screenshot` (EvaluateStatement/ExecuteFile with
     fixed code, arguments passed as JSON, never pasted into code);
   - writes (each through the confirmation card, code shown whole): `crea_oggetto`,
     `modifica_oggetto`, `elimina_oggetto`, `comando_console`, `esegui_python`.
   A job may only read; no "writes without asking", as for Blender and Unity.
3. Detection: already in `desktop::APPS` (`com.epicgames.UnrealEditor`, `/Users/Shared/Epic Games`).
   Projects: the `.uproject` files Unreal lists in
   `~/Library/Application Support/Epic/UnrealEngine/<ver>/Saved/Config/MacEditor/EditorSettings.ini`
   (`RecentlyOpenedProjectFiles`), or a folder the person picks.
4. Plan and install (per project, token as for Unity), two changes in
   `<project>/Config/DefaultEngine.ini`, the file copied aside first and restored on uninstall:
   - `[/Script/PythonScriptPlugin.PythonScriptPluginSettings]` `bRemoteExecution=True` and
     `RemoteExecutionMulticastBindAddress=127.0.0.1` (bind to loopback: by default the editor
     listens on every adapter, and TTL 0 is the only thing keeping it local);
   - the Python plugin enabled in the `.uproject` (`"Plugins": [{"Name": "PythonScriptPlugin",
     "Enabled": true}]`) only if it is not already; the editor restarts to apply both.
5. Page: Unreal moves from «arriverà» to a row like Unity's (choose project, plan, Installa,
   Disinstalla).

## Open points to settle when building

- **Sandbox.** The client runs in the host, not in a sandboxed child: the host already has the
  network, so the limit is in the code (loopback bind, TTL 0, TCP listener on 127.0.0.1, only
  `pong` senders on this Mac accepted). If a separate process is preferred, `sandbox-exec` cannot
  name a multicast address (only `localhost` or `*`): it would need `(remote udp "*:6766")`, to be
  checked on macOS 27.
- **Versions.** Read on UE 5.2; check 5.6 and 5.8 (Epic's experimental `ModelContextProtocol`
  plugin in 5.8 may be a second path: port, macOS support and tools unverified).
- **Arbitrary Python.** Every command is Python with the person's rights inside the editor: only
  Earendel's fixed programs for reads; the model's code only through the card.
- **Live trial.** Needs an Unreal project on this Mac; UE 5.2 is installed in `/Users/Shared/Epic Games`.

Estimate: one session for the client, the tools and their tests; a second for the page, the
per-project install and the live trial.
