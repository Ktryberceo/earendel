# Terminal font

JetBrains Mono Nerd Font Mono (Regular and Bold), the project panel's terminal font, so prompts
drawn with Powerline and Nerd Font glyphs show their symbols instead of "?" (final25 live test).

- Source: https://github.com/ryanoasis/nerd-fonts/releases/download/v3.4.0/JetBrainsMono.tar.xz
- Archive SHA-256: ef552a3e638f25125c6ad4c51176a6adcdce295ab1d2ffacf0db060caf8c1582
- JetBrainsMonoNerdFontMono-Regular.ttf SHA-256: f01031f40e48dc29e1112e6b0b0450a2c6cd097f3f35cfff05c55cb311f8034c
- JetBrainsMonoNerdFontMono-Bold.ttf SHA-256: 5bdd4a873f3cd32f882d2c55545089123926e27707d5880fc9eaf84eb01b6686
- Family: "JetBrainsMono Nerd Font Mono" (PostScript JetBrainsMonoNFM-Regular, -Bold)
- License: SIL Open Font License 1.1 (OFL.txt, from the archive), compatible with AGPL-3.0.

The app registers both for its own process only (CTFontManagerRegisterFontsForURL, scope
.process); nothing is installed on the Mac. Copied into the bundle by scripts/build-mac-app.sh.
