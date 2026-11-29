# Security

Report issues that expose a person's data, bypass a chosen restriction, or let a model, web page or file perform an action outside its granted access.

## Reporting

Use the repository's private vulnerability reporting option when available. Include the Earendel and macOS versions, the relevant settings, the expected boundary and what you observed. Remove credentials, personal files and conversation content from supporting material.

## Expected boundaries

- Terminal permissions depend on the selected level. Protected restricts commands using the macOS sandbox and allows selected system resources and services required by tools. Open executes with the account's permissions. A project's action journal can account for changes inside that project. [Terminal implementation](host/crates/sandbox/src/terminal.rs)
- Cloud inference requires an authorized Earendel request and an enabled provider. Metered providers have a daily budget. The ChatGPT subscription path uses the plan's own limits. [Engine gate](host/crates/engine/src/cloud/) · [Inference dispatch](host/crates/engine/src/facade.rs)
- The bundled package mirror and embedded model catalog use pinned sources and integrity checks. Programs running in an open terminal can access other sources according to the account's permissions. [Mirror](host/crates/engine/src/mirror.rs) · [Model catalog](host/crates/engine/src/catalog.rs)
- External clients require local pairing for access to the app's tools. The app can revoke an approved client. [External clients](docs/external-clients.md)
