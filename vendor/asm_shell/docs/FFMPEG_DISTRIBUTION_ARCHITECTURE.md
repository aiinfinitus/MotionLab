# FFmpeg Distribution Architecture

## Status

**DECIDED — ENGINEERING ARCHITECTURE**

**LEGAL REVIEW REQUIRED BEFORE FINAL COMMERCIAL RELEASE**

This document records an engineering architecture decision.
It is not a legal opinion and not commercial-release approval.

## Date

2026-09-26

## Context

Release-readiness audit R3C-3A performed a read-only forensic
audit of the FFmpeg architecture and licensing boundary on
`main` @ `85b866658dcf289fb9e556b61791ef8cd6d7d8df`.

Essential findings:

- Current ffmpeg resolves to the executable bundled inside the
  `imageio-ffmpeg` 0.6.0 wheel: a gyan.dev FFmpeg 7.1
  "essentials" build.
- That binary was built with `--enable-gpl` and
  `--enable-version3`, with `libx264`, `libx265`, `libass` and
  `libmp3lame` enabled, and without `--enable-nonfree`.
  Effective license class of the executable: GPLv3-family.
- ffmpeg SHA256:
  `2ce797a0f88d7f067180338fb227f7b1928ea727bd9a4d7a1d022f7c52af71a3`
- `imageio-ffmpeg` ships no `ffprobe` binary; ffprobe currently
  resolves from system PATH (Chocolatey gyan 7.1.1), a
  different provenance and version than the bundled ffmpeg.
- ffmpeg and ffprobe are therefore not a deterministic matched
  pair today.
- The `imageio-ffmpeg` Python wrapper is BSD-2-Clause, but the
  bundled FFmpeg executable it carries is GPL. The wrapper
  license does not change the binary's license.
- Zero in-process FFmpeg bindings: no PyAV, no ctypes/cffi/DLL
  loading of `libav*`. Communication is exclusively subprocess
  argv + media files + stdin/stdout/stderr.
- `libx264` is the default and only H.264 encoder used on all
  render paths (`video_codec` default, scene renderer,
  transitions, normalizer, local pipeline). FFmpeg has no
  native H.264 encoder.

## Current Runtime Boundary

```
AnimatedSlidesMaker process
        |
        | subprocess argv
        | media files (MP4/WAV/MP3/...)
        | stdin/stdout/stderr where applicable
        v
ffmpeg.exe / ffprobe.exe processes
```

Enforced properties:

- no in-process libav usage;
- no PyAV;
- no ctypes/cffi binding to `libav*` libraries;
- no shared address space;
- no static linking of FFmpeg into the ASM executable;
- no dynamic linking of ASM against
  libavcodec/libavformat/libavfilter/libswscale/libswresample.

All FFmpeg invocations go through `FFmpegRunner.run()` /
`run_ffmpeg()` (argv[0] rewritten to the resolved path,
`shell=False`) or direct `subprocess` calls using the resolved
absolute executable path. See `utils/ffmpeg_resolver.py`,
`slide_render/ffmpeg_runner.py`, `slide_render/media_probe.py`,
`local_render/pipeline.py`.

## Decision

**ARCHITECTURE A — PROPRIETARY ANIMATEDSLIDESMAKER
+ SEPARATE GPL FFMPEG/FFPROBE EXECUTABLES
+ SUBPROCESS BOUNDARY**

The commercial package is intended to distribute the
proprietary application plus, as separate third-party
components, `ffmpeg.exe` and `ffprobe.exe` that are:

- same version, same provider/build, same configuration
  family, same license class;
- fingerprinted (SHA256, version, buildconf, license output);
- deterministically selected and stored in a known location;
- treated as third-party components under their own license.

The ASM EULA must not claim ownership over FFmpeg/FFprobe.
Final compliance mechanics belong to R3C-7.

## Why Architecture A

- The subprocess boundary already exists and is uniformly
  enforced; zero code changes required.
