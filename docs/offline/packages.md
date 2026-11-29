# Offline packages for projects

Earendel maintains a curated mirror for Rust, Python and Node projects. The normal app build lets the engine download it during preparation. A build with `EARENDEL_BUNDLE_MIRROR=1` instead includes a verified copy under the app's Resources directory. The host discovers a local mirror using `EARENDEL_OFFLINE_PACKAGES`, the support folder, or the bundled copy. The preparation scripts use `EARENDEL_OFFLINE_PACKAGES_DIR` to choose where to assemble one. [Build](../../scripts/build-mac-app.sh) · [Host discovery](../../host/crates/sandbox/src/toolchains.rs)

| Ecosystem | Mirror data | Pins in the repository |
| --- | --- | --- |
| Cargo | Vendored crates and their file checksums | [Cargo.lock](../../scripts/offline-packages/cargo/Cargo.lock) and [crate sources](../../scripts/offline-packages/cargo/sources-cargo.json) |
| Python | Wheels for the corresponding interpreter. The embedded download uses CPython 3.12 arm64 packages. | [3.12 wheels](../../scripts/offline-packages/python/wheels-cp312.txt), [3.15 developer wheels](../../scripts/offline-packages/python/wheels-cp315.txt) |
| npm | Registry metadata and a content-addressed package cache | [Package lock](../../scripts/offline-packages/npm/package-lock.json), [npm sources](../../scripts/offline-packages/npm/sources-npm.json) |

The [download code](../../host/crates/engine/src/mirror.rs) turns pinned sources into downloadable pieces. The [bundle verifier](../../scripts/offline-packages/bundle.py) checks a prepared mirror against the pins before copying files. The [manifest generator](../../scripts/offline-packages/manifest.py) records versions and license policy results. The pins determine which dependencies can be satisfied offline. An arbitrary package or feature outside the set can still require network access.

## Using and maintaining the set

The [offline packages skill](../../scripts/developer-skills/offline-packages.md) gives dependency declarations and project examples for all three ecosystems. The host can install listed Python and npm packages for a job and give the Cargo dependency declaration for a crate. The available registry and shell behavior also depend on the job's terminal settings.

For mirror maintenance, [the preparation script](../../scripts/offline-packages.sh) has separate Cargo, Python, npm and manifest stages. The source tree includes [Rust smoke projects](../../scripts/offline-packages/cargo/smoke/) and a [Python verification script](../../scripts/offline-packages/verify-python.sh). Building a mirror needs the platform tools, disk space and access to the package sources. A fresh source checkout contains the pins and fixtures.
