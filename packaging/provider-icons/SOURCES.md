# Provider icons: sources

Founder decision 2026-11-25: the providers' icons use their official logos, taken from the providers'
own brand or press pages, unmodified, in the colours the provider shows them in. Each tile here
(`*.svg`, 64×64, corner radius 15) places the official path data verbatim on a tile of the brand's
colour, only translated and scaled (a `<g transform>`): `scripts/provider_logo_layout.py` centres the
mark's bounding box on the tile with its longer side 40 units, so every logo has 12 units of padding on
its longer side. No badge: the Fornitori section and the selector's «Nel cloud» group already say these
are cloud providers. The same paths are drawn by the native app (`ProviderIcon.logo`,
`packaging/ProvidersPage.swift`); `tests/test_settings_window.py` checks the two agree and are centred.
`scripts/make-provider-icons.sh` turns the tiles into the PNGs the host serves
(`host/crates/host/assets/provider-icons/`).

Downloaded 2026-11-25.

| Tile | Logo | Tile colour | Mark colour | Page | Download | File in the download | SHA-256 of the file |
|---|---|---|---|---|---|---|---|
| `openai.svg` (also ChatGPT) | OpenAI Blossom | Black `#000000` | White `#FFFFFF` (the brand page's white Blossom, for dark backgrounds) | https://openai.com/brand/ | https://cdn.openai.com/brand/openai-logos.zip (SHA-256 `c54e85ab5884228f89f0230dd8effa8d588cad78166fe954135f4afa553222db`) | `OpenAI-logos/SVGs/OAI_OpenAI-Blossom_White.svg` | `01d158767c4eec0e47bd617e67759c33da0accd1438be1a8d29dfdb99ce87285` |
| `anthropic.svg` | Anthropic symbol | Slate `#141413` | Ivory `#FAF9F5` (the press kit has the symbol only in Ivory and Slate) | https://www.anthropic.com/press-kit (redirects to the zip) | https://assets.claude.com/ae59ca4ca194dac9c9dc3bc78c5829468cb0e8af.zip (SHA-256 `c68ac92df86c825f95177e24016fcc9a8863a3fd4ca344fe6f0700b2c1e07151`, checked again 2026-11-25) | `Anthropic media resources/Anthropic logos/Anthropic logos/2 Anthropic symbol/SVG/Anthropic symbol - Ivory.svg` | `38fc06d8e9390654cc4e96aa53691e2e78d929667c0034805b6d1b3891ba22dd` |
| `xai.svg` | xAI symbol (the company now signs as «SpaceXSI») | Black `#000000` | White `#FFFFFF` (the site's own mark is `currentColor`, white on its black page; the brand page's cookie banner serves `spacexai_-_symbol_-_white_-_transparent.png`) | https://x.ai/legal/brand-guidelines | The logo zip (https://data.x.ai/logos/SpaceXAI_Grok_Assets.zip) still answers 403 to anything but a browser past its bot check, so the path was read from the same page: the inline `<svg viewBox="40 0 2176 831">` of its header link to https://x.ai/ | the path's `d` attribute | `d9fe37892e7a46c653510a8b0ce074cb9e2a93e9158260366d07a01f19f23e75` (SHA-256 of the `d` string) |

Optical correction: xAI's mark ends in a hairline tip that fades at icon sizes, so with its bounding box
centred it looked 1.5–2.5 px left of centre (measured on the 56 px native tile and the 64 px PNG); it
moves 2 units right. xAI's Usage Terms ask for review of uses of its marks.

`arc.svg` (Questo Mac, Earendel's star) and `custom.svg` (Endpoint compatibile, centred) are
Earendel's own.
