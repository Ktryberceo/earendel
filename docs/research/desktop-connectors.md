# Desktop connectors: Blender, Unity, Unreal Engine (2026-11-01)

Goal: Arc reads and changes the scene, and runs commands, in an app open on this Mac, always on
loopback. Requirements (from the coordinating session): the connector shows only when the app is
installed; «Installa» downloads a pinned version with its checksum and installs the add-on or plugin
only after a confirmation that says what it will do and where it writes; the local process runs in a
sandbox with network only to localhost; tools load on demand; changes and code execution go through
the confirmation card. Licences incompatible with AGPL-3.0, accounts and cloud services are excluded.

How facts were checked: repository APIs (`projects.blender.org` Gitea API, `gh api`), LICENSE files,
release pages and asset digests; Blender's artifacts were downloaded and read, and their SHA-256
computed locally. Items marked **unverified** were not checked against a primary source.

## Blender — chosen: Blender Lab's official MCP server (v1.0.3)

| | `lab/blender_mcp` (official) | `ahujasid/blender-mcp` ("mcp-for-blender") |
|---|---|---|
| Owner | Blender Lab (Blender project's innovation space); releases published by Dalai Felinto | Siddharth Ahuja |
| Licence | **GPL-3.0-or-later** (add-on `blender_manifest.toml`, server `manifest.json`, SPDX headers) | MIT (GitHub API) |
| Version | v1.0.3, 2026-09-11 (6 releases since v1.0.0, 2026-04-27) | no releases; rolling `main`, last push 2026-10-29 |
| Popularity | 421 888 downloads of the add-on asset, 47 364 of the server bundle | ~33 000 stars |
| Blender | 5.1 or later (extension manifest) | 3.x–5.x legacy add-on |
| Pieces | add-on `mcp-1.0.3.zip` (Blender extension) + server `blender-1.0.3.mcpb` (Python, `uv run blender-mcp`) | `addon.py` + `uvx blender-mcp` |
| Protocol | add-on listens on TCP `localhost:9876`; request `{"type":"execute","code":…,"strict_json":…}\0`, answer JSON `\0`-terminated | TCP 9876, one command per scene action |
| Cloud | none | optional Poly Haven, Sketchfab, Hyper3D Rodin, Hunyuan3D (internet from inside Blender) |

Release assets (SHA-256 computed on the downloads, 2026-11-01):

- `https://projects.blender.org/lab/blender_mcp/releases/download/v1.0.3/blender-1.0.3.mcpb` — 5 500 672 bytes,
  `d6fe04dd17767f7c7fb452142f1f0e6787db575db49f3976a166142683b5b97e`
- `https://projects.blender.org/lab/blender_mcp/releases/download/v1.0.3/mcp-1.0.3.zip` — 17 975 bytes,
  `a7a9da816192502e5a0a202a396444e266b47d8fc4f74ad4698048bd43040707`
- The source tarball (`/archive/v1.0.3.tar.gz`) is behind a browser challenge for scripts; the release
  assets are not, so they are what Earendel pins.

Server dependencies (`pyproject.toml`): `mcp[cli]>=1.2.0,<2`, `pyyaml`, `docutils`, Python ≥ 3.10.
Earendel's Python already carries `mcp==1.27.2` and `pyyaml==6.0.3` for the chat
(`packaging/open-webui/requirements.txt`, hash-pinned). `docutils` is imported at start-up
(`blmcp/tools_helpers/rst_parse_docs.py`), so it is pinned too:
`docutils-0.23-py3-none-any.whl` from PyPI, `25d013af9bf23bc1c7b2b093dff4208166c53a94786c9e447808335ef1185fea`
(BSD-2-Clause / public domain, with GPL-3.0 parts; licences in the wheel).

Tools (server v1.0.3) and their annotations, as the server declares them:

- read-only: `get_objects_summary`, `get_object_detail_summary`, `get_blendfile_summary_datablocks`,
  `…_missing_files`, `…_of_linked_libraries`, `…_path_info`, `…_usage_guess`,
  `get_screenshot_of_window_as_image`, `get_screenshot_of_area_as_image`, `get_screenshot_of_window_as_json`,
  `search_api_docs`, `search_manual_docs`, `get_python_api_docs`, `render_viewport_to_path`;
- destructive: `execute_blender_code` (any Python in Blender, full `bpy`), `execute_blender_code_for_cli`
  (starts another Blender in the background), `render_thumbnail_to_path`, `jump_to_tab_by_name`,
  `jump_to_tab_by_space_type`, `jump_to_view3d_object_by_name`, `jump_to_view3d_object_data_by_name`.

Every tool sends Python to the add-on; the read-only ones send fixed code that ships in the pinned
server, so it is covered by the checksum. The Blender API reference and user manual travel inside the
server (`blmcp/data`), so documentation search works offline.

Risks, and what Earendel does about each:

1. **Arbitrary code in Blender** (`execute_blender_code`): Blender runs with the person's rights. The
   add-on's `WeakSandboxForLLM` only blocks `sys.exit` and a few operators; it says itself that it is
   not a sandbox. → Earendel treats every tool not marked read-only as a write: in the chat it waits
   for the person's yes on that exact call (the code shown whole, up to 4 000 characters, invisible
   characters made visible); a job may never run it; the «Modifiche permesse senza chiedere» switch
   is refused for desktop connectors (`always_confirmed`).
