# Offline installer — design (2026-10-29)

Goal (ROADMAP M9, EAR-140): one folder or disk image that installs Earendel on an Apple Silicon Mac
with no network and leaves it fully working: chat, documents, images, developer jobs with Rust,
Python, Node and ffmpeg. Web search is the one online feature (founder decision) and simply reports
that it is offline.

Inventory of what has to be in it: [dependencies.md](dependencies.md).

## The kit

```
Earendel-Offline-<version>/            folder on an external disk, or the same tree in a .dmg
  Earendel.app                         signed, notarized, stapled
  LEGGIMI.txt                          Italian: what to do, what is needed (Apple CLT), sizes
  kit/
    manifest.json                      schema, Earendel version, every file: path, bytes, sha256, role
    SHA256SUMS                         the same list for `shasum -a 256 -c` by hand
    models/                            GGUF weights + their engine metadata (format from embedded-engine)
      light/  medium/  embedding/  vision/  heavy/ (optional part)
    toolchains/                        the archives of scripts/prepare_toolchains.py PINS, as downloaded
    chat/                              what native Open WebUI needs offline (from owui-native)
    apple/                             empty unless the founder puts his own Command Line Tools .pkg here
```

Two parts, so a Mac with little disk is not forced to take Heavy:

| Part | Content | Size (2026-10-29) |
|---|---|---|
| core | app 0.1 GB, Light 6.6, Medium 17.7, embedding 2.5, vision 6.1, toolchains 0.26, chat (estimate) 1–2 | ≈ 35 GB |
| heavy | Heavy 22.6 | 22.6 GB |
| apple (founder) | Command Line Tools for Xcode 27 `.pkg` | ≈ 1 GB download, 1.6 GB installed |

Models do not compress, so a disk image is `UDRO` (read-only, uncompressed) on APFS, or the folder is
copied as is. The volume must hold files over 4 GB (APFS or exFAT, never FAT32).

## Why each piece is trustworthy offline

- **The app.** Notarized and stapled: Gatekeeper validates the stapled ticket without the network
  (`xcrun stapler validate`, `spctl -a -vv`), already part of `scripts/notarize-mac-app.sh`.
- **Everything else.** `kit/manifest.json` is written by the kit builder from files it verified
  against pins (model digests, `prepare_toolchains.PINS`, chat lock files). The app carries the
  SHA-256 of the manifest it was built for (a resource inside the signed app), so a changed manifest
  is refused, and the manifest's per-file SHA-256 is checked while copying. Nothing from the kit is
  executed before its checksum matches; downloaded programs are installed by copying, never by their
  own install scripts.
- **Apple's tools.** Command Line Tools may not be redistributed, so the kit only names the folder;
  the founder downloads the `.pkg` once from developer.apple.com with his Apple ID. Its signature is
  checked by `pkgutil --check-signature` (Apple's certificate chain is on every Mac, no network).

## Installing

1. The person opens `Earendel.app` from the kit (or copies it to Applications first; the founder
   always does this step himself).
2. Setup finds `kit/manifest.json` next to the app (or asks for the folder), checks its SHA-256
   against the one in the app, and enters **offline mode**: `EARENDEL_OFFLINE=1` for every setup
   script, where `installer_io.download`, `prepare_models` pulls and Docker pulls refuse instead of
   trying the network. A missing piece is an error that names the file, never a download.
3. Free space is checked against the manifest's totals (plus the working reserve that
   `prepare_models.SIZES` already uses).
4. Copy and verify, with the setup window's progress bar (hashing at SSD speed, ≈ 1–2 GB/s; an
   external USB disk is the limit, ≈ 0.3–1 GB/s, so 35 GB takes 1–2 minutes):
   - models into the engine's model folder in `~/Library/Application Support/Earendel/`;
   - `prepare_toolchains.py --offline --archives kit/toolchains` into
     `~/Library/Application Support/Earendel/toolchains` (the Rust host reads it from there);
   - the chat's files as owui-native defines them.
5. Apple's tools: if `xcrun --find clang` fails and `kit/apple/*.pkg` exists, setup verifies its
   signature and asks macOS to install it (`installer -pkg … -target /`, administrator password in
   macOS's own dialog). Without it the app still works; the readiness check says that Rust, Swift
   and C builds are unavailable and why.
6. First start as today; every model is already on disk, so no pull is attempted.

## Building the kit (online, on the founder's Mac)

`scripts/build-offline-kit.sh <dist-dir> <output>` (to write):

1. copy the notarized `Earendel.app` from `<dist-dir>`;
2. `prepare_toolchains.py --download-only --archives <output>/kit/toolchains`;
3. export the pinned models from the engine's store into `kit/models` (format and pins from
   embedded-engine), verifying each against its pinned digest;
4. the chat's offline files from owui-native's lock;
5. write `manifest.json` and `SHA256SUMS`; put the manifest's SHA-256 into the app **before**
   signing (so the kit is built with the release, not after it);
6. optional: `hdiutil create -fs APFS -format UDRO -srcfolder <output> Earendel-Offline-<version>.dmg`.

## Proof (with the coordinator's go)

On a fresh macOS user account with Wi-Fi off and Ethernet unplugged, or a macOS VM
(Virtualization.framework, e.g. UTM) with no network device:

1. `curl -sI https://example.com` fails (no network) — recorded.
2. Install from the kit; record the time and that no process opened a non-loopback connection
   (`nettop -m tcp -L 1` during setup, or the VM's network counters at zero).
3. Use Earendel as a person would: a chat answer, a document question, an image description, and
   five unseen project requests (Rust CLI, Python with a file, Node service, ffmpeg clip, a native
   window app), each program used by hand (AGENTS.md §4).
4. Web search answers that it is offline; nothing else does.

## Open points

- The model file format and the engine's model folder come from embedded-engine; the chat's
  offline files from owui-native. This design only fixes the kit's frame and its checks.
- Readiness check in the app (M2 task 2) is what tells a person a piece is missing; the installer
  reuses it.
- An x86_64 Mac is out of scope: the pins are darwin-arm64 only.
