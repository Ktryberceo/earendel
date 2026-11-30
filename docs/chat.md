# The chat

Earendel ships Open WebUI inside the app. The Rust host starts it and proxies chat requests. Conversations are stored in SQLite and vectors in embedded Chroma under the Earendel support folder. A new installation uses the bundled chat directly. [Supervisor](../host/crates/host/src/chat_server.rs) · [Launcher](../scripts/open_webui_serve.py)

## How it runs

| Component | Responsibility |
| --- | --- |
| [Package builder](../scripts/bundle-open-webui.sh) | Install the [pinned requirements](../packaging/open-webui/requirements.txt) with hash verification, apply the chat assets, prepare bytecode and write provenance and manifest files. |
| [Startup](../scripts/mac-setup.sh) | Select the native chat, start the host, configure models and handle upgrades. |
| [Supervisor](../host/crates/host/src/chat_server.rs) | Start the Python child, set its data and static paths, configure its local engine and embeddings, write the chat log and restart after failure. |
| [Host view](../host/crates/host/src/task_loop/view.rs) | Set the visible app and chat title. |
| [Web search](../host/crates/host/src/web_search.rs) | Handle Open WebUI's external search callback using the configured providers. Web searches can access the network. |

The host normally listens on loopback port 47321 and the chat child on 47322. With the embedded engine, the port used for inference follows the engine address selected at startup. The chat child is configured for offline operation, with telemetry and automatic version checks disabled. Its SQLite database, vector store and writable static files live outside the signed app. Stored WebUI settings can affect subsequent launches.

## Reading a project result

The chat shows the delivered files and a “What Arc did” line. In the native app, select that line to see the steps in the side panel. Background activity is scoped to the selected chat. Changes shows file diffs, and Files opens a preview. A newly delivered web page can include an Open link to the Browser tab. Opening the page and trying the requested interaction is how to check what it does. [Chat integration](../packaging/loader.js) · [Background activity](../packaging/TerminalPage.swift)

## The one-time upgrade from the chat in Docker

Older installations can have conversations in a Docker-hosted Postgres database. The [migration](../host/crates/setup/src/docker_chats.rs) first handles an old chat container occupying the new service's port. It then reads conversations from the available database and imports them into the native chat. A local import record tracks completed conversations so preparation can resume.

Once migration succeeds, setup disables automatic restart of the old chat container. The database and its volumes are retained. If Docker or the old database is unavailable, the migration can be retried. Attached files and document vectors are separate from the conversation records.

## Third-party notices

The pinned release is Open WebUI 0.11.4. Its distribution includes the Open WebUI License with branding terms. The builder copies Earendel images, including the logo and favicon, into the frontend assets. The host displays the combined name **Earendel · Open WebUI**. The data manifest and the installed distribution's license files identify what was included. These observations describe the packaging; distribution terms and required notices belong in the [third-party inventory](third-party/).
