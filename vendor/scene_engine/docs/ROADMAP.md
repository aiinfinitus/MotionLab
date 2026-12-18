# Roadmap — ASM Scene Engine

| Phase | Scope | Status |
|---|---|---|
| 0A | Architecture + SceneSpec v1 design | COMPLETE |
| 0B | Repo bootstrap, schema, validator, types, acceptance corpus | COMPLETE |
| 0B1 | Contract hardening (4 minor findings) | COMPLETE |
| 1 | Static renderer: spec → DOM/SVG, presets, themes | COMPLETE |
| 2 | Layout engine: resolved model, priorities, fitting, collision | COMPLETE |
| 3 | Animation timeline + deterministic frame clock | COMPLETE |
| 3A/3B | Timeline adversarial audit + nested-hierarchy fix | COMPLETE |
| 4 | Capture: deterministic PNG frame sequence | COMPLETE |
| 5 | MP4 scene output via FFmpeg subprocess | COMPLETE |
| 6 | AnimatedScenePackage v1 exporter + cross-project validation | COMPLETE |
| 7A | Visual system: themes, tokens, original icons, decorations, diagnostics | COMPLETE |
| 7B | Structural visual composition (focal objects, panels, structural frames) | COMPLETE |
| 7C | Semantic diagram vocabulary: procedural paths, educational icons, 10 composition builders | COMPLETE |
| 7D | Browser/capture lifecycle hardening: owned-browser cleanup, bounded close, natural CLI exit | COMPLETE |
| 8A | Narration timing contract (ASMNarrationTiming v1): integer-ms segments, word timings, canonical hash | COMPLETE |
| 8B | Narration sync compiler (ASMNarrationSyncPlan v1): segment→action binding, timing modes, word_span, deterministic merge | COMPLETE |
| 8B1 | Synchronized draw marker visibility: arrowheads + anchor dots follow draw progress | COMPLETE |
| 8C | Narration audio attachment contract (ASMNarrationAudioAttachment v1): media probe, byte/timing identity, duration compatibility | COMPLETE |
| 8D | Provider-neutral narration adapter layer: NarrationScript, capability model, TTS/alignment interfaces, timing normalization, bundle pipeline | COMPLETE |
| 8D1 | Real TTS provider adapters: Microsoft Edge TTS (online, real WordBoundary word timing) and Kokoro ONNX (offline, segment timing) via a narrow Python bridge | COMPLETE |
| 8E | Artifact-only real voice + animation proof (Edge/Kokoro EN+PT-BR, drift 0 ms, pixel-determinism) | COMPLETE |
| 9A | AnimatedScenePackage v2: narrated scene export (video + optional narration audio + NarrationTiming + AudioAttachment, lead/tail padding); import verified cross-repo into AnimatedSlidesMaker | COMPLETE |
| 8D | Alignment adapters (TTS/forced-alignment → NarrationTiming + audio) | planned |
| 9 | Advanced diagrams (connector auto-routing) | planned |
| 10 | LLM planner (SceneSpec generation + repair) | planned |
| 11 | AnimatedSlidesMaker integration/UI | planned |

Deferred by design: gradients, video elements, spring easing,
sequencing groups, 3D/WebGL, remote assets, audio, arbitrary code.

License gate before commercial distribution: browser redistribution
audit (Chromium codecs/licensing), font licensing, final compliance
review — separate track, not started.
