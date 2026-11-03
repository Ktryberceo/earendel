# Third-party crates of earendel-tables

Added 2026-11-03 for CSV and spreadsheet files of any size (`host/crates/tables`,
docs/design/big-tables.md). Fetched once at build time from crates.io, pinned with `=` in
`host/crates/tables/Cargo.toml` and by checksum in `host/Cargo.lock`; nothing is downloaded at run
time. Every license is compatible with AGPL-3.0. License texts of the direct dependencies (in bold)
not already listed for earendel-documents are in `scripts/licenses/` (`duckdb-MIT.txt`,
`csv-MIT.txt`, `encoding_rs-MIT.txt` with `encoding_rs-WHATWG.txt`; calamine, zip and quick-xml (XML exports, 0.41.0, MIT) are shared with earendel-documents).

- DuckDB is compiled from the source tarball shipped inside `libduckdb-sys` (`bundled`): DuckDB
  1.5.x, MIT, Stichting DuckDB Foundation; its own third-party components are listed in DuckDB's
  repository (`third_party/`, MIT, BSD and Apache-2.0 licenses).
- `ureq`, `rustls`, `ring`, `webpki-roots` and their dependencies are build-dependencies of
  `libduckdb-sys` used only to download a prebuilt library when `bundled` is off
  (`libduckdb-sys/build.rs`); with `bundled` they are compiled into the build script and never
  run. `webpki-roots` is CDLA-Permissive-2.0 (data), `tiny-keccak` CC0-1.0.
- `crossterm_winapi`, `linux-raw-sys` and the `windows*` crates are for other targets and are not
  built on macOS.

New crates in the lock file with this change:

