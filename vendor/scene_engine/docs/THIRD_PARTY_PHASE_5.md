# Third-Party — Phase 5 (FFmpeg development toolchain)

> Engineering documentation, **not legal clearance**. Commercial
> redistribution/compliance review is deferred to the licensing track.

## FFmpeg / FFprobe (development authority only)

| field | value |
|---|---|
| provider | GyanD / codexffmpeg builds (gyan.dev) |
| version | FFmpeg **7.1.1** `essentials_build` |
| platform | Windows x64 |
| ffmpeg.exe SHA-256 | `b90225987bdd042cca09a1efb5e34e9848f2d1dbf5fbcd388753a44145522997` |
| ffprobe.exe SHA-256 | `05e8fa639450f8191635192871ae37a3ec3e4638fa12f3b7d49c6522ba16a8ed` |
| archive SHA-256 | `04861D3339C5EBE38B56C19A15CF2C0CC97F5DE4FA8910E4D47E5E6404E4A2D4` |
| license class | **GPLv3-family** (`--enable-gpl --enable-version3`, libx264/libx265/libass; no `--enable-nonfree`) |
| dev location | `AnimatedSlidesMaker/_internal/bin/` (same audited family as the ASM media-tool boundary) |

## Boundary

- Used ONLY as a **subprocess** (`spawn`, argv array, `shell: false`).
  No in-process bindings, no DLL loading, no npm wrapper packages.
- **Not bundled** in this repository or its `dist/`; no binaries
  committed; no runtime downloads.
- Tool path is explicit (flag/env); authoritative mode pins SHA-256.
- GPL classification means the *binary* may not ship inside a
  proprietary distribution without a licensing decision — final
  packaging strategy (user-supplied FFmpeg vs. licensed build vs.
  alternative encoder) is deferred to the release-readiness track.
