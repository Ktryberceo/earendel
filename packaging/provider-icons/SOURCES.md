# Provider icons: sources

Founder decision 2026-11-25: the providers' icons use their official logos, taken from the providers'
own brand or press pages, unmodified. Each tile here (`*.svg`, 64×64) places the official path data
verbatim on a coloured tile, only translated and scaled (a `<g transform>`), with Earendel's small cloud
badge in the corner, clear of the logo. The same paths are drawn by the native app
(`ProviderIcon.logo`, `packaging/ProvidersPage.swift`); `tests/test_settings_window.py` checks the two
agree. `scripts/make-provider-icons.sh` turns the tiles into the PNGs the host serves
(`host/crates/host/assets/provider-icons/`).

Downloaded 2026-11-25.

| Tile | Logo | Page | Download | File in the download | SHA-256 of the file |
|---|---|---|---|---|---|
| `openai.svg` (also ChatGPT) | OpenAI Blossom, white, on black | https://openai.com/brand/ | https://cdn.openai.com/brand/openai-logos.zip (SHA-256 `c54e85ab5884228f89f0230dd8effa8d588cad78166fe954135f4afa553222db`) | `OpenAI-logos/SVGs/OAI_OpenAI-Blossom_White.svg` | `01d158767c4eec0e47bd617e67759c33da0accd1438be1a8d29dfdb99ce87285` |
| `anthropic.svg` | Anthropic symbol, Ivory `#FAF9F5`, on Slate `#141413` | https://www.anthropic.com/press-kit (redirects to the zip) | https://assets.claude.com/ae59ca4ca194dac9c9dc3bc78c5829468cb0e8af.zip (SHA-256 `c68ac92df86c825f95177e24016fcc9a8863a3fd4ca344fe6f0700b2c1e07151`) | `Anthropic media resources/Anthropic logos/Anthropic logos/2 Anthropic symbol/SVG/Anthropic symbol - Ivory.svg` | `38fc06d8e9390654cc4e96aa53691e2e78d929667c0034805b6d1b3891ba22dd` |

## Still monograms

- `xai.svg`: a lowercase «x». xAI's brand page (https://x.ai/legal/brand-guidelines) links its logos
  only as https://data.x.ai/logos/SpaceXAI_Grok_Assets.zip, which answers 403 to anything but a
  browser that passed its bot check; no official file could be taken, so the monogram stays until
  someone downloads the zip by hand and records it here. Its page also asks for review of uses of its
  marks (Usage Terms).
- `arc.svg` (Questo Mac, Earendel's star) and `custom.svg` (Endpoint compatibile) are Earendel's own.
