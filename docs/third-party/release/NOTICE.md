# Earendel alpha third-party notices

This inventory was taken from the signed Apple Silicon alpha built at Earendel commit `e1b2eccf`. A new build copies this directory into `Contents/Resources/licenses/release`. Existing upstream notices alongside individual files remain part of the distribution.

## Reading the inventory

- [components.tsv](components.tsv) identifies components, versions, upstream sources, declared terms and notice files. Each filename in the notices column is the SHA-256 of the exact bytes in [notices.zip](notices.zip). Identical notices share a file. The last column identifies texts already present in the inspected bundle.
- [files.tsv](files.tsv) maps native and browser payloads to their distributing package. More than one owner can appear when wheel records overlap or a wheel contains a separately identified component. A distributing package's licence alone does not establish the terms of its embedded libraries, artwork or models.
- [macho.tsv](macho.tsv) lists executables and libraries, Mach-O install versions where present, and the libraries each binary requests. System frameworks supplied by macOS appear only as dependencies.
- The crate entries cover the normal dependency trees of the five Rust packages that produce the six shipped Rust executables on arm64 macOS. This conservative Cargo package graph includes procedural macros. It cannot establish which symbols survived linking. Build-only or foreign-platform dependencies have separate terms when redistributed.
- The chat wheel inventory comes from the installed METADATA and RECORD files. Browser Python wheels are inspected inside their ZIP containers. The frontend lock entries come from Open WebUI's v0.11.4 package-lock.json. That list includes optional platform packages and build tools. The minified Svelte output has no complete module-to-chunk map. No standalone Node.js interpreter was identified in the bundle.
- CPython comes from the 20260901 python-build-standalone release. Its matched full archive provides extension linkage metadata and notices omitted from the stripped runtime. The alpha carries the Silero VAD file. The large Whisper and Kokoro weights are separate downloads in this build. They are inventoried as optional because the release script also supports shipping them inside the app.

## Distribution issues

Open WebUI 0.11.4 retains its own licence, including its branding condition. The inspected build replaces its logos, splash screens and app icons. The upstream licence allows this for at most 50 individual end users with direct access in a rolling 30-day period, with specific prior written permission, or with an enterprise licence that expressly permits the changes. No applicable exception was established in this audit. Unrestricted distribution of the modified branding needs a resolution. The wheel contains both LICENSE and LICENSE_HISTORY. [Upstream licensing guidance](https://docs.openwebui.com/license/)

The FFmpeg library in the OpenCV wheel identifies itself as GPL version 3 or later and reports a 7.1.1_3 build with GPL enabled. The OpenCV wheel's generic FFmpeg LGPL notice is insufficient for that build. The PyAV copy identifies itself as LGPL version 3 or later. Both wheel payloads contain x264 and x265. Full terms and corresponding source arrangements for these native builds, espeak-ng and other copyleft payloads require distribution review. [FFmpeg legal information](https://ffmpeg.org/legal.html)

Twemoji graphics are by Twitter and other contributors under CC BY 4.0. The Open WebUI wheel supplies the distributed SVG files. Four files differ from the artwork in upstream v17.0.2 or lack an identical file there. The archive includes the graphics licence. [Twemoji graphics](https://github.com/jdecked/twemoji/tree/v17.0.2)

The terminal fonts use JetBrains Mono patched by Nerd Fonts. The upstream audit includes additional terms for glyph sources. The chat also ships Inter, Vazirmatn and KaTeX fonts. Review the remaining embedded artwork and model licences along with the wheel notices before distribution.

Blank notice fields identify distributions where the inspected release and upstream sources did not establish a complete notice. A declared licence identifier alone does not close those entries. A current corresponding-source offer and legal compatibility of combining every component with AGPL-3.0-only were not established.

## Rechecking a build

From the repository root, set `BUNDLE` to the path of the signed app to inspect. The check only reads its files. It also reports unresolved upstream texts. The locked graph below matches the release build in scripts/build-mac-app.sh.

```sh
mkdir -p output/licence-check
cargo tree --manifest-path host/Cargo.toml --locked \
  --target aarch64-apple-darwin -e normal --prefix none --format '{p}' \
  -p earendel-verify -p earendel-data -p earendel-engine \
  -p earendel-setup -p earendel-documents > output/licence-check/rust-tree.txt
python3 packaging/licences.py "$BUNDLE/Contents/Resources" \
  --cargo-tree output/licence-check/rust-tree.txt
```

The [supplemental source list](supplemental-sources.tsv) records provenance for texts retrieved separately from their distributed packages.