| Crate | Version | License | sha256 (Cargo.lock) |
|---|---|---|---|
| ahash | 0.8.12 | MIT OR Apache-2.0 | `5a15f179cd60c4584b8a8c596927aadc462e27f2ca70c04e0071964a73ba7a75` |
| android_system_properties | 0.1.6 | MIT OR Apache-2.0 | `ae221649c9976a6f6c56ae1facf410f3ddb33cc661c4b7b61020a912d4237fbc` |
| arrow | 58.4.1 | Apache-2.0 | `c943b9bec582e47f8394e44713c3cbfbe645fd049e3a7771585f54849c710fe6` |
| arrow-arith | 58.4.1 | Apache-2.0 | `8b13b85a6a547a1669114e418f6ab3c3e39c2edb1b8be5ab2889e5739a433ae9` |
| arrow-array | 58.4.1 | Apache-2.0 AND MIT | `7b11eb61b95868592ad6edbd537465a6940eb3c81a875addecec24283301b267` |
| arrow-buffer | 58.4.1 | Apache-2.0 | `53ee609a07eb721c2e4a7669d7bb88e2106c560e7dec1219096fecf5eae356d1` |
| arrow-cast | 58.4.1 | Apache-2.0 | `9575323ffeb4bc6955f39bf8716f734671a32780f1fac9ba6c2891048fc0ea1f` |
| arrow-data | 58.4.1 | Apache-2.0 | `10791765e6927cdd8ace5bf0e51a69f38a1c3aded2db93561b003c332d02ee2a` |
| arrow-ord | 58.4.1 | Apache-2.0 | `908a1b5aeefce5c6eb2a0a4e98f4ccacbd441fe0ed23fb799e634cd0135821e5` |
| arrow-row | 58.4.1 | Apache-2.0 | `5383b1676492a509032f06fa4ca9522c886036aec4ebe8261bebfbce904af667` |
| arrow-schema | 58.4.1 | Apache-2.0 | `8506ad465ebb9483bb6efa1e2e78a313549122c6dd67dc2f7087297b762eaede` |
| arrow-select | 58.4.1 | Apache-2.0 | `fd0f0a0d641356ae2df829af5d635ed9fb93fbeb0d39f3239487cb5fdb37a6ef` |
| arrow-string | 58.4.1 | Apache-2.0 | `bd245a358d52e77bfcb99dc3e21f04b947383271b7a0b9ca8feec43e9039234d` |
| atoi | 2.0.0 | MIT | `f28d99ec8bfea296261ca1af174f24225171fea9664ba9003cbebee704810528` |
| base64 | 0.22.1 | MIT OR Apache-2.0 | `72b3254f16251a8381aa12e40e3c4d2f0199f8c6508fbecb9d91f575e0fbb8c6` |
| cast | 0.3.0 | MIT OR Apache-2.0 | `37b2a672a2cb129a2e41c10b1224bb368f9f37a2b16b612598138befd7b37eb5` |
| cfg_aliases | 0.2.2 | MIT | `f079e83a288787bcd14a6aea84cee5c87a67c5a3e660c30f557a3d24761b3527` |
| chrono | 0.4.45 | MIT OR Apache-2.0 | `1aa79e62e7697b8e29b513a68abacf485adcd1fe8284a4316c5ae868e6633327` |
| comfy-table | 7.1.4 | MIT | `4a65ebfec4fb190b6f90e944a817d60499ee0744e582530e2c9900a22e591d9a` |
| const-random | 0.1.18 | MIT OR Apache-2.0 | `87e00182fe74b066627d63b85fd550ac2998d4b0bd86bfed477a0ae4c7c71359` |
| const-random-macro | 0.1.16 | MIT OR Apache-2.0 | `f9d839f2a20b0aee515dc581a6172f2321f96cab76c1a38a4c584a194955390e` |
| crossterm | 0.28.1 | MIT | `829d955a0bb380ef178a640b91779e3987da38c9aea133b20614cfed8cdea9c6` |
| crossterm_winapi | 0.9.1 | (other targets) | `acdd7c62a3665c7f6830a51635d9ac9b23ed385797f70a83bb8bafe9c572ab2b` |
| crunchy | 0.2.4 | MIT | `460fbee9c2c2f33933d720630a6a0bac33ba7053db5344fac858d4b8952d77d5` |
| **csv** | 1.4.0 | Unlicense/MIT | `52cd9d68cf7efc6ddfaaee42e7288d3a99d613d4b50f76ce9827ae0c6e14f938` |
| csv-core | 0.1.13 | Unlicense/MIT | `704a3c26996a80471189265814dbc2c257598b96b8a7feae2d31ace646bb9782` |
| **duckdb** | 1.10506.1 | MIT | `1a46cc5f64f534993bae616668a94b1b8e58295c2bd39f85afef7c44297817da` |
| filetime | 0.2.29 | MIT/Apache-2.0 | `5c287a33c7f0a620c38e641e7f60827713987b3c0f26e8ddc9462cc69cf75759` |
| foldhash | 0.1.5 | Zlib | `d9c4f5dac5e15c24eb999c26181a6ca40b39fe946cbe4c263c7209467bc83af2` |
| futures-core | 0.3.34 | MIT OR Apache-2.0 | `92d699e522242e69e3003b94ecc1f960f3a5e015aa7c5d7486e65ad01dd94f5e` |
| futures-task | 0.3.34 | MIT OR Apache-2.0 | `cd417de3d1d015fc3bfd2b1ea46dfc7bab72ef86f1cc7cc9c78e728b34a6d1fd` |
| futures-util | 0.3.34 | MIT OR Apache-2.0 | `0d50a92467f8ba5dd6e3ee5d4bd04d73ab2e4e1c44474a0674821dfce14b79bc` |
| getrandom | 0.3.4 | MIT OR Apache-2.0 | `899def5c37c4fd7b2664648c28120ecec138e4d395b459e5ca34f9cce2dd77fd` |
| half | 2.7.1 | MIT OR Apache-2.0 | `6ea2d84b969582b4b1864a92dc5d27cd2b77b622a8d79306834f1be5ba20d84b` |
| hashbrown | 0.15.5 | MIT OR Apache-2.0 | `9229cfe53dfd69f0609a49f65461bd93001ea1ef889cd5529dd176593f5338a1` |
| hashlink | 0.10.0 | MIT OR Apache-2.0 | `7382cf6263419f2d8df38c55d7da83da5c18aef87fc7a7fc1fb1e344edfe14c1` |
| heck | 0.5.0 | MIT OR Apache-2.0 | `2304e00983f87ffb38b55b444b5e3b60a884b5d30c0fca7d82fe33449bbe55ea` |
| iana-time-zone | 0.1.65 | MIT OR Apache-2.0 | `e31bc9ad994ba00e440a8aa5c9ef0ec67d5cb5e5cb0cc7f8b744a35b389cc470` |
| iana-time-zone-haiku | 0.1.2 | MIT OR Apache-2.0 | `f31827a206f56af32e590ba56d5d2d085f558508192593743f16b2306495269f` |
| jobserver | 0.1.35 | MIT OR Apache-2.0 | `1c00acbd29eabad4a2392fa0e921c874934dbbf4194312ad20f04a0ed67a3cb3` |
| lexical-core | 1.0.6 | MIT/Apache-2.0 | `7d8d125a277f807e55a77304455eb7b1cb52f2b18c143b60e766c120bd64a594` |
| lexical-parse-float | 1.0.6 | MIT/Apache-2.0 | `52a9f232fbd6f550bc0137dcb5f99ab674071ac2d690ac69704593cb4abbea56` |
| lexical-parse-integer | 1.0.6 | MIT/Apache-2.0 | `9a7a039f8fb9c19c996cd7b2fcce303c1b2874fe1aca544edc85c4a5f8489b34` |
| lexical-util | 1.0.7 | MIT/Apache-2.0 | `2604dd126bb14f13fb5d1bd6a66155079cb9fa655b37f875b3a742c705dbed17` |
| lexical-write-float | 1.0.6 | MIT/Apache-2.0 | `50c438c87c013188d415fbabbb1dceb44249ab81664efbd31b14ae55dabb6361` |
| lexical-write-integer | 1.0.6 | MIT/Apache-2.0 | `409851a618475d2d5796377cad353802345cba92c867d9fbcde9cf4eac4e14df` |
| **libduckdb-sys** | 1.10506.1 | MIT | `113d1c26c9f518405a17b5729bb6ab6abf029fdc46626406922cf9a8dc9b4609` |
| libm | 0.2.16 | MIT | `b6d2cec3eae94f9f509c767b45932f1ada8350c4bdb85af2fcab4a3c14807981` |
| linux-raw-sys | 0.4.15 | (other targets) | `d26c52dbd32dccf2d10cac7725f8eae5296885fb5703b261f7d0a0739ec807ab` |
| nix | 0.31.3 | MIT | `cf20d2fde8ff38632c426f1165ed7436270b44f199fc55284c38276f9db47c3d` |
| num-complex | 0.4.6 | MIT OR Apache-2.0 | `73f88a1307638156682bada9d7604135552957b7818057dcef22705b4d509495` |
| r-efi | 5.3.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later | `69cdb34c158ceb288df11e18b4bd39de994f6657d83847bdffdbd7f346754b0f` |
| regex | 1.13.1 | MIT OR Apache-2.0 | `f020237b6c8eed93db2e2cb53c00c60a8e1bc73da7d073199a1180401450218d` |
| rustix | 0.38.44 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | `fdb5bc1ae2baa591800df16c9ca78619bf65c0488b41b96ccec5d11220d8c154` |
| ryu | 1.0.23 | Apache-2.0 OR BSL-1.0 | `9774ba4a74de5f7b1c1451ed6cd5285a32eddb5cccb8cc655a4e50009e06477f` |
| slab | 0.4.12 | MIT | `0c790de23124f9ab44544d7ac05d60440adc586479ce501c1d6d7da3cd8c9cf5` |
| strum | 0.27.2 | MIT | `af23d6f6c1a224baef9d3f61e287d2761385a5b88fdab4eb4c6f11aeb54c4bcf` |
| strum_macros | 0.27.2 | MIT | `7695ce3845ea4b33927c055a39dc438a45b059f7c1b3d91d38d10355fb8cbca7` |
| tar | 0.4.46 | MIT OR Apache-2.0 | `3f6221d9a6003c78398e3b239969f352578258df48c8eb051caadae0015bc840` |
| tiny-keccak | 2.0.2 | CC0-1.0 | `2c9d3793400a45f954c52e73d068316d76b6f4e36977e3fcebb13a2721e80237` |
| typed-path | 0.13.0 | MIT OR Apache-2.0 | `9ce898823d8cd0f028662d2f349694b1af0a5cc9be83f1d213a00d3147445e1e` |
| unicode-segmentation | 1.13.3 | MIT OR Apache-2.0 | `c6f5d3c3b1bf09027a88a6bc961fc00497d651009560b5463668dc81b0fa87a8` |
| unicode-width | 0.2.3 | MIT OR Apache-2.0 | `ca718471876992059f251e33aafc334346ada08042b7661dd1fe313a9bced557` |
| wasip2 | 1.0.4+wasi-0.2.12 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | `b67efb37e106e55ce722a510d6b5f9c17f083e5fc79afc2badeb12cc313d9487` |
| webpki-roots | 1.0.11 | CDLA-Permissive-2.0 | `f5f280bbb2b287bc8e7de7e3852945a0ff50d1bbcb5ed42b6c7a568c546df171` |
| winapi | 0.3.9 | MIT/Apache-2.0 | `5c839a674fcd7a98952e593242ea400abe93992746761e38641405d28b00f419` |
| winapi-i686-pc-windows-gnu | 0.4.0 | MIT/Apache-2.0 | `ac3b87c63620426dd9b991e5ce0329eff545bccbbb34f3be09ff6fb6ab51b7b6` |
| winapi-x86_64-pc-windows-gnu | 0.4.0 | MIT/Apache-2.0 | `712e227841d057c1ee1cd2fb22fa7e5a5461ae8e48fa2ca79ec42cfc1931183f` |
| windows-core | 0.62.2 | MIT OR Apache-2.0 | `b8e83a14d34d0623b51dce9581199302a221863196a1dde71a7663a4c2be9deb` |
| windows-implement | 0.60.2 | MIT OR Apache-2.0 | `053e2e040ab57b9dc951b72c264860db7eb3b0200ba345b4e4c3b14f67855ddf` |
| windows-interface | 0.59.3 | MIT OR Apache-2.0 | `3f316c4a2570ba26bbec722032c4099d8c8bc095efccdc15688708623367e358` |
| windows-result | 0.4.1 | MIT OR Apache-2.0 | `7781fa89eaf60850ac3d2da7af8e5242a5ea78d1a11c49bf2910bb5a73853eb5` |
| windows-strings | 0.5.1 | MIT OR Apache-2.0 | `7837d08f69c77cf6b07689544538e017c1bfcf57e34b4c0ff58e6c2cd3b37091` |
| wit-bindgen | 0.57.1 | Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT | `1ebf944e87a7c253233ad6766e082e3cd714b5d03812acc24c318f549614536e` |
| xattr | 1.6.1 | MIT OR Apache-2.0 | `32e45ad4206f6d2479085147f02bc2ef834ac85886624a23575ae137c8aa8156` |
| zerocopy | 0.8.63 | BSD-2-Clause OR Apache-2.0 OR MIT | `e5fe1f8f1b06191a00962174c61aa5005e0bb391a6d80d07e24d115c01a92ed8` |
| zerocopy-derive | 0.8.63 | BSD-2-Clause OR Apache-2.0 OR MIT | `863ad3ac83293fb4d740aedbfdc9240dd8d1a50c1099acd76ce80ce7c7230c7f` |
| zip | 9.3.0 | MIT | `eaeb7f16d2605b49aef586996ded29e65642fab7259a3077e537351df6d80426` |
