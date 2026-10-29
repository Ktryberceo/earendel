# Third-party crates of earendel-documents

Added 2026-10-29 for reading attached documents in developer jobs (`host/crates/documents`).
Fetched once at build time from crates.io, pinned with `=` in `host/crates/documents/Cargo.toml`
and by checksum in `host/Cargo.lock`; nothing is downloaded at run time. Every license is
compatible with AGPL-3.0. License texts of the direct dependencies (in bold) are in
`scripts/licenses/` and are copied into the app (`Contents/Resources/licenses/`). `wasm-bindgen*`, `js-sys`
and `r-efi` are in the lock file for other targets and are not built on macOS.

| Crate | Version | License | sha256 (Cargo.lock) |
|---|---|---|---|
| adler2 | 2.0.1 | 0BSD OR MIT OR Apache-2.0 | `320119579fcad9c21884f5c4861d16174d0e06250625266f50fe6898340abefa` |
| adobe-cmap-parser | 0.4.1 | MIT | `ae8abfa9a4688de8fc9f42b3f013b6fffec18ed8a554f5f113577e0b9b3212a3` |
| aes | 0.8.4 | MIT OR Apache-2.0 | `b169f7a6d4742236a0a00c541b845991d0ac43e546831af1249753ab4c3aa3a0` |
| atoi_simd | 0.18.1 | MIT OR Apache-2.0 | `f3cdb3708a128e559a30fb830e8a77a5022ee6902806925c216658652b452a44` |
| block-padding | 0.3.3 | MIT OR Apache-2.0 | `a8894febbff9f758034a5b8e12d87918f56dfc64a8e1fe757d65e29041538d93` |
| bumpalo | 3.20.3 | MIT OR Apache-2.0 | `72f5acc6cb2ba439de613abc23857ec3d78374d8ed5ac84e9d11336e87da8649` |
| byteorder | 1.5.0 | Unlicense OR MIT | `1fd0f2584146f6f2ef48085050886acf353beff7305ebd1ae69500e27c67f64b` |
| **calamine** | 0.36.1 | MIT | `5fa68281b1a76b54a62156474adb06bb380a67e07dd60656e3217152b42183f3` |
| cbc | 0.1.2 | MIT OR Apache-2.0 | `26b52a9543ae338f279b96b0b9fed9c8093744685043739079ce85cd58f289a6` |
| cff-parser | 0.2.0 | MIT OR Apache-2.0 | `c5810ca1a2b5870df2aab1c03e11c40c361ba51d6e3e361e56310f1cb3b4e087` |
| chacha20 | 0.10.2 | MIT OR Apache-2.0 | `65c35e4b699c7e15ccbe7ee35c005e4fc0a278d22238a2857e6ce2dadeda1b06` |
| cipher | 0.4.4 | MIT OR Apache-2.0 | `773f3b9af64447d2ce9850330c473515014aa235e6a783b02db81ff39e4a3dad` |
| codepage | 0.1.3 | Apache-2.0 OR MIT | `bdff162541cd8b79de82e2edcc7eff3a8c2a6dc3d75152636028f96d93de3b26` |
| core_detect | 1.0.0 | MIT/Apache-2.0 | `7f8f80099a98041a3d1622845c271458a2d73e688351bf3cb999266764b81d48` |
| cpufeatures | 0.3.1 | MIT OR Apache-2.0 | `5ca28b0ae3115b884660db4118d803791fd6756b6e88f39c0f3f7859060d7566` |
| crc32fast | 1.5.3 | MIT OR Apache-2.0 | `0ba106e844045ddc02c20768ac4b0b7cb45f2cc2ecbd833ac9f5dacb183c2055` |
| debug_unsafe | 0.1.4 | MIT OR Apache-2.0 | `7eed2c4702fa172d1ce21078faa7c5203e69f5394d48cc436d25928394a867a2` |
| ecb | 0.1.2 | MIT | `1a8bfa975b1aec2145850fcaa1c6fe269a16578c44705a532ae3edc92b8881c7` |
| encoding_rs | 0.8.42 | (Apache-2.0 OR MIT) AND BSD-3-Clause | `8e985e0451871ad22fb8d2b6b076e2028a502a0d3950998c2c5c0a4f9b5d9679` |
| euclid | 0.20.14 | MIT / Apache-2.0 | `2bb7ef65b3777a325d1eeefefab5b6d4959da54747e33bd6258e789640f307ad` |
| fast-float2 | 0.2.4 | MIT OR Apache-2.0 | `c6e8948ce679d00a02a94739ea185595dca7118ed04feb991127e443bd3d761f` |
| **flate2** | 1.1.10 | MIT OR Apache-2.0 | `6e634e2e0ebac1ee034020da1ca582e17ffe4e0f5e985823721e168928136dcb` |
| getrandom | 0.4.3 | MIT OR Apache-2.0 | `300e883d756b2e4ec94e02791f39b04b522276138852cfc41d9fb7e904106099` |
| inout | 0.1.4 | MIT OR Apache-2.0 | `879f10e63c20629ecabbb64a8010319738c66a5cd0c29b02d63d272b03751d01` |
| js-sys | 0.3.106 | MIT OR Apache-2.0 | `7883d941dae510fb2d978fc3fe018c71c9e2892fd38854de3e8b92c2e5ad9cc5` |
| log | 0.4.34 | MIT OR Apache-2.0 | `f9f8bd3e56ce4dfc153cf470fffbfa98c7620958b312ca5c3a4b8d5181fd13c6` |
| **lopdf** | 0.42.0 | MIT | `25aab26d99567469098e64a02f42679f8965c6401263eefa31d8f2dcc37a221c` |
| md-5 | 0.10.6 | MIT OR Apache-2.0 | `d89e7ee0cfbedfc4da3340218492196241d89eefb6dab27de5df917a6d2e78cf` |
| miniz_oxide | 0.9.1 | MIT OR Zlib OR Apache-2.0 | `b63fbc4a50860e98e7b2aa7804ded1db5cbc3aff9193adaff57a6931bf7c4b4c` |
| multiversion_no_op | 1.0.0 | Apache-2.0 OR MIT | `743fb55ba31b18fb1ecef6bdc9aa2743314978ac084044301a7eee33fb99a20d` |
| nom | 8.0.0 | MIT | `df9761775871bdef83bee530e60050f7e54b1105350d6884eb0fb4f46c2f9405` |
| **pdf-extract** | 0.12.1 | MIT | `e5c4820f5811e424ce037d08493ac87752ecc54339e0f1e40c3d17da93278861` |
| pom | 1.1.0 | MIT | `60f6ce597ecdcc9a098e7fddacb1065093a3d66446fa16c675e7e71d1b5c28e6` |
| postscript | 0.14.1 | Apache-2.0/MIT | `78451badbdaebaf17f053fd9152b3ffb33b516104eacb45e7864aaa9c712f306` |
| **quick-xml** | 0.41.0 | MIT | `e660451e55124f798a69a5af3f49ccfbefbd41910eefd25caf2393e1f3473ec1` |
| r-efi | 6.0.0 | MIT OR Apache-2.0 OR LGPL-2.1-or-later | `f8dcc9c7d52a811697d2151c701e0d08956f92b0e24136cf4cf27b57a6a0d9bf` |
| rand | 0.10.3 | MIT OR Apache-2.0 | `65c9fb96cbc91e3478eaae79a69fcd3f1ae4ad052e471fe6732fff548984b4af` |
| rand_core | 0.10.1 | MIT OR Apache-2.0 | `63b8176103e19a2643978565ca18b50549f6101881c443590420e4dc998a3c69` |
| rangemap | 1.8.0 | MIT/Apache-2.0 | `a611d15b50743feb4c76b7d03edcb0e64f399c26961e4efe6975bc398be6aa3d` |
| rustversion | 1.0.23 | MIT OR Apache-2.0 | `cf54715a573b99ac80df0bc206da022bcd442c974952c7b9720069370852e21f` |
| scopeguard | 1.2.0 | MIT OR Apache-2.0 | `94143f37725109f92c262ed2cf5e59bce7498c01bcc1502d7b9afe439a4e9f49` |
| simd-adler32 | 0.3.10 | MIT | `3a219298ac11a56ea9a6d2120044824d6f01aeb034955e7af7bc16858527deea` |
| simdutf8 | 0.1.5 | MIT OR Apache-2.0 | `e3a9fe34e3e7a50316060351f37187a3f546bce95496156754b601a5fa71b76e` |
| stringprep | 0.1.5 | MIT/Apache-2.0 | `7b4df3d392d81bd458a8a621b8bffbd2302a12ffe288a9d931670948749463b1` |
| thiserror | 2.0.21 | MIT OR Apache-2.0 | `09e52cb86a36cede5cb101bf8908837b3e4c6e5e59fe7fd85c23fb56200d189e` |
| thiserror-impl | 2.0.21 | MIT OR Apache-2.0 | `fe5197923287db20a58125f0bc85c062f7f2c892de97b18c356f9efb14b28524` |
| ttf-parser | 0.25.1 | MIT OR Apache-2.0 | `d2df906b07856748fa3f6e0ad0cbaa047052d4a7dd609e231c4f72cee8c36f31` |
| type1-encoding-parser | 0.1.1 | MIT | `fa10c302f5a53b7ad27fd42a3996e23d096ba39b5b8dd6d9e683a05b01bee749` |
| typed-path | 0.12.4 | MIT OR Apache-2.0 | `54ec2755506471f54baf5e4bb5499d8e510cc1caf271270e778a736bd2d7336c` |
| unicode-bidi | 0.3.18 | MIT OR Apache-2.0 | `5c1cb5db39152898a79168971543b1cb5020dff7fe43c8dc468b0885f5e29df5` |
| unicode-properties | 0.1.4 | MIT/Apache-2.0 | `7df058c713841ad818f1dc5d3fd88063241cc61f49f5fbea4b951e8cf5a8d71d` |
| wasm-bindgen | 0.2.129 | MIT OR Apache-2.0 | `9bb54f33acc68fd454578d9820b0bde1a1a3d17aa17bb7b6595806d02886d409` |
| wasm-bindgen-macro | 0.2.129 | MIT OR Apache-2.0 | `2e29d0c35b16e224a7eeb5cd2d25e3e1968fbd65604117b44d3b789d00ee8535` |
| wasm-bindgen-macro-support | 0.2.129 | MIT OR Apache-2.0 | `6f501a8bc3719dba86ef8ae4728879c08001bea749eb1333ac5b91e040e2a6b7` |
| wasm-bindgen-shared | 0.2.129 | MIT OR Apache-2.0 | `23f0c9c52aa7cd7d77769a4cfe2a9adb1b331f489a41d912ce14513d5ab995c6` |
| weezl | 0.1.12 | MIT OR Apache-2.0 | `a28ac98ddc8b9274cb41bb4d9d4d5c425b6020c50c46f25559911905610b4a88` |
| **zip** | 8.6.0 | MIT | `2d04a6b5381502aa6087c94c669499eb1602eb9c5e8198e534de571f7154809b` |
| zlib-rs | 0.6.8 | Zlib | `b268e58e7c693d7c271f93ffc4ba3b380412554231c85bf61ca7af91042a4112` |
| zopfli | 0.8.4 | Apache-2.0 | `aaf7fc5d30c28483d93805c4a5e12b05bbb52407fa67c5f8bd552374cd01fb11` |