- Preserves `libx264` (sole active H.264 encoder) and all
  currently used filters, including GPL-part filters such as
  `eq` (a GPL component per FFmpeg's own LICENSE notes).
- Keeps offline-first determinism once a matched pair is
  vendored (R3C-4 scope).
- GPL executable obligations (license text, source
  correspondence, notices, EULA carve-out) are tractable
  compliance tasks, not architecture problems.

## Why Architecture B Was Not Selected

LGPL-only FFmpeg build: **NOT SELECTED FOR CURRENT RELEASE
PATH.** Removing `--enable-gpl` removes `libx264`/`libx265`
(GPL-only external libraries per upstream FFmpeg license
documentation) and GPL-part filters (`eq`, `colormatrix`,
`boxblur`, `cropdetect`, `delogo`, `smartblur`, etc., some of
which are used by ASM effects). There is no native H.264
encoder in FFmpeg; the only remaining paths are hardware
encoders (`h264_mf`, AMF, NVENC — driver-dependent) or codec
substitution with quality/container regressions. R3C-3A
classified this as HIGH engineering impact. Kept as a future
alternative if business/legal requirements change.

## Why Architecture C Was Not Selected

User/system-provided FFmpeg only: **NOT SELECTED FOR CURRENT
RELEASE PATH.** PATH dependency, version drift, missing
codecs/filters, poor offline-first UX, non-deterministic
rendering, higher support burden. May remain as a development
fallback, not as commercial installer strategy.

## FFmpeg Build Facts Observed in R3C-3A

- ffmpeg 7.1-essentials_build-www.gyan.dev, gcc 14.2.0
  (MSYS2), `--enable-gpl --enable-version3`,
  `--enable-libx264 --enable-libx265 --enable-libass
  --enable-libmp3lame ...`, `--enable-static`.
- ffprobe 7.1.1-essentials_build-www.gyan.dev via Chocolatey
  PATH shim — different version/provenance than the bundled
  ffmpeg.
- `-L` self-reports GPL license text for both.

## imageio-ffmpeg Boundary

The `imageio-ffmpeg` Python package (BSD-2-Clause) and the
FFmpeg executable bundled inside its wheel (GPLv3-family
gyan.dev build) are distinct components. The wheel's
executable must not be the implicit FFmpeg authority for the
commercial release; R3C-4 will vendor a controlled matched
pair. Whether the Python wrapper itself stays as a
development-mode resolver dependency is an R3C-4/R3C-6
question, not decided here.

## R3C-4 Packaging Requirements (frozen)

1. Select a matched `ffmpeg.exe` + `ffprobe.exe` pair.
2. Same version, provider, build configuration, license class.
3. No PATH dependency in packaged commercial runtime.
4. Bundled pair resolves first.
5. Dev/source mode may keep appropriate fallbacks.
6. Fingerprint both (SHA256, version, buildconf, license).
7. Do not treat the imageio wheel executable as the release
   FFmpeg authority.
8. No duplicated FFmpeg executables in dist.
9. Eliminate stale distribution artifacts before new build.
10. Predictable `ffmpeg.exe`/`ffprobe.exe` names and layout.
11. Remove spec drift: `av`/PyAV, `fitz`/PyMuPDF hidden
    imports and other removed references.
12. No libav DLL binding into ASM.

## R3C-7 Compliance Requirements (frozen)

- Exact FFmpeg/FFprobe license text (applicable GPL version).
- Copyright notices; external-library notices (x264, x265,
  libass, LAME, GnuTLS, etc.).
- Exact source correspondence for the selected binaries
  (upstream source archive/tag, provider reference, hashes).
- Exact build configuration and provenance; patches if any.
- EULA third-party carve-out for FFmpeg components.
- Attribution/about and download-page notices as applicable.
- Source availability mechanism.
- Independent legal review record.

## Open Legal Questions

None of the following is resolved by this decision:

1. Legal confirmation that the concrete distribution form
   keeps ASM and FFmpeg as separate programs under the GPL.
2. Applicable GPLv3 obligations for redistributing the exact
   FFmpeg build selected.
3. Appropriate corresponding-source mechanism.
4. Confirmed source provenance of the selected build.
5. EULA carve-out for FFmpeg and other third-party parts.
6. Separate codec/patent exposure review (H.264, AAC, MP3,
   HEVC only if actually used/exposed).

## Codec / Patent Review

Copyright/open-source licensing and codec patent licensing
are distinct topics. H.264, AAC and MP3 patent/royalty
questions are **SEPARATE COMMERCIAL REVIEW REQUIRED** items;
no conclusion is drawn here.

## Non-Goals

- No runtime, requirements, test, spec or installer change.
- No binary selection, download or copy.
- No packaging implementation.
- No final commercial-release approval.

## Evidence

Forensic audit: external artifact
`release-readiness-r3c3a/FFMPEG_ARCH_LICENSE_AUDIT_R3C3A.md`
plus `FFMPEG_VERSION.txt`, `FFMPEG_BUILD_CONF.txt`,
`FFMPEG_LICENSE_OUTPUT.txt`, `FFPROBE_VERSION.txt`,
`FFPROBE_BUILD_CONF.txt`, `FFMPEG_COMPONENT_MATRIX.csv`
(test-artifact set, not part of the shipped product).

Official sources consulted 2026-09-26:

- https://ffmpeg.org/legal.html
- https://ffmpeg.org/doxygen/trunk/md_LICENSE.html
- https://www.gnu.org/licenses/gpl-faq.en.html
- https://github.com/imageio/imageio-ffmpeg
- https://github.com/imageio/imageio-ffmpeg/blob/main/LICENSE