2. **A read-only tool that writes**: `render_viewport_to_path` writes an image where the model says.
   → Earendel takes away its `readOnlyHint` (`desktop::BLENDER_WRITES`), so it is confirmed too.
3. **A tool that starts Blender**: `execute_blender_code_for_cli`. → Never offered
   (`desktop::BLENDER_HIDDEN`); the sandbox also forbids starting programs.
4. **The add-on's port has no authentication**: while it is started, any program of this Mac can send
   code to Blender on 9876. This is the add-on's design, not Earendel's. → The plan says so, and tells
   the person to stop the add-on when not needed.
5. **"Allow Online Access"**: the add-on refuses to start unless Blender's online access is on, though
   it only opens a local port (its own code notes this is a grey area). → Earendel does not change the
   setting; the plan's "Dopo" tells the person to switch it on.

Why not `ahujasid/blender-mcp`: MIT and very popular, but no releases to pin (only a moving branch),
tools without read-only annotations (every call would need a confirmation, or Earendel would have to
guess), and its asset tools reach the internet from inside Blender. The official server is GPL-3.0-or-later
(compatible: AGPL-3.0 §13 and GPL-3.0 §13 allow combining; besides, Earendel downloads it on the
person's request and does not ship it), released, annotated, and maintained by Blender itself.

### How Earendel integrates it (host/crates/host/src/connectors/desktop.rs)

- **Detection**: `desktop::find` looks under `/Applications`, `~/Applications` and
  `/Users/Shared/Epic Games` (five folders deep, links not followed, never inside a bundle) for
  bundles whose `CFBundleIdentifier` is Blender's (`org.blenderfoundation.blender`), Unity's editor
  (`com.unity3d.UnityEditor…`) or Unreal's (`com.epicgames.UnrealEditor`), reading `Info.plist` with
  `plutil`. `GET /earendel/connectors/apps` answers which are installed (for the first meeting with
  Arc); the Connettori page lists a desktop connector only while its app is there.
- **Plan and install**: the page shows `install_plan` (what is downloaded, where it is written, what
  Blender is asked to do, how to remove it, what to do in Blender afterwards). `POST
  /earendel/connectors/blender/install` must carry that plan's token (`409 confirmation_required`
  otherwise): nothing is downloaded or run before the yes. Then each file is checked against its pin
  before anything is written; the server and docutils are unpacked (named members only, no links)
  into `~/Library/Application Support/Earendel/connectors/blender`; Blender's program is checked with
  `codesign --verify --ignore-resources` against the Blender Foundation's team (`68UA947AUU`), so a
  bundle that only claims Blender's identifier is never run (a strict check fails on the real 5.2.1,
  which changes files in its own bundle; the program and its signer are still checked); Blender is run in the background
  with `--command extension install-file --repo user_default --enable <zip>` (never
  `--factory-startup`, which would overwrite the person's preferences); the receipt is written last.
- **Uninstall**: `POST …/blender/uninstall` runs `--command extension remove user_default.mcp` and
  deletes the connector's folder. Reversible: the add-on is an ordinary user extension.
- **Sandbox**: the server runs as `python3 -I -B run.py <server> <deps> <site-packages>` with
  Earendel's own Python, under `sandbox-exec` with `desktop::profile`: deny by default; it may execute
  only that Python, read the system libraries, Python's folder, the chat's site-packages and its own
  folder, write only `connectors/blender/work`, and connect only to `localhost:9876`. No proxy and no
  other network. Tested with a stand-in server under the real profile (it reaches the port, not
  another one; it cannot write outside its work folder, nor its own code).
- **On demand**: Blender's tools reach the chat only through `cerca_strumenti` / `usa_strumento`, like
  every connector (docs/measurements/deferred-connector-tools.md); a job sees only the read tools.

To try live (not done here: the real server was not run in this session): Blender 5.2.1 with the
add-on started; `get_objects_summary` through the chat; an `execute_blender_code` card, then the yes;
that the sandbox profile is enough for the real server under the bundled Python (it was written from
the existing GitHub profile and tested with a stand-in); that `extension remove user_default.mcp` is
the right package id.

## Unity — chosen: MCP for Unity (CoplayDev) 10.3.0; built on `ai/desktop-unity`

- **Unity's own MCP** (in `com.unity.ai.assistant`): the 2.19 docs mark it deprecated in favour of
  the Unity CLI; it is part of Unity AI, which runs on Unity Points and a Unity account; licence is
  Unity's proprietary terms (exact terms **unverified**). **Excluded** (proprietary, account).
- **CoplayDev/unity-mcp ("MCP for Unity")**: **MIT** (LICENSE file), ~15.6k stars, v10.3.0
  (2026-10-04, tag commit `aa5fc638d623f56178d50329d9ad8c541a57fe66`), active. **Chosen.**
- **IvanMurzak/Unity-MCP**: Apache-2.0, v1.6.0 (2026-10-31), but it downloads a .NET server binary
  and NuGet packages from inside Unity at run time, and steers to a cloud sign-in. Second choice.

What was read in the source at the tag (not run):

- Unity side: UPM package `com.coplaydev.unity-mcp` (folder `MCPForUnity/`, Unity 2021.3+, C#
  compiled by Unity). In stdio mode the editor listens on `127.0.0.1` from port 6400, or the next
  free one up to 6499 (`PortManager.cs`), and writes its port in `~/.unity-mcp/unity-mcp-port-*.json`
  and `unity-mcp-status-*.json`. The default transport is HTTP (the editor connects to a server on
  localhost:8080); the person switches it to «Stdio» once in Window › MCP for Unity.
- Server: `mcpforunityserver` 10.3.0 (FastMCP 3; PyPI wheel
  `89d8cc1227f7ed253e36e817880cf521799c27d4b83f61d159e1776a04a6f6c7`), `--transport stdio`.
  Its `uv.lock` fixes 71 run-time packages for CPython 3.12 on arm64 (18.5 MB of wheels, each with
  its SHA-256). Their licences (PyPI, and `caio` from its repository): MIT, BSD, Apache-2.0,
  MPL-2.0, PSF-2.0, ISC, Unlicense — all compatible.
- Tools: ~50, honestly annotated. Read-only: `unity_docs`, `unity_reflect`, `find_in_file`,
  `validate_script`, `get_sha`, `manage_script_capabilities`, `get_test_job`,
  `debug_request_context`. Declared not destructive, idempotent and closed-world (they may make
  Unity refresh, or clear the console): `find_gameobjects`, `read_console`. Destructive:
  `manage_scene`, `manage_gameobject`, `manage_asset`, `manage_script`, … and the code runners
  `execute_code` (C#), `execute_menu_item`, `execute_custom_tool`, `batch_execute`. Cloud,
  bring-your-own-key: `generate_image`, `generate_audio`, `generate_model` (fal.ai, OpenRouter).
- Telemetry: on by default, to `https://api-prod.coplay.dev/telemetry/events` (core/telemetry.py),
  off with `DISABLE_TELEMETRY` / `UNITY_MCP_DISABLE_TELEMETRY` / `MCP_DISABLE_TELEMETRY`. The editor's
  events are handed to the server (`TelemetryHelper.SendTelemetryToMcpServer`), never sent by Unity.
  The server writes a customer id and logs under the home (`~/Library/Application Support/UnityMCP`,
  a log dir).
- Network from inside Unity, only on the person's click in the package's own windows: Roslyn DLLs
  from NuGet («Install All Dependencies»), uv's installer, the skill sync from GitHub, UPM packages.
  On load the package may rewrite the MCP config of other clients the person had already configured
  with it (`StartupConfigRewrite`, only for existing configs).

How Earendel integrates it (`host/crates/host/src/connectors/desktop/unity.rs`):

- **One project at a time, chosen by the person**: the page offers the projects Unity Hub lists
  (`~/Library/Application Support/UnityHub/projects-v1.json`, each checked: Assets,
  ProjectSettings/ProjectVersion.txt, Packages/manifest.json, Unity 2021.3+) or a folder they pick.
  `POST /earendel/connectors/unity/plan {"project"}` gives the plan for that project; the install
  carries the plan's token and the same project (a yes for one project is not a yes for another).
- **Install**: the package's source archive (GitHub's archive of the tag,
  `1aacc170a7cc6d7b0f3adf0ddd525b766ee926ae44693dc9261969129b06b3b4`), the server's wheel and the 71
  wheels, all downloaded and checked before anything is written (pins in `unity_pins.json`, made from
  the lock by `scripts/pin_unity_mcp_server.py`). Only `MCPForUnity/` is taken from the archive; each
  wheel is unpacked without its `*.data` (no scripts). Everything lands in
  `~/Library/Application Support/Earendel/connectors/unity`. The project gets one line in
  `Packages/manifest.json`, `"com.coplaydev.unity-mcp": "file:<Earendel's copy>"`, keys and order
  kept, the original copied to `connectors/unity/backups` first. A project that already has the
  package from elsewhere is left alone. Unity is never run by Earendel.
- **Uninstall**: the line comes out of every project it went into (only if it is Earendel's), then
  the folder is deleted.
- **Sandbox**: Earendel's Python with `-I -B`, the server's own packages only; reads its folder,
  Python's and `~/.unity-mcp`; writes only `connectors/unity/work`, which is also its `HOME` (its
  customer id and logs stay there); network only to `localhost:6400`–`6499`. Telemetry switched off
  by the three variables, and unable to leave anyway.
- **Tools**: the cloud generators, `import_model`, `blender_bridge` and `manage_tools` (which would
  change what the server shows) are never offered. Beyond the server's read-only tools, Earendel
  runs at once only reads it reviewed in the pinned source (`unity::REVIEWED_READS`):
  `find_gameobjects`, and `read_console` unless `action` is `clear`. A server's other hints never
  make a tool a read. Everything else waits for the person's yes; jobs only read; no writes without asking.
- **Manifest writes** never go through a link: `Packages` must be a real folder and the manifest a
  real file, checked when the project is chosen and again just before the rename; the temporary file
  is new, with a random name and `O_NOFOLLOW`.

Risks: GitHub's tag archives are not formally guaranteed byte-stable (a change makes the install
fail on the checksum, never install something else); `execute_code` runs C# with the person's rights
in the editor (each call confirmed); the package's own windows can download Roslyn or uv on the
person's click (nothing Earendel asks for, the plan says so).

