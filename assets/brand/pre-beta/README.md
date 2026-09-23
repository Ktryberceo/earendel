# Earendel pre-beta identity

**Historical revision: the initial pre-beta asymmetric wave.** The [final identity](../final/README.md), revision `final-1`, is now the canonical design deliverable. Preserve these files as the record of the first app integration; do not use them for new branding work.
Selected on 2026-09-23. Asset revision: `pre-beta-1`. This designation does not change the application version.

![Earendel pre-beta logo on light and dark backgrounds](earendel-pre-beta-preview.png)

## Approved direction and source

The approved direction is **Asymmetric**, the first variation derived from the fluid circular mark. The circle is divided by an asymmetric wave: a crest toward the left and a longer, lower curve toward the right. The wordmark is lowercase `earendel`.

The [approved concept](reference/approved-asymmetric-concept.png) is preserved unchanged as the visual reference. Use its large logo as the reference; its generated miniature icon is inconsistent with the large symbol and is not an approved asset.

The deliverable SVGs are a native Bezier reconstruction of that concept, with geometric lettering drawn as paths. They are not a pixel-exact trace of the generated image. They contain no embedded bitmap, live text, external fonts, or external resources. The black and white exports share exactly the same geometry. The wave and counters are transparent, not painted white.

Earlier explorations in `output/brand/` are historical concepts. They are not alternative pre-beta logos. The symmetric fluid concept remains the parent reference; the asymmetric variant is the selected pre-beta direction.

## Assets

| Use | Black on light backgrounds | White on dark backgrounds |
| --- | --- | --- |
| Horizontal logo, vector | [SVG](earendel-logo-black.svg) | [SVG](earendel-logo-white.svg) |
| Horizontal logo, transparent PNG, 2048 px wide | [PNG](earendel-logo-black-2048.png) | [PNG](earendel-logo-white-2048.png) |
| Symbol, vector | [SVG](earendel-symbol-black.svg) | [SVG](earendel-symbol-white.svg) |
| Symbol, transparent PNG, 1024 × 1024 | [PNG](earendel-symbol-black-1024.png) | [PNG](earendel-symbol-white-1024.png) |
| Symbol, transparent PNG, 512 × 512 | [PNG](earendel-symbol-black-512.png) | [PNG](earendel-symbol-white-512.png) |
| Symbol, transparent PNG, 256 × 256 | [PNG](earendel-symbol-black-256.png) | [PNG](earendel-symbol-white-256.png) |

The [light/dark preview](earendel-pre-beta-preview.png) is a presentation sheet with opaque backgrounds, not a transparent logo asset.

## Usage

- Prefer SVG for scalable interfaces and documents; use PNG when vector support is unavailable.
- Use black `#000000` on a light background and white `#FFFFFF` on a dark background. The preview uses warm white `#FAFAF7` and near-black `#111111`; these are background examples, not additional logo colors.
- Preserve the horizontal orientation, asymmetric wave and original aspect ratio. Do not rotate, stretch, add stars, add a slit, fill the wave or apply gradients and shadows.
- Leave at least one eighth of the symbol diameter clear around the visible artwork. Add layout spacing outside the asset when its built-in padding is insufficient.
- Use the symbol alone where the full wordmark would be cramped. Evaluate the actual target display size before release; no device-level icon acceptance is claimed here.
- The identity is designated for pre-beta. A beta identity change must be explicit; keep this revision as historical reference.

## Rebuild

From the repository root, with Python 3 and `rsvg-convert` available:

```sh
python3 scripts/build-brand.py
```

On macOS, `rsvg-convert` is provided by Homebrew's `librsvg` package. The [builder](../../../scripts/build-brand.py) is the editable geometry source and regenerates the four masters, transparent PNGs and preview. Do not edit generated exports independently. It does not alter the approved concept image.

## Integration

The chat shows this mark. The files in `packaging/brand/` are renders of these masters, not a separate drawing.

| Surface | File | Master |
| --- | --- | --- |
| Light loading screen | `packaging/brand/splash.png` | black symbol |
| Dark loading screen | `packaging/brand/splash-dark.png` | white symbol |
| Sidebar icon, model icon, browser icon | `packaging/brand/favicon.png` and `favicon.svg` | black symbol |
| Dark theme | the same black icon, inverted by `packaging/brand/chat.css` | reads as the white symbol |
| Install icon, on the dark manifest background `#343541` | `packaging/brand/logo.png` | white symbol |

The name beside the icon is `earendel`. Formray's company mark is not used here. Keep Formray attribution where it identifies the company.

## Provenance and verification

- Concept exploration: built-in image generation; selected by the project owner in this design session.
- Production assets: native SVG geometry and deterministic PNG rendering using `rsvg-convert`.
- Checked: SVG parsing, absence of external/font/raster dependencies, matching black/white geometry, successful PNG rendering and visual inspection of the light/dark proof.
- A preliminary web comparison found related circle/wave identities. No trademark-register clearance was performed; this document records the project's design choice, not exclusivity or registration status.
