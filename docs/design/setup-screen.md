# First-start screen: integration contract (EAR-131-UX01)

The design was approved by the founder on 2026-10-16. The approved snapshot is `EAR-131-UX01-approved-v1.html`,
sha256 `30d145431f3c5d37713e6be3a7ea2e1efea72a46f4c007f6b53f700ced5f3ead`, in
`~/.codex/earendel-design/ear-131-ux01/` (read only; checked 2026-10-30). This page records how 0.3.1
implements it natively. It does not reopen the design.

## Approved decisions, as implemented

| Decision | Where |
|---|---|
| Nebulosa by default, copper/petrol colours | `SetupSky.load` returns `.nebulosa` without a saved value (an unknown value, such as `orbite`, also gives Nebulosa); the shader's variant 0 keeps the prototype's colours |
| Switch `Sfondo: Nebulosa / Polvere stellare` at the bottom, beside the motion controls | `SetupView`: segmented control, `Pausa sfondo` button, `Movimento ridotto` box, then `Diagnostica locale · nessun invio automatico` and the motion status line |
| Crossfade about 0.9 s, choice remembered | `BackdropMotion.fadeDuration` (0.9 s ease-in-out); `UserDefaults` key `EarendelSetupSky` |
| Pause and reduced motion give a static sky and an immediate switch | `BackdropMotion`: pause, the system setting (`accessibilityDisplayShouldReduceMotion`, followed live) or the box stop the animation. Reduced motion makes the fade 0 s and slightly desaturates, like the prototype's `saturate(.85)` |
| Earendel identity, five steps, hierarchy, readability | Symbol, wordmark, tagline. Steps: Questo Mac, Motore AI, Modelli, La tua chat, Ricerca web (the prototype's "Servizi locali" was Docker, which 0.3.1 no longer needs; web search replaces it). Then eyebrow, headline, amount, meter, time, hint, Riprova, Dettagli tecnici. The prototype's left shade, film grain and 5 pt meter are kept |
| The background is decorative | `SetupBackdrop` has no reference to `SetupState`. The switch, pause and reduced motion call only the backdrop. `SetupViewCheck` asserts that every visible progress or error field is unchanged after toggling all of them |
| Percentages only from measured bytes | `DownloadProgress.percent` = `done_bytes / total_bytes` from the engine. Speed and time remaining are measured from successive byte counts, because the engine sends neither. Without bytes (verifying, loading) there is no bar |

Orbite is not an option. Its shader branch is not ported.

## Native technology: Metal through MetalKit, shader compiled at runtime

- The look is the prototype's fragment shader, which uses fbm noise, warp and stars. Metal reproduces it line by line,
  with two changes: GLSL `pow(x, 2.)` on a signed `x` became `x * x`, and `gl_FragCoord` is flipped. No other native
  path renders the same image: Core Animation gradients cannot, and a WKWebView with WebGL would bring a web stack
  into the setup window.
- The shader is compiled from source with `MTLDevice.makeLibrary(source:)`. The build needs no Metal toolchain step (Xcode's
  offline `metal` compiler is not installed on the development Mac), only `-framework Metal -framework MetalKit`.
- The prototype's own limits are kept: 24 frames a second, an internal drawable of at most 1000 × 760 scaled by the layer,
  and a time step capped at 0.1 s.
- Lifecycle: the `MTKView` is paused, and draws nothing, while the window is occluded or miniaturised, while pause or
  reduced motion is on, and after a crossfade ends with the sky not running. A crossfade runs even when the sky is
  paused (with time frozen), as in the prototype.
- Fallback: without a Metal device, or if the shader fails to compile, the sky is the prototype's static radial gradient,
  and the screen says `Sfondo statico di riserva`. Pause is then disabled.
- Rollback: `SetupBackdrop(rendering: false)` keeps only the static composition. Reverting the three Setup files brings back
  the previous screen. The window's API (`receive`, `apply`, `fail`, `reset`, `onRetry`) is unchanged.

## Window without a visible title bar

The grey title bar broke the design, so the window hides it (`WindowChrome.apply`: `.fullSizeContentView`,
`titlebarAppearsTransparent`, `titleVisibility = .hidden`; the title stays set for the Window menu and VoiceOver).
The sky fills the whole window. Text and controls are anchored to `safeAreaLayoutGuide`, so they start below the bar
and never overlap the traffic lights. A `TitlebarDragArea` strip over the bar moves the window, and a double click
follows the system setting (zoom or minimise). The work window uses the same chrome: the sidebar and the right column
run to the top with their controls below the bar, and the chat page and the file preview start below it
(`layoutWorkspace` in `WorkspaceViews.swift`). `WindowChromeCheck.swift` checks both windows.

## Column layout

The column (identity, steps beside the download, bottom bar) sits in a transparent scroll view below the title bar. Vertical
stacks use `.fill`, so spacing is exact rather than a minimum; the steps keep 29 pt between rows and never spread out. The
column's width preference is below the window's own size priority (490 < 500), so it never resizes the window. A window
shorter than the column scrolls; nothing is squeezed. `SetupLayoutCheck.swift` lays the screen out at 760 × 650,
1100 × 760 and 1728 × 1117, and with a long error and the details open. It fails on any overlap between logo, wordmark,
tagline, the five steps, the download and the bottom bar, on ambiguous layout, and on spacing that differs from the
snapshot. `SetupLayoutCheck <dir>` writes a PNG of each case.

## Download data

The data comes from the stdout of `earendel-setup prepare-models` (embedded engine, commit 076f2a52), as `EARENDEL_MODEL {json}`
lines forwarded by setup-runner. The fields are `phase`, `message`, `detail`, `percent`, and on downloading lines with bytes
also `model`, `label`, `done_bytes` and `total_bytes`. An `error` line's `detail` is shown as the error, with Riprova; the
process then exits 1. Older Python lines (`percent` plus "x / y GB") are still read.

## Web search step

`mac-setup.sh` calls the host's `/earendel/web/search?q=` with an empty query, so nothing is sent to the network. The step is
done on a 400 answer, and a warning on 503 (switched off) or on no answer. A warning does not stop setup; the chat still
opens. With the Python host the step is skipped.

## Acceptance

Checked without app or GPU (`tests/test_setup_screen.py`):
- default and persistence;
- pause;
- reduced motion;
- keyboard loop and VoiceOver labels (steps as a named list, meter value, switch named Sfondo, sky not read aloud);
- the switch leaves progress and errors unchanged;
- Riprova;
- the shader compiles with the system compiler.

Still open, tonight's live test in the app:
- fidelity of both animations compared with the snapshot;
- contrast on the real screen;
- window resize;
- errors and Riprova with a real download;
- CPU, GPU, memory and energy during a real download, measured with Activity Monitor or `powermetrics` while one model
  downloads, then compared with the sky paused. Until then there is no claim about cost.