To try live: a Unity 6 project; install from the page; in Unity, wait for the import, Window › MCP
for Unity › Stdio › Start; in the chat, `find_gameobjects`, then a change through the card; check
that the server starts under the sandbox with Earendel's Python (it was tested with a stand-in) and
that `~/Library/Application Support/UnityMCP` is not created.

## Unreal Engine — no acceptable third-party plugin; deferred

- C++ plugin bridges: **chongdashu/unreal-mcp** (~2.1k stars), **flopperam/unreal-engine-mcp**,
  **kvick-games/UnrealMCP**: no LICENSE file (MIT only claimed in the README), no releases or tags,
  and a C++ compile with Xcode for each engine version. **Excluded**: nothing to pin, licence not
  established.
- **runreal/unreal-mcp**: MIT, Node server, uses the engine's built-in Python Remote Execution (no
  plugin, no compile), but stale since 2025-06 (v0.1.4) with unpinned dependency ranges.
- **Epic, built in**: Python Editor Script Plugin with Remote Execution (UDP multicast discovery,
  default 239.0.0.1:6766, then a TCP command channel; runs any Python) — no download at all; and,
  from UE 5.8, an experimental `ModelContextProtocol` plugin (HTTP in the editor; port, macOS support
  and tools **unverified**).

Plan: [docs/design/unreal-remote-execution.md](../design/unreal-remote-execution.md). Direction when it is built: no third-party code. Earendel's host speaks Python Remote Execution
itself (a small Rust client, multicast bound to 127.0.0.1), with read tools modelled on runreal's
(MIT) and `editor_run_python` confirmed; the plan enables the Python plugin and Remote Execution in
the project's config, which is the only change to the person's files. Or Epic's MCP plugin on 5.8+,
after a live check. **Deferred**: it is a new protocol client, not a pinned download, and needs an
Unreal project to try live.
