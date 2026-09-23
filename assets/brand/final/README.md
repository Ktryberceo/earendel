# Earendel — final identity

**Canonical design deliverable: `final-1`, 2026-09-23.**

This is the final product identity delivered following the owner's request to close the design. It supersedes the earlier pre-beta artwork as the design source. It does not change the application's release stage or automatically replace runtime assets.

![Earendel, final identity](earendel-final-preview-1600.png)

## Design

The asymmetric circular wave remains the identifying shape. Its high crest sits toward the left, followed by a longer, low sweep toward the right. Two solid shapes define a transparent channel. The outer contour is circular, with refined inner curves.

The lowercase wordmark is drawn as vector paths. The open `e`, gently angled `r` terminal, single-storey `a`, restrained ascenders and explicit letter positions are part of the master. There is no external font dependency. In the horizontal logo, the symbol is approximately 1.31 times the full lettering height; this ratio is fixed across every color version.

The previous concepts and `assets/brand/pre-beta/` remain historical references. Formray's company identity is separate from Earendel's product identity.

## Palette

| Color | Hex | Role |
| --- | --- | --- |
| Night | `#081321` | Primary background; all artwork on light surfaces |
| Ice | `#C7E6F3` | Symbol on dark surfaces |
| Paper | `#F2F5F7` | Lettering on dark surfaces; light background |

Black and white are the one-color alternatives. Cobalt, violet and copper from the explorations are not part of this final palette. Use flat fills; the final artwork has no texture, gradient or glow.

## Files

All logo and symbol SVGs and PNGs have transparent backgrounds. Their negative spaces are transparent too. Presentation sheets and the app-icon tile have opaque backgrounds.

| Application | SVG master | PNG |
| --- | --- | --- |
| Logo on dark background — ice symbol, paper lettering | [Night](earendel-logo-night.svg) | [2760 px](earendel-logo-night-2760.png) |
| Logo on light background — night artwork | [Light](earendel-logo-light.svg) | [2760 px](earendel-logo-light-2760.png) |
| Logo, black | [Black](earendel-logo-black.svg) | [2760 px](earendel-logo-black-2760.png) |
| Logo, white | [White](earendel-logo-white.svg) | [2760 px](earendel-logo-white-2760.png) |
| Symbol on dark background — ice | [Night](earendel-symbol-night.svg) | [1024 px](earendel-symbol-night-1024.png) |
| Symbol on light background — night | [Light](earendel-symbol-light.svg) | [1024 px](earendel-symbol-light-1024.png) |
| Symbol, black | [Black](earendel-symbol-black.svg) | [1024 px](earendel-symbol-black-1024.png) |
| Symbol, white | [White](earendel-symbol-white.svg) | [1024 px](earendel-symbol-white-1024.png) |
| App-icon artwork — ice on night | [SVG](earendel-app-icon.svg) | [1024 px](earendel-app-icon-1024.png) |

Each symbol also has 256 px and 512 px PNG exports in this directory. The app tile is square artwork with inset; let the target platform apply its icon mask. It is not an `.icns` bundle.

[Download the complete kit](earendel-final-1.zip). The archive contains the assets, this document, palette metadata and builder source.

## Usage and minimum size

- Use the night version on Night; use the light version on Paper. Preserve symbol/wordmark colors as a pair.
- For arbitrary backgrounds, choose the black or white one-color version with clear contrast.
- Preserve geometry, horizontal orientation, kerning and aspect ratio. Do not recolor the channel, add a stroke, squeeze the wordmark or enlarge the symbol independently.
- Keep external clear space of at least one quarter of the symbol's visible diameter. The transparent padding is not always sufficient on its own; add layout margin.
- Recommended minimum visible symbol diameter: 24 px. The [size proof](earendel-size-proof-900.png) includes 16, 24, 32, 48 and 96 px; 16 px is a constrained favicon use, not the preferred branding size.
- Prefer the symbol alone when a horizontal logo would be too small. Recommended minimum total artwork width for the horizontal logo: 240 px.

## Rebuild and validation

From the repository root:

```sh
python3 scripts/build-brand-final.py
```

Requires Python 3 and `rsvg-convert` (Homebrew package `librsvg`). The [builder](../../../scripts/build-brand-final.py) is the geometry and export source. Do not edit individual generated files independently. The source included in the ZIP is a copy of this repository builder.

Validation performed: SVG XML parsing, no embedded raster/live text/external dependencies in masters, identical geometry across the four palettes, successful rendering, PNG dimensions/alpha channels, ZIP integrity, and visual inspection of the light/dark and small-size proofs. No claim of device-level icon acceptance or trademark clearance is made.

## Application handoff

`packaging/brand/` was integrated separately from the earlier pre-beta masters. This delivery does not replace those files or restart the running application. To adopt `final-1`, regenerate the runtime icons and splash assets from these masters, verify the actual UI in light and dark themes, and update its integration record.

The existing `packaging/brand/chat.css` inverts black icons for dark mode. Keep that strategy only with the one-color black/white masters. Do not invert the Ice/Night color assets: select the correct themed asset instead.
